#!/bin/bash
# ==============================================================================
#  rack-ssd-failback.sh - Safe One-Click Failback from Standby SD -> Primary SSD
#
#  Usage:
#    sudo /usr/local/sbin/rack-ssd-failback.sh sync    # Check SSD, sync back SD DB & code, reboot to SSD
#    sudo /usr/local/sbin/rack-ssd-failback.sh nosync  # Check SSD health only, reboot to SSD
#
#  Safety Guarantees:
#    1. Only runs when booted on standby microSD (/dev/mmcblk0*).
#    2. Automatically locates the bootable USB SSD (must have vfat P1 + ext4 P2 with /etc/os-release).
#    3. Runs non-destructive e2fsck -p before mounting or rebooting.
#    4. Preserves SSD's /etc/fstab & /boot/firmware/cmdline.txt PARTUUIDs 100% intact.
#    5. Schedules reboot 2 seconds after exit so Rack Master Web UI receives HTTP 200 cleanly.
# ==============================================================================

set -euo pipefail

MODE="${1:-sync}"
if [ "$MODE" != "sync" ] && [ "$MODE" != "nosync" ]; then
  echo "Usage: $0 [sync|nosync]" >&2
  exit 2
fi

LOCK_FILE="/run/rack-ssd-failback.lock"
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "ERROR: Another failback process is already running." >&2
  exit 4
fi

ROOT_SRC=$(findmnt -no SOURCE /)
if [[ "$ROOT_SRC" != /dev/mmcblk0* ]]; then
  echo "ABORT: Current root ($ROOT_SRC) is NOT standby SD card (/dev/mmcblk0*). Already on SSD!" >&2
  exit 3
fi

# Locate bootable USB SSD (has vfat p1 and ext4 p2)
SSD_DEV=""
SSD_P1=""
SSD_P2=""
for d in $(lsblk -ndo NAME,TRAN | awk '$2=="usb"{print "/dev/"$1}'); do
  p1="${d}1"
  p2="${d}2"
  if [ -b "$p1" ] && [ -b "$p2" ]; then
    fs1=$(blkid -s TYPE -o value "$p1" 2>/dev/null || true)
    fs2=$(blkid -s TYPE -o value "$p2" 2>/dev/null || true)
    if [ "$fs1" = "vfat" ] && [ "$fs2" = "ext4" ]; then
      SSD_DEV="$d"
      SSD_P1="$p1"
      SSD_P2="$p2"
      break
    fi
  fi
done

if [ -z "$SSD_DEV" ]; then
  echo "ERROR: No bootable USB SSD (vfat P1 + ext4 P2) detected! Please plug in the NVMe SSD first." >&2
  exit 5
fi

SSD_P2_UUID=$(blkid -s PARTUUID -o value "$SSD_P2")
echo "=== [rack-ssd-failback] Found bootable USB SSD: $SSD_DEV ($SSD_P1 / $SSD_P2, PARTUUID=$SSD_P2_UUID) ==="

# Unmount any desktop auto-mounts on SSD
for mp in $(lsblk -nr -o MOUNTPOINT "$SSD_DEV" | awk 'NF'); do
  umount -l "$mp" 2>/dev/null || true
done
sleep 1

# Non-interactive filesystem check & journal replay (rc 0=clean, 1=fixed, >=4=error)
echo "=== [rack-ssd-failback] Running e2fsck -p $SSD_P2 ==="
set +e
e2fsck -p "$SSD_P2"
FSCK_RC=$?
set -e
if [ "$FSCK_RC" -ge 4 ]; then
  echo "CRITICAL: e2fsck failed on $SSD_P2 (rc=$FSCK_RC). Aborting failback to protect system!" >&2
  exit 6
fi

MNT="/mnt/failback_ssd"
TMP_DB="/tmp/rackmaster_failback_snapshot.db"
SSD_FSTAB_BAK=""
RACK_USER="${RACK_USER:-$(awk -F= '/^User=/{print $2; exit}' /etc/systemd/system/rack-master.service 2>/dev/null || echo pi)}"
REPO_DIR="${RACK_REPO_DIR:-$(awk -F= '/^WorkingDirectory=/{sub(/\/master$/, "", $2); print $2; exit}' /etc/systemd/system/rack-master.service 2>/dev/null || echo "/home/${RACK_USER}/rack-master")}"
DB_SRC="${REPO_DIR}/master/data/rackmaster.db"
PY_BIN="${REPO_DIR}/venv/bin/python"
[ -x "$PY_BIN" ] || PY_BIN="/usr/bin/python3"

cleanup() {
  rm -f "$TMP_DB" "${TMP_DB}-wal" "${TMP_DB}-shm" 2>/dev/null || true
  [ -n "$SSD_FSTAB_BAK" ] && rm -f "$SSD_FSTAB_BAK" 2>/dev/null || true
  if mountpoint -q "$MNT"; then
    sync
    umount "$MNT" 2>/dev/null || umount -l "$MNT" 2>/dev/null || true
  fi
}
trap cleanup EXIT

mkdir -p "$MNT"
mount -o noatime "$SSD_P2" "$MNT"

# Sanity check: ensure this ext4 partition actually holds a Linux OS + fstab
if [ ! -f "${MNT}/etc/os-release" ] || [ ! -f "${MNT}/etc/fstab" ]; then
  echo "ERROR: $SSD_P2 does not contain a valid Linux rootfs (/etc/os-release missing)!" >&2
  exit 7
fi

if ! grep -q "PARTUUID=${SSD_P2_UUID}" "${MNT}/etc/fstab"; then
  echo "ERROR: SSD /etc/fstab does not match PARTUUID=${SSD_P2_UUID}!" >&2
  exit 8
fi

DB_SHA="skipped"
if [ "$MODE" = "sync" ]; then
  echo "=== [rack-ssd-failback] Syncing latest SD SQLite DB & Rack Master back to SSD ==="
  SSD_FSTAB_BAK=$(mktemp /tmp/ssd_fstab.XXXXXX)
  cp -a "${MNT}/etc/fstab" "$SSD_FSTAB_BAK"

  if [ -f "$DB_SRC" ]; then
    "$PY_BIN" -c "
import sqlite3
src = sqlite3.connect('${DB_SRC}', timeout=30)
dst = sqlite3.connect('${TMP_DB}')
src.backup(dst)
chk = dst.execute('PRAGMA quick_check').fetchone()[0]
dst.close(); src.close()
assert chk == 'ok', f'SQLite quick_check failed: {chk}'
"
    DB_SHA=$(sha256sum "$TMP_DB" | awk '{print substr($1,1,16)}')
  fi

  # Sync Rack Master code/static & failover scripts back to SSD (preserving SSD fstab)
  rsync -aH --numeric-ids --delete \
    --exclude='master/data/rackmaster.db*' \
    --exclude='**/__pycache__/*' \
    --exclude='frontend/node_modules/*' \
    "${REPO_DIR}/" "${MNT}${REPO_DIR}/"

  rsync -a /usr/local/sbin/rack-* "${MNT}/usr/local/sbin/" 2>/dev/null || true
  rsync -a /etc/sudoers.d/rack-sd-mirror "${MNT}/etc/sudoers.d/" 2>/dev/null || true

  if [ -f "$TMP_DB" ]; then
    mkdir -p "${MNT}${REPO_DIR}/master/data"
    rm -f "${MNT}${DB_SRC}-wal" "${MNT}${DB_SRC}-shm"
    cp -f "$TMP_DB" "${MNT}${DB_SRC}"
    chown "${RACK_USER}:${RACK_USER}" "${MNT}${DB_SRC}"
    chmod 600 "${MNT}${DB_SRC}"
  fi

  # Restore & verify SSD /etc/fstab untouched
  cp -a "$SSD_FSTAB_BAK" "${MNT}/etc/fstab"
  grep -q "PARTUUID=${SSD_P2_UUID}" "${MNT}/etc/fstab"
fi

sync
umount "$MNT"
echo "=== [rack-ssd-failback] SSD VERIFIED & SYNCED (mode=${MODE}, db_sha=${DB_SHA}, target=${SSD_P2}). Rebooting in 2s! ==="

# Schedule clean reboot in 2 seconds so HTTP 200 reaches browser first
nohup sh -c 'sleep 2 && systemctl reboot' >/dev/null 2>&1 &
