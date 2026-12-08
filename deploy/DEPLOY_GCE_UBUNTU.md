# Deploying JAMES MCP on Google Cloud Compute Engine (Ubuntu 24.04 LTS)

Target VM:
- **OS:** Ubuntu 24.04 LTS
- **Specs:** 2 vCPU, 4 GB RAM, 30 GB disk
- **External IP:** `34.58.153.90`
- **Branch:** `ORINIGINAL-actual-gemini`
- **HTTPS Domain (zero DNS setup):** `https://34.58.153.90.sslip.io`

---

## 1. Open HTTP & HTTPS in Google Cloud VPC Firewall

Before Caddy can obtain an automatic Let's Encrypt TLS certificate, ports `80` and `443` must be open in Google Cloud:

1. In **Google Cloud Console → Compute Engine → VM instances**, click your VM → **Edit**.
2. Under **Firewalls**, enable **Allow HTTP traffic** (`http-server`) and **Allow HTTPS traffic** (`https-server`), then click **Save**.
   *(Or via `gcloud` CLI:)*
   ```bash
   gcloud compute firewall-rules create allow-james-https \
     --allow=tcp:80,tcp:443 \
     --target-tags=http-server,https-server
   ```

---

## 2. SSH Into the VM & Run Setup

```bash
git clone -b ORINIGINAL-actual-gemini https://github.com/Sukanth06s/JAMES.git /tmp/james-src
bash /tmp/james-src/deploy/setup_gce_ubuntu.sh
```

The setup script (`deploy/setup_gce_ubuntu.sh`):
- Installs `git`, `python3`, `python3-venv`, `python3-pip`, `ufw`, and `caddy`.
- Creates a dedicated non-root system user `james` (`--no-create-home`, `nologin`).
- Sets up `/opt/james/.venv`, installs `requirements.txt`, and pre-warms `FastEmbed` (`BAAI/bge-small-en-v1.5`) into `/opt/james/.cache/fastembed`.
- Configures `ufw` to allow `OpenSSH`, `80/tcp`, and `443/tcp`.
- Installs `/etc/systemd/system/james-mcp.service` and `/etc/caddy/Caddyfile`, then starts both services.

*(Required for Auth-gated Setup UI)* Configure your dedicated Auth-only Supabase project and server secret in `/opt/james/.env` (`chmod 600 /opt/james/.env`, `chown james:james /opt/james/.env`), then restart `james-mcp`. Never commit `.env` or `memory/` files to Git:

```env
SUPABASE_URL=https://YOUR_AUTH_PROJECT_REF.supabase.co
SUPABASE_ANON_KEY=eyJhbGciOi...your_auth_project_anon_key...
ALLOWED_EMAILS=you@example.com
JAMES_SERVER_SECRET=replace_with_64_hex_chars
```

Notice that `DATABASE_URL` is **not** set here — the Auth Supabase project only verifies login accounts (`SUPABASE_URL` + `SUPABASE_ANON_KEY`), never stores any memories.

---

## 3. Verify Health & Logs

```bash
sudo systemctl status james-mcp caddy
curl -s http://127.0.0.1:8001/health
curl -s https://34.58.153.90.sslip.io/health
```

Expected `/health` JSON:
```json
{"status":"ok","service":"JAMES MCP","auth_configured":true,"memory_dir_writable":true,"latency_ms":0.15}
```

Live logs:
```bash
sudo journalctl -u james-mcp -f
sudo journalctl -u caddy -f
```

---

## 4. Sign In, Generate Isolated Tokens & Connect Gemini / ChatGPT

1. Open **`https://34.58.153.90.sslip.io/`** in your browser and sign in with an invited account from your Auth-only Supabase project (Email + Password or 6-digit Email OTP / Magic Link).
2. Create a profile for **Gemini** (e.g. label `gemini`) and choose either:
   - **Private isolated store on JAMES server** (`/opt/james/memory/users/<user_id>/`), or
   - **My own PostgreSQL + pgvector** (paste a separate memory Supabase/Neon `DATABASE_URL`).
3. Copy the generated URL (`https://34.58.153.90.sslip.io/mcp?token=jm_...`) or Bearer token.
4. Repeat with label `chatgpt` if you want ChatGPT and Gemini completely separate — or paste the **same** token into both to share one cross-model memory store. You can revoke any token anytime from the **My MCP Endpoints** list.

### Connect Gemini App
- **Settings → Connectors → `+ Custom`** → paste `https://34.58.153.90.sslip.io/mcp?token=<gemini_token>`.
- **Settings → Skills** → add `skills/james-memory/SKILL.md`.

### Connect ChatGPT
- **Settings → Connectors / Developer Mode → Add MCP Connector** → paste `https://34.58.153.90.sslip.io/mcp?token=<chatgpt_token>` (or base URL `https://34.58.153.90.sslip.io/mcp` with Bearer token).
