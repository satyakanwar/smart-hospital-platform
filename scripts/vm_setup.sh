#!/usr/bin/env bash
# One-time setup of an Ubuntu 22.04/24.04 VM for the CityCare platform (Docker Engine + Compose + Python venv).
#   bash scripts/vm_setup.sh      (then log out and back in so the docker group applies)
set -euo pipefail
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi
sudo apt-get update -qq && sudo apt-get install -y -qq python3-venv unzip >/dev/null
python3 -m venv ~/citycare-venv
~/citycare-venv/bin/pip install -q httpx==0.29.0 faker==40.69.0
echo "Done. Log out and back in, then: cd ~/smart-hospital && docker compose up -d --build"
