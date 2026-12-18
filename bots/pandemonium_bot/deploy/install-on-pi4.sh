#!/bin/bash
# 一鍵於 Pi 4 Master 安裝並啟動 24/7 群魔殿 AI 陪聊機器人
set -euo pipefail

BOT_DIR="/home/nono-pi4-4g-02/rack-master/bots/pandemonium_bot"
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

sudo cp -f deploy/pandemonium-bot.service /etc/systemd/system/pandemonium-bot.service
echo 'nono-pi4-4g-02 ALL=(root) NOPASSWD: /usr/bin/systemctl start pandemonium-bot.service, /usr/bin/systemctl stop pandemonium-bot.service, /usr/bin/systemctl restart pandemonium-bot.service' | sudo tee /etc/sudoers.d/rack-femme-bot >/dev/null
sudo chmod 440 /etc/sudoers.d/rack-femme-bot
sudo visudo -cf /etc/sudoers.d/rack-femme-bot
sudo systemctl daemon-reload
sudo systemctl enable --now pandemonium-bot.service
sudo systemctl status pandemonium-bot.service --no-pager -l
