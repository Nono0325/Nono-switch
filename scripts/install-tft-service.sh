#!/usr/bin/env bash
# ==============================================================================
#  Rack Master v5.0 - 2.8 吋 ILI9341 SPI 觸控服務一鍵安裝腳本 (rack-tft.service)
# ==============================================================================
set -euo pipefail

REPO_DIR="${RACKMASTER_DIR:-$HOME/rack-master}"
USER_NAME="$(whoami)"

echo "[1/3] 啟用 Raspberry Pi SPI0 介面並安裝 Pillow / spidev..."
sudo raspi-config nonint do_spi 0 2>/dev/null || true
"${REPO_DIR}/venv/bin/pip" install -q pillow spidev RPi.GPIO || true
sudo apt-get install -y -qq fonts-noto-cjk || true

echo "[2/3] 建立 systemd 守護服務 /etc/systemd/system/rack-tft.service..."
sudo tee /etc/systemd/system/rack-tft.service >/dev/null <<EOF
[Unit]
Description=Rack Master 2.8-inch ILI9341 SPI Touch UI (Plan D)
After=network-online.target rack-master.service
Wants=rack-master.service

[Service]
Type=simple
User=${USER_NAME}
WorkingDirectory=${REPO_DIR}
ExecStart=${REPO_DIR}/venv/bin/python ${REPO_DIR}/master/tft_ui/app.py --api http://127.0.0.1:8080
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

echo "[3/3] 啟動並設定開機自動執行..."
sudo systemctl daemon-reload
sudo systemctl enable --now rack-tft.service
systemctl is-active rack-tft.service || true
echo "✓ 2.8 吋觸控服務安裝完成！(未接實體螢幕前亦可於網頁系統頁即時預覽 320×240 畫面)"
