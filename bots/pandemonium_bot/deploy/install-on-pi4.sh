#!/bin/bash
# 一鍵於 Linux / Raspberry Pi 安裝並啟動 24/7 群魔殿 AI 陪聊機器人（零硬編碼使用者與路徑）
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BOT_DIR="${BOT_DIR:-$(cd "${SCRIPT_DIR}/.." && pwd)}"
BOT_USER="${BOT_USER:-$(whoami)}"
cd "$BOT_DIR"

if [ ! -f .env ] || ! grep -q "^DISCORD_BOT_TOKEN=.\+" .env; then
  echo "ERROR: 請先建立 ${BOT_DIR}/.env 並填入 DISCORD_BOT_TOKEN！" >&2
  exit 1
fi
chmod 600 .env

if [ ! -d venv ]; then
  python3 -m venv venv
fi
./venv/bin/pip install -q --upgrade pip
./venv/bin/pip install -q -r requirements.txt

sed -e "s|__BOT_USER__|${BOT_USER}|g" -e "s|__BOT_DIR__|${BOT_DIR}|g" \
  deploy/pandemonium-bot.service | sudo tee /etc/systemd/system/pandemonium-bot.service >/dev/null
echo "${BOT_USER} ALL=(root) NOPASSWD: /usr/bin/systemctl start pandemonium-bot.service, /usr/bin/systemctl stop pandemonium-bot.service, /usr/bin/systemctl restart pandemonium-bot.service" | sudo tee /etc/sudoers.d/rack-femme-bot >/dev/null
sudo chmod 440 /etc/sudoers.d/rack-femme-bot
sudo visudo -cf /etc/sudoers.d/rack-femme-bot
sudo systemctl daemon-reload
sudo systemctl enable --now pandemonium-bot.service
sudo systemctl status pandemonium-bot.service --no-pager -l
