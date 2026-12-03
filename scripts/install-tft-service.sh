#!/usr/bin/env bash
# ==============================================================================
#  Rack Master v5.0 - 2.8 吋 ILI9341 SPI 觸控服務一鍵安裝腳本 (rack-tft.service)
# ==============================================================================
set -euo pipefail

REPO_DIR="${RACKMASTER_DIR:-$HOME/rack-master}"
USER_NAME="$(whoami)"

echo "[1/4] 啟用 Raspberry Pi SPI0 (LCD) 與 SPI1 (Touch 獨立匯流排)..."
sudo raspi-config nonint do_spi 0 2>/dev/null || true
BOOT_CFG="/boot/firmware/config.txt"
[[ -f "${BOOT_CFG}" ]] || BOOT_CFG="/boot/config.txt"
NEED_REBOOT=0
if [[ -f "${BOOT_CFG}" ]] && ! grep -qE '^\s*dtparam=spi=on' "${BOOT_CFG}"; then
  echo "dtparam=spi=on" | sudo tee -a "${BOOT_CFG}" >/dev/null
  echo "  → 已於 ${BOOT_CFG} 啟用 dtparam=spi=on（供 LCD ILI9341 獨立使用 /dev/spidev0.0）"
  NEED_REBOOT=1
fi
if [[ -f "${BOOT_CFG}" ]] && ! grep -qE '^\s*dtoverlay=spi1-1cs' "${BOOT_CFG}"; then
  echo "dtoverlay=spi1-1cs" | sudo tee -a "${BOOT_CFG}" >/dev/null
  echo "  → 已於 ${BOOT_CFG} 寫入 dtoverlay=spi1-1cs（供觸控 XPT2046 獨立使用 /dev/spidev1.0）"
  NEED_REBOOT=1
fi

echo "[2/4] 確認 Pillow / spidev / rpi-lgpio 與繁中字型..."
"${REPO_DIR}/venv/bin/pip" install -q pillow || true
sudo apt-get install -y -qq python3-spidev python3-rpi-lgpio fonts-wqy-microhei || true

echo "[3/4] 建立 systemd 守護服務 /etc/systemd/system/rack-tft.service..."
sudo tee /etc/systemd/system/rack-tft.service >/dev/null <<EOF
[Unit]
Description=Rack Master 2.8-inch ILI9341 (SPI0) + XPT2046 (SPI1) Touch UI (Plan D)
After=network-online.target rack-master.service
Wants=rack-master.service

[Service]
Type=simple
User=${USER_NAME}
WorkingDirectory=${REPO_DIR}
Environment=PYTHONPATH=/usr/lib/python3/dist-packages
ExecStart=${REPO_DIR}/venv/bin/python ${REPO_DIR}/master/tft_ui/app.py --api http://127.0.0.1:8080
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

echo "[4/4] 啟動並設定開機自動執行..."
sudo systemctl daemon-reload
sudo systemctl enable --now rack-tft.service
systemctl is-active rack-tft.service || true
if [[ "${NEED_REBOOT}" -eq 1 ]]; then
  echo "⚠️  已首次啟用獨立 SPI1 (dtoverlay=spi1-1cs)，請執行一次 sudo reboot 讓 /dev/spidev1.0 生效！"
fi
echo "✓ 2.8 吋雙獨立 SPI 觸控服務安裝完成！"
