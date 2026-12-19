#!/usr/bin/env bash
# ==============================================================================
#  Rack Master v4.1 - 區網 HTTPS 一鍵啟用腳本 (消除 Chrome「不安全」提示)
#  支援兩種模式：
#    模式 1 (--tailscale): 使用 Tailscale MagicDNS 官方免費 Let's Encrypt 憑證
#    模式 2 (--caddy):     本機安裝 Caddy 並對目前區網 IP / rackmaster.local
#                          啟用內網 TLS 反向代理 (含可匯入的 Root CA 憑證)
# ==============================================================================
set -euo pipefail

MODE="${1:---caddy}"
AUTO_LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
LAN_IP="${2:-${AUTO_LAN_IP:-127.0.0.1}}"
UPSTREAM="127.0.0.1:8080"

echo "============================================================"
echo "  Rack Master v4.1 LAN HTTPS Setup (${MODE})"
echo "============================================================"

if [[ "${MODE}" == "--tailscale" ]]; then
  if ! command -v tailscale >/dev/null 2>&1; then
    echo "[ERROR] 尚未安裝 tailscale，請改用 --caddy 模式。" >&2
    exit 1
  fi
  echo "[1/2] 透過 Tailscale Serve 啟用原生 HTTPS 憑證轉發至 ${UPSTREAM}..."
  sudo tailscale serve --bg "http://${UPSTREAM}"
  echo "[2/2] 完成！請透過 Tailscale MagicDNS https://<主機名稱>.<tailnet>.ts.net 連線。"
  tailscale serve status || true
  exit 0
fi

# 預設 --caddy 內網 TLS 反向代理模式
if ! command -v caddy >/dev/null 2>&1; then
  echo "[1/3] 安裝 Caddy Web Server..."
  sudo apt-get update -qq
  sudo apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https curl
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  sudo apt-get update -qq
  sudo apt-get install -y -qq caddy
fi

echo "[2/3] 寫入 /etc/caddy/Caddyfile (反向代理 https://${LAN_IP} & https://rackmaster.local -> ${UPSTREAM})..."
sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF
https://${LAN_IP}, https://rackmaster.local {
    tls internal
    encode zstd gzip
    reverse_proxy ${UPSTREAM} {
        header_up X-Forwarded-Proto https
        flush_interval -1
    }
}
EOF

echo "[3/3] 重新載入並啟動 Caddy 服務..."
sudo systemctl enable --now caddy
sudo systemctl reload caddy || sudo systemctl restart caddy

CA_CERT="/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt"
echo "============================================================"
echo "  ✓ 區網 HTTPS 已啟用：https://${LAN_IP} / https://rackmaster.local"
if [[ -f "${CA_CERT}" ]]; then
  echo "  → 如需消除瀏覽器自簽提示，可將以下根憑證安裝至電腦／手機信任區："
  echo "    ${CA_CERT}"
fi
echo "============================================================"
