#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y docker.io docker-compose-v2 git nginx python3-venv curl ca-certificates
systemctl enable --now docker
docker compose version
