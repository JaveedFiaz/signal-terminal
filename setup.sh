#!/usr/bin/env bash
# Signal Terminal - one-command installer for an Ubuntu server (Oracle Cloud Always Free).
# Run:   bash <(curl -fsSL https://raw.githubusercontent.com/JaveedFiaz/signal-terminal/main/setup.sh)
# Run it again any time to update to the latest code (your keys are kept).
set -euo pipefail

APP=/opt/signal-terminal
ENVF=/etc/signal-terminal.env

echo "== 1/6 Installing system packages"
sudo apt-get update -y -qq
export DEBIAN_FRONTEND=noninteractive
sudo -E apt-get install -y -qq python3-venv git curl iptables-persistent >/dev/null
if ! sudo -E apt-get install -y -qq caddy >/dev/null 2>&1; then
  # Older Ubuntu: use Caddy's official repository
  sudo -E apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https gnupg >/dev/null
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | sudo gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  sudo apt-get update -y -qq && sudo -E apt-get install -y -qq caddy >/dev/null
fi

echo "== 2/6 Downloading Signal Terminal"
id signal >/dev/null 2>&1 || sudo useradd --system --home "$APP" --shell /usr/sbin/nologin signal
if [ -d "$APP/.git" ]; then
  sudo git -C "$APP" pull -q
else
  sudo git clone -q https://github.com/JaveedFiaz/signal-terminal "$APP"
fi

echo "== 3/6 Installing Python libraries"
sudo python3 -m venv "$APP/venv"
sudo "$APP/venv/bin/pip" install -q --upgrade pip
sudo "$APP/venv/bin/pip" install -q -r "$APP/requirements.txt"
sudo chown -R signal:signal "$APP"

if [ ! -f "$ENVF" ]; then
  echo "== 4/6 Your settings (typed here, stored only on this server)"
  read -rp  "  Choose a terminal password: " P
  read -rp  "  Binance API key: " K
  read -rsp "  Binance secret key (hidden while typing): " S; echo
  read -rp  "  Gemini API key (press Enter to skip): " G
  sudo tee "$ENVF" >/dev/null <<EOF
APP_PASSWORD=$P
BINANCE_API_KEY=$K
BINANCE_API_SECRET=$S
GEMINI_API_KEY=$G
DRY_RUN=true
HOST=127.0.0.1
PORT=8080
SIGNAL_FILE=$APP/signal.json
EOF
  sudo chmod 600 "$ENVF"
else
  echo "== 4/6 Settings already saved - keeping them ($ENVF)"
fi

echo "== 5/6 Starting the terminal (auto-restarts, survives reboots)"
sudo tee /etc/systemd/system/signal-terminal.service >/dev/null <<EOF
[Unit]
Description=Signal Terminal
After=network-online.target
Wants=network-online.target

[Service]
User=signal
WorkingDirectory=$APP
EnvironmentFile=$ENVF
ExecStart=$APP/venv/bin/python app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable -q signal-terminal
sudo systemctl restart signal-terminal

echo "== 6/6 Secure web address (HTTPS)"
IP=$(curl -fsS https://api.ipify.org)
DOMAIN="${IP//./-}.sslip.io"
sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF
$DOMAIN {
    reverse_proxy 127.0.0.1:8080
}
EOF
# Oracle Ubuntu images block web ports in the server firewall; open 80 and 443.
for p in 443 80; do
  sudo iptables -C INPUT -p tcp --dport $p -j ACCEPT 2>/dev/null || sudo iptables -I INPUT 1 -p tcp --dport $p -j ACCEPT
done
sudo netfilter-persistent save >/dev/null 2>&1 || true
sudo systemctl restart caddy

sleep 3
echo
if systemctl is-active -q signal-terminal; then echo "Terminal: RUNNING"; else echo "Terminal: NOT running - send a screenshot of: sudo journalctl -u signal-terminal -n 30"; fi
echo
echo "=============================================="
echo " Your terminal:   https://$DOMAIN"
echo " Server IP (put this in Binance API IP lock):  $IP"
echo "=============================================="
echo "(The https address can take 1-2 minutes to work the first time.)"
