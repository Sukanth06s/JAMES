#!/usr/bin/env bash
set -euo pipefail

echo "=== JAMES Oracle Linux 9 Setup (140.245.203.217) ==="

# 1. System packages + Python 3.11 + Caddy (auto HTTPS)
sudo dnf install -y git python3.11 python3.11-pip 'dnf-command(copr)'
sudo dnf copr enable -y @caddy/caddy
sudo dnf install -y caddy

# 2. App directory & virtualenv
sudo mkdir -p /opt/james/memory
sudo chown -R opc:opc /opt/james

if [ ! -d /opt/james/.git ]; then
  git clone -b ORINIGINAL-actual-gemini https://github.com/Sukanth06s/JAMES.git /opt/james
else
  git -C /opt/james pull origin ORINIGINAL-actual-gemini
fi

python3.11 -m venv /opt/james/.venv
/opt/james/.venv/bin/pip install --upgrade pip
/opt/james/.venv/bin/pip install -r /opt/james/requirements.txt

# Pre-warm FastEmbed model once so first Gemini/ChatGPT call is instant
/opt/james/.venv/bin/python -c "from core.embeddings import get_embedding_model; get_embedding_model()"

# 3. Oracle Linux 9 firewall & SELinux (allow Caddy -> 127.0.0.1:8001)
sudo firewall-cmd --permanent --add-service=http
sudo firewall-cmd --permanent --add-service=https
sudo firewall-cmd --reload
sudo setsebool -P httpd_can_network_connect 1

# 4. Install systemd service & Caddyfile
sudo cp /opt/james/deploy/james-mcp.service /etc/systemd/system/james-mcp.service
sudo cp /opt/james/deploy/Caddyfile /etc/caddy/Caddyfile

sudo systemctl daemon-reload
sudo systemctl enable --now james-mcp
sudo systemctl enable --now caddy

echo "=== Setup Complete ==="
echo "Open https://140.245.203.217.sslip.io/ in your browser to generate MCP URLs for Gemini & ChatGPT!"
