#!/bin/bash
# ==============================================================================
#  rack-sd-mirror.sh - Pi 4 Master SSD -> Standby microSD Atomic Cold Mirror
#
#  Usage:
#    sudo /usr/local/sbin/rack-sd-mirror.sh fast   # Daily (<30MB): Rack Master + SQLite + /etc
#    sudo /usr/local/sbin/rack-sd-mirror.sh full   # Weekly: Full OS delta (preserving SD fstab/boot)
#
#  Safety Guarantees:
#    1. Strict guard: ONLY runs when active root (/) is on USB SSD (/dev/sd*).
#       If currently running in SD failover mode (/dev/mmcblk0*), refuses immediately!
#    2. Atomic SQLite online backup via sqlite3.Connection.backup() (zero downtime).
#    3. Verifies SD card /etc/fstab PARTUUID before and after sync.
#    4. Automatically unmounts SD card on exit (trap EXIT) to keep it cold & safe.
# ==============================================================================

set -euo pipefail

MODE="${1:-fast}"
if [ "$MODE" != "fast" ] && [ "$MODE" != "full" ]; then
  echo "Usage: $0 [fast|full]" >&2
  exit 2
fi

LOCK_FILE="/run/rack-sd-mirror.lock"
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "ERROR: Another rack-sd-mirror process is already running." >&2
  exit 4
fi

ROOT_SRC=$(findmnt -no SOURCE /)
if [[ "$ROOT_SRC" != /dev/sd* ]]; then
  echo "ABORT: Current root ($ROOT_SRC) is NOT a USB SSD (/dev/sd*). Mirroring disabled in SD failover mode!" >&2
  exit 3
fi

SD_P1="/dev/mmcblk0p1"
SD_P2="/dev/mmcblk0p2"
if [ ! -b "$SD_P2" ]; then
  echo "ERROR: Standby microSD partition $SD_P2 not found!" >&2
  exit 5
fi

ROOT_PARTUUID=$(blkid -s PARTUUID -o value "$ROOT_SRC")
SD_P1_UUID=$(blkid -s PARTUUID -o value "$SD_P1" 2>/dev/null || echo "")
SD_P2_UUID=$(blkid -s PARTUUID -o value "$SD_P2")

if [ -z "$SD_P2_UUID" ] || [ "$SD_P2_UUID" = "$ROOT_PARTUUID" ]; then
  echo "ABORT: SD PARTUUID ($SD_P2_UUID) matches active root or is empty!" >&2
  exit 6
fi

MNT="/mnt/standby_sd"
TMP_DB="/tmp/rackmaster_sd_snapshot.db"
STATE_DIR="/var/lib/rack-failover"
STATE_FILE="${STATE_DIR}/last_sync.json"
RACK_USER="${RACK_USER:-$(stat -c '%U' /etc/systemd/system/rack-master.service 2>/dev/null || true)}"
if [ -z "$RACK_USER" ] || [ "$RACK_USER" = "root" ]; then
  RACK_USER="$(awk -F= '/^User=/{print $2; exit}' /etc/systemd/system/rack-master.service 2>/dev/null || echo pi)"
fi
REPO_DIR="${RACK_REPO_DIR:-$(awk -F= '/^WorkingDirectory=/{sub(/\/master$/, "", $2); print $2; exit}' /etc/systemd/system/rack-master.service 2>/dev/null || echo "/home/${RACK_USER}/rack-master")}"
DB_SRC="${REPO_DIR}/master/data/rackmaster.db"
PY_BIN="${REPO_DIR}/venv/bin/python"
[ -x "$PY_BIN" ] || PY_BIN="/usr/bin/python3"

mkdir -p "$STATE_DIR" "$MNT"

cleanup() {
  rm -f "$TMP_DB" "${TMP_DB}-wal" "${TMP_DB}-shm" 2>/dev/null || true
  if mountpoint -q "$MNT"; then
    sync
    umount "$MNT" 2>/dev/null || umount -l "$MNT" 2>/dev/null || true
  fi
}
trap cleanup EXIT

T0=$(date +%s)

# Unmount any stale desktop mounts on mmcblk0
for mp in $(lsblk -nr -o MOUNTPOINT /dev/mmcblk0 | awk 'NF'); do
  umount -l "$mp" 2>/dev/null || true
done

# 1. Create consistent online SQLite snapshot (zero downtime for rack-master)
DB_SHA="none"
if [ -f "$DB_SRC" ]; then
  "$PY_BIN" -c "
import sqlite3, hashlib
src = sqlite3.connect('${DB_SRC}', timeout=30)
dst = sqlite3.connect('${TMP_DB}')
src.backup(dst)
chk = dst.execute('PRAGMA quick_check').fetchone()[0]
dst.close(); src.close()
assert chk == 'ok', f'SQLite backup quick_check failed: {chk}'
"
  DB_SHA=$(sha256sum "$TMP_DB" | awk '{print substr($1,1,16)}')
fi

# 2. Mount standby SD root partition
mount -o noatime "$SD_P2" "$MNT"

# Backup SD's original /etc/fstab in RAM/tmp so it can NEVER be overwritten by SSD fstab
SD_FSTAB_BAK=$(mktemp /tmp/sd_fstab.XXXXXX)
cp -a "${MNT}/etc/fstab" "$SD_FSTAB_BAK"
trap 'rm -f "$SD_FSTAB_BAK"; cleanup' EXIT

if [ "$MODE" = "full" ]; then
  echo "=== [rack-sd-mirror] Running FULL incremental OS sync (SSD -> Standby SD) ==="
  rsync -aAXH --numeric-ids --delete \
    --exclude='/dev/*' \
    --exclude='/proc/*' \
    --exclude='/sys/*' \
    --exclude='/tmp/*' \
    --exclude='/run/*' \
    --exclude='/mnt/*' \
    --exclude='/media/*' \
    --exclude='/lost+found' \
    --exclude='/boot/firmware/*' \
    --exclude='/etc/fstab' \
    --exclude='/var/log/*' \
    --exclude='/var/cache/*' \
    --exclude='/var/lib/rack-ssd-guard/*' \
    --exclude="${REPO_DIR}/master/data/rackmaster.db*" \
    / "${MNT}/"
else
  echo "=== [rack-sd-mirror] Running FAST incremental sync (Rack Master + SQLite + /etc) ==="
  mkdir -p "${MNT}${REPO_DIR}" "${MNT}/etc/systemd/system" "${MNT}/usr/local/sbin" "${MNT}/etc/sysctl.d" "${MNT}/etc/udev/rules.d" "${MNT}/etc/sudoers.d"

  rsync -aH --numeric-ids --delete \
    --exclude='master/data/rackmaster.db*' \
    --exclude='**/__pycache__/*' \
    --exclude='frontend/node_modules/*' \
    "${REPO_DIR}/" "${MNT}${REPO_DIR}/"

  # Sync critical failover, rack & Femme Soule bot service configs
  rsync -a /etc/systemd/system/rack-*.service /etc/systemd/system/rack-*.timer "${MNT}/etc/systemd/system/" 2>/dev/null || true
  if [ -f /etc/systemd/system/pandemonium-bot.service ]; then
    rsync -a /etc/systemd/system/pandemonium-bot.service "${MNT}/etc/systemd/system/"
    mkdir -p "${MNT}/etc/systemd/system/multi-user.target.wants"
    ln -sf /etc/systemd/system/pandemonium-bot.service "${MNT}/etc/systemd/system/multi-user.target.wants/pandemonium-bot.service"
  fi
  if [ -d /etc/systemd/system/rack-master.service.d ]; then
    mkdir -p "${MNT}/etc/systemd/system/rack-master.service.d"
    rsync -a --delete /etc/systemd/system/rack-master.service.d/ "${MNT}/etc/systemd/system/rack-master.service.d/"
  fi
  if [ -d /etc/systemd/system.conf.d ]; then
    mkdir -p "${MNT}/etc/systemd/system.conf.d"
    rsync -a --delete /etc/systemd/system.conf.d/ "${MNT}/etc/systemd/system.conf.d/"
  fi
  rsync -a /usr/local/sbin/rack-* "${MNT}/usr/local/sbin/" 2>/dev/null || true
  rsync -a /etc/sysctl.d/99-rack-failover.conf "${MNT}/etc/sysctl.d/" 2>/dev/null || true
  rsync -a /etc/udev/rules.d/99-hide-standby-sd.rules "${MNT}/etc/udev/rules.d/" 2>/dev/null || true
  rsync -a /etc/sudoers.d/rack-sd-mirror /etc/sudoers.d/rack-femme-bot "${MNT}/etc/sudoers.d/" 2>/dev/null || true
  if [ -d /etc/cloudflared ]; then
    mkdir -p "${MNT}/etc/cloudflared"
    rsync -a /etc/cloudflared/ "${MNT}/etc/cloudflared/"
  fi
fi

# 3. Install atomic SQLite snapshot onto SD card (removing stale WAL/SHM)
if [ -f "$TMP_DB" ]; then
  mkdir -p "${MNT}${REPO_DIR}/master/data"
  rm -f "${MNT}${DB_SRC}-wal" "${MNT}${DB_SRC}-shm"
  cp -f "$TMP_DB" "${MNT}${DB_SRC}"
  chown "${RACK_USER}:${RACK_USER}" "${MNT}${DB_SRC}"
  chmod 600 "${MNT}${DB_SRC}"
fi

# 4. Restore & strictly verify SD card /etc/fstab still points to SD PARTUUID
cp -a "$SD_FSTAB_BAK" "${MNT}/etc/fstab"
if ! grep -q "PARTUUID=${SD_P2_UUID}" "${MNT}/etc/fstab"; then
  echo "CRITICAL: Standby SD /etc/fstab missing PARTUUID=${SD_P2_UUID}!" >&2
  exit 7
fi

T1=$(date +%s)
DUR=$((T1 - T0))
NOW_ISO=$(date -Iseconds)
NOW_TS=$(date +%s)

# 5. Write mirror status metadata to BOTH SSD and Standby SD
mkdir -p "${MNT}${STATE_DIR}"
cat > "$STATE_FILE" <<EOF
{
  "ok": true,
  "mode": "${MODE}",
  "ts": ${NOW_TS},
  "iso": "${NOW_ISO}",
  "duration_sec": ${DUR},
  "source_root": "${ROOT_SRC}",
  "target_sd": "${SD_P2}",
  "sd_partuuid": "${SD_P2_UUID}",
  "sd_boot_partuuid": "${SD_P1_UUID}",
  "db_sha256_prefix": "${DB_SHA}"
}
EOF
cp -f "$STATE_FILE" "${MNT}${STATE_FILE}"
chmod 644 "$STATE_FILE" "${MNT}${STATE_FILE}"

sync
echo "=== [rack-sd-mirror] SUCCESS: mode=${MODE} duration=${DUR}s db_sha=${DB_SHA} target=${SD_P2} ==="
