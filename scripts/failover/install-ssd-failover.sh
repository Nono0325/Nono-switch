#!/bin/bash
# ==============================================================================
#  install-ssd-failover.sh - Install Pi 4 Master SSD->SD Auto-Failover Stack
#  Installs:
#    1. BCM2835 Hardware Watchdog (RuntimeWatchdogSec=15s) + kernel.panic=10
#    2. RAM-locked C daemon: /usr/local/sbin/rack-ssd-guard + systemd unit
#    3. Cold SD mirror: /usr/local/sbin/rack-sd-mirror.sh + daily/weekly timers
#    4. udev rule hiding standby SD from desktop udisks2 automounter
#    5. Narrow sudoers allowlist for admin-triggered cold mirror from Rack Master UI
#    6. EEPROM USB_MSD_DISCOVER_TIMEOUT=10000 (keeps BOOT_ORDER=0xf14)
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run as root (sudo)." >&2
  exit 1
fi

echo "=== [1/6] Configuring BCM2835 Hardware Watchdog & Kernel Panic Auto-Reboot ==="
mkdir -p /etc/systemd/system.conf.d
cat > /etc/systemd/system.conf.d/watchdog.conf <<'EOF'
[Manager]
RuntimeWatchdogSec=15s
RebootWatchdogSec=2min
EOF

cat > /etc/sysctl.d/99-rack-failover.conf <<'EOF'
# Rack Master SSD->SD Failover: reboot automatically on kernel panic/oops & allow RAM sysrq
kernel.panic = 10
kernel.panic_on_oops = 1
kernel.sysrq = 1
EOF
sysctl -p /etc/sysctl.d/99-rack-failover.conf >/dev/null

echo "=== [2/6] Compiling & Installing RAM-locked rack-ssd-guard ==="
if ! command -v gcc >/dev/null 2>&1; then
  apt-get update -qq && apt-get install -y -qq gcc libc6-dev
fi
gcc -O2 -Wall -Wextra -pthread -o /usr/local/sbin/rack-ssd-guard "${SCRIPT_DIR}/rack_ssd_guard.c"
chmod 755 /usr/local/sbin/rack-ssd-guard
mkdir -p /var/lib/rack-ssd-guard /var/lib/rack-failover
chmod 755 /var/lib/rack-failover

cat > /etc/systemd/system/rack-ssd-guard.service <<'EOF'
[Unit]
Description=Rack Master RAM-Locked USB SSD Failover Watchdog
After=local-fs.target

[Service]
Type=simple
ExecStart=/usr/local/sbin/rack-ssd-guard
Restart=on-failure
RestartSec=3
OOMScoreAdjust=-900
LimitMEMLOCK=infinity
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

echo "=== [3/6] Installing Atomic Standby SD Cold-Mirror, SSD Failback & Systemd Timers ==="
cp -f "${SCRIPT_DIR}/rack-sd-mirror.sh" /usr/local/sbin/rack-sd-mirror.sh
cp -f "${SCRIPT_DIR}/rack-ssd-failback.sh" /usr/local/sbin/rack-ssd-failback.sh
chmod 755 /usr/local/sbin/rack-sd-mirror.sh /usr/local/sbin/rack-ssd-failback.sh

cat > /etc/systemd/system/rack-sd-mirror-fast.service <<'EOF'
[Unit]
Description=Rack Master Daily Fast Cold-Mirror (SSD -> Standby SD)
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/rack-sd-mirror.sh fast
Nice=15
IOSchedulingClass=best-effort
IOSchedulingPriority=6
EOF

cat > /etc/systemd/system/rack-sd-mirror-fast.timer <<'EOF'
[Unit]
Description=Daily 04:00 Fast Cold-Mirror to Standby SD Card

[Timer]
OnCalendar=*-*-* 04:00:00
RandomizedDelaySec=120
Persistent=true

[Install]
WantedBy=timers.target
EOF

cat > /etc/systemd/system/rack-sd-mirror-full.service <<'EOF'
[Unit]
Description=Rack Master Weekly Full OS Cold-Mirror (SSD -> Standby SD)
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/rack-sd-mirror.sh full
Nice=19
IOSchedulingClass=idle
EOF

cat > /etc/systemd/system/rack-sd-mirror-full.timer <<'EOF'
[Unit]
Description=Weekly Sunday 04:15 Full OS Cold-Mirror to Standby SD Card

[Timer]
OnCalendar=Sun *-*-* 04:15:00
RandomizedDelaySec=180
Persistent=true

[Install]
WantedBy=timers.target
EOF

echo "=== [4/6] Hiding Standby microSD from Desktop udisks2 Automounter ==="
cat > /etc/udev/rules.d/99-hide-standby-sd.rules <<'EOF'
# Keep standby microSD card cold and unmounted when running from USB SSD
KERNEL=="mmcblk0*", ENV{UDISKS_IGNORE}="1"
EOF
udevadm control --reload-rules
for mp in $(lsblk -nr -o MOUNTPOINT /dev/mmcblk0 2>/dev/null | awk 'NF'); do
  if [ "$mp" != "/" ] && [ "$mp" != "/boot/firmware" ]; then
    umount -l "$mp" 2>/dev/null || true
  fi
done

echo "=== [5/6] Configuring Narrow Sudoers Allowlist for UI Cold-Sync & Failback Buttons ==="
RACK_USER="${RACK_USER:-${SUDO_USER:-$(logname 2>/dev/null || echo pi)}}"
cat > /etc/sudoers.d/rack-sd-mirror <<EOF
${RACK_USER} ALL=(root) NOPASSWD: /usr/local/sbin/rack-sd-mirror.sh fast, /usr/local/sbin/rack-sd-mirror.sh full, /usr/local/sbin/rack-ssd-failback.sh sync, /usr/local/sbin/rack-ssd-failback.sh nosync
EOF
chmod 440 /etc/sudoers.d/rack-sd-mirror
visudo -cf /etc/sudoers.d/rack-sd-mirror

echo "=== [6/6] Tuning Pi 4 EEPROM USB_MSD_DISCOVER_TIMEOUT=10000 & Reloading Systemd ==="
if command -v rpi-eeprom-config >/dev/null 2>&1; then
  TMP_EE=$(mktemp /tmp/eeprom_cfg.XXXXXX)
  rpi-eeprom-config > "$TMP_EE"
  if ! grep -q "^USB_MSD_DISCOVER_TIMEOUT=" "$TMP_EE"; then
    echo "USB_MSD_DISCOVER_TIMEOUT=10000" >> "$TMP_EE"
    rpi-eeprom-config --apply "$TMP_EE" >/dev/null 2>&1 || true
    echo "EEPROM USB_MSD_DISCOVER_TIMEOUT=10000 queued for next boot."
  else
    echo "EEPROM USB_MSD_DISCOVER_TIMEOUT already configured."
  fi
  rm -f "$TMP_EE"
fi

systemctl daemon-reexec
systemctl daemon-reload
systemctl enable --now rack-ssd-guard.service
systemctl enable --now rack-sd-mirror-fast.timer
systemctl enable --now rack-sd-mirror-full.timer

echo "=== INSTALL COMPLETE ==="
systemctl is-active rack-ssd-guard.service rack-sd-mirror-fast.timer rack-sd-mirror-full.timer
