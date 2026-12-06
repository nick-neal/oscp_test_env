#!/usr/bin/env bash
# Prepares this checkout to run the playbooks. Run it on the Proxmox host (as root).
set -euo pipefail
cd "$(dirname "$0")"

if command -v apt-get >/dev/null 2>&1; then
  #apt-get update -qq
  apt-get install -y -qq python3-venv python3-pip xorriso >/dev/null
fi

python3 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet 'ansible-core>=2.17,<2.19' pywinrm passlib
.venv/bin/ansible-galaxy collection install -r requirements.yml -p ./collections

mkdir -p .secrets
chmod 700 .secrets

cat <<'EOF'

Controller ready. Next:
  source .venv/bin/activate
  make build        # ~2-3 hours on first run (Windows installs dominate)
EOF
