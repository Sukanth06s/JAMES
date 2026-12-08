#!/usr/bin/env bash
set -euo pipefail

GCE_IP="34.58.153.90"
BRANCH="ORINIGINAL-actual-gemini"
REPO_URL="https://github.com/Sukanth06s/JAMES.git"
APP_DIR="/opt/james"

echo "=== JAMES Google Cloud Ubuntu 24.04 Setup (${GCE_IP}) ==="

# 1. System packages (Python 3.12 + git + ufw + Caddy)
sudo apt-get update
sudo apt-get install -y git python3 python3-venv python3-pip curl ufw caddy

# 2. Dedicated non-root service user
if ! id -u james >/dev/null 2>&1; then
  sudo useradd --system --no-create-home --shell /usr/sbin/nologin james
fi

# 3. Clone or update application directory
sudo mkdir -p "${APP_DIR}"
sudo chown -R "$(id -un):$(id -gn)" "${APP_DIR}"

if [ ! -d "${APP_DIR}/.git" ]; then
  git clone -b "${BRANCH}" "${REPO_URL}" "${APP_DIR}"
else
  git -C "${APP_DIR}" fetch origin
  git -C "${APP_DIR}" checkout "${BRANCH}"
  git -C "${APP_DIR}" pull --ff-only origin "${BRANCH}"
fi

# 4. Python virtual environment & dependencies
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --upgrade pip
"${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt"

# 5. Prepare persistent directories & pre-warm FastEmbed as `james`
sudo mkdir -p "${APP_DIR}/memory" "${APP_DIR}/.cache/fastembed" "${APP_DIR}/.cache/huggingface"
sudo chown -R james:james "${APP_DIR}"
sudo chmod 750 "${APP_DIR}/memory"

sudo -u james \
  FASTEMBED_CACHE_PATH="${APP_DIR}/.cache/fastembed" \
  HF_HOME="${APP_DIR}/.cache/huggingface" \
  "${APP_DIR}/.venv/bin/python" -c "from core.embeddings import get_embedding_model; assert get_embedding_model() is not None"

# 6. Ubuntu UFW firewall (also ensure HTTP/HTTPS are allowed in GCP VPC Firewall)
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable

# 7. Install systemd service & Caddyfile
sudo cp "${APP_DIR}/deploy/james-mcp.service" /etc/systemd/system/james-mcp.service
sudo cp "${APP_DIR}/deploy/Caddyfile" /etc/caddy/Caddyfile

sudo systemctl daemon-reload
sudo systemctl enable --now james-mcp
sudo systemctl reload caddy || sudo systemctl enable --now caddy

# 8. Verify local health endpoint
sleep 2
curl -fsS http://127.0.0.1:8001/health
echo ""
echo "=== Setup Complete ==="
echo "Onboarding UI: https://${GCE_IP}.sslip.io/"
echo "MCP Endpoint:  https://${GCE_IP}.sslip.io/mcp"
