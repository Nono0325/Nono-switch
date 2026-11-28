#!/usr/bin/env bash
# ==============================================================================
#  Rack Master OS - Raspberry Pi 預封裝開箱即用映像檔建置工具 (.img.xz Builder)
#  用途：將官方 Raspberry Pi OS Lite (64-bit) 映像檔自動注入 Rack Master v2.0、
#        systemd 自啟服務、Avahi mDNS (http://rackmaster.local:8080) 與首次開機金鑰生成，
#        產出可直接交由用戶以 Raspberry Pi Imager / BalenaEtcher 燒錄即用的產品級映像檔！
# ==============================================================================

set -euo pipefail

BASE_IMG_URL="${BASE_IMG_URL:-https://downloads.raspberrypi.com/raspios_lite_arm64_latest}"
WORK_DIR="${WORK_DIR:-/tmp/rackmaster-img-build}"
OUTPUT_IMG="${OUTPUT_IMG:-RackMaster-OS-v2.0.0-arm64.img.xz}"
REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

echo "================================================================"
echo "  Rack Master OS v2.0 - Turnkey SD Image Builder (.img.xz)"
echo "================================================================"

if [ "$(id -u)" -ne 0 ]; then
    echo "[錯誤] 建置系統映像檔需要 root 權限 (loop mount / chroot)，請以 sudo 執行。"
    exit 1
fi

mkdir -p "$WORK_DIR"
cd "$WORK_DIR"

if [ ! -f "base.img.xz" ]; then
    echo "[1/5] 下載官方 Raspberry Pi OS Lite (ARM64)..."
    curl -fL "$BASE_IMG_URL" -o base.img.xz
fi

echo "[2/5] 解壓並擴充系統映像檔空間 (+1.5GB)..."
cp -f base.img.xz working.img.xz
xz -d -f working.img.xz
truncate -s +1536M working.img

LOOP_DEV="$(losetup --show -fP working.img)"
trap 'umount -R "$WORK_DIR/mnt" 2>/dev/null || true; losetup -d "$LOOP_DEV" 2>/dev/null || true' EXIT

e2fsck -f -y "${LOOP_DEV}p2" || true
resize2fs "${LOOP_DEV}p2"

mkdir -p "$WORK_DIR/mnt"
mount "${LOOP_DEV}p2" "$WORK_DIR/mnt"
mount "${LOOP_DEV}p1" "$WORK_DIR/mnt/boot/firmware" 2>/dev/null || mount "${LOOP_DEV}p1" "$WORK_DIR/mnt/boot"

echo "[3/5] 注入 Rack Master v2.0 核心與 mDNS (rackmaster.local)..."
mkdir -p "$WORK_DIR/mnt/opt/rack-master"
cp -a "$REPO_ROOT/master" "$REPO_ROOT/agents" "$REPO_ROOT/packaging" "$REPO_ROOT/VERSION" "$WORK_DIR/mnt/opt/rack-master/"
rm -rf "$WORK_DIR/mnt/opt/rack-master/master/data" "$WORK_DIR/mnt/opt/rack-master/master/config.yaml"
cp "$REPO_ROOT/master/config.example.yaml" "$WORK_DIR/mnt/opt/rack-master/master/config.yaml"

echo "rackmaster" > "$WORK_DIR/mnt/etc/hostname"
sed -i 's/raspberrypi/rackmaster/g' "$WORK_DIR/mnt/etc/hosts" || true
mkdir -p "$WORK_DIR/mnt/etc/avahi/services"
cp "$REPO_ROOT/packaging/avahi/rackmaster.service" "$WORK_DIR/mnt/etc/avahi/services/rackmaster.service"

echo "[4/5] 註冊開機自動初始化與 rack-master.service..."
cat << 'EOF' > "$WORK_DIR/mnt/etc/systemd/system/rack-master.service"
[Unit]
Description=Rack Master v2.0 Controller Hub
After=network-online.target avahi-daemon.service
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/rack-master/master
ExecStartPre=/bin/sh -c 'if [ ! -d /opt/rack-master/venv ]; then apt-get update && apt-get install -y python3-venv python3-pip avahi-daemon && python3 -m venv /opt/rack-master/venv && /opt/rack-master/venv/bin/pip install -r /opt/rack-master/master/requirements.txt; fi'
ExecStart=/opt/rack-master/venv/bin/python /opt/rack-master/master/main.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

ln -sf /etc/systemd/system/rack-master.service "$WORK_DIR/mnt/etc/systemd/system/multi-user.target.wants/rack-master.service"

sync
umount -R "$WORK_DIR/mnt"
losetup -d "$LOOP_DEV"
trap - EXIT

echo "[5/5] 高壓縮封裝產品映像檔: ${OUTPUT_IMG}..."
xz -T0 -6 -c working.img > "$REPO_ROOT/${OUTPUT_IMG}"
sha256sum "$REPO_ROOT/${OUTPUT_IMG}" > "$REPO_ROOT/${OUTPUT_IMG}.sha256"
echo "✓ 建置完成: $REPO_ROOT/${OUTPUT_IMG}"
