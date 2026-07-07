#!/usr/bin/env bash
# Fix intermittent WSL2 DNS timeouts when Docker pulls from registry-1.docker.io.
# Symptom: "lookup registry-1.docker.io on 10.255.255.254:53: i/o timeout"
#
# Run inside WSL (not PowerShell):
#   cd "/mnt/c/Users/miniOrange/Projects/Ai Project/Legal_AI_FULL/Legal ai"
#   sed -i 's/\r$//' scripts/fix-wsl-docker-dns.sh   # only if you see bash\r errors
#   chmod +x scripts/fix-wsl-docker-dns.sh
#   sudo bash scripts/fix-wsl-docker-dns.sh
#
# Then from Windows PowerShell (once):  wsl --shutdown
# Re-open WSL and rebuild:              sudo docker compose build

set -euo pipefail

if [[ "${EUID:-0}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0" >&2
  exit 1
fi

echo "==> Stopping Docker..."
service docker stop 2>/dev/null || true

echo "==> Configuring WSL to stop overwriting /etc/resolv.conf..."
mkdir -p /etc
if grep -q 'generateResolvConf' /etc/wsl.conf 2>/dev/null; then
  sed -i 's/^generateResolvConf.*/generateResolvConf = false/' /etc/wsl.conf
else
  cat >> /etc/wsl.conf <<'EOF'

[network]
generateResolvConf = false
EOF
fi

echo "==> Setting stable DNS resolvers..."
rm -f /etc/resolv.conf
cat > /etc/resolv.conf <<'EOF'
nameserver 8.8.8.8
nameserver 1.1.1.1
nameserver 8.8.4.4
EOF
chmod 644 /etc/resolv.conf

echo "==> Configuring Docker daemon DNS..."
mkdir -p /etc/docker
if [[ -f /etc/docker/daemon.json ]]; then
  python3 - <<'PY'
import json
from pathlib import Path

path = Path("/etc/docker/daemon.json")
data = json.loads(path.read_text()) if path.read_text().strip() else {}
data["dns"] = ["8.8.8.8", "1.1.1.1"]
path.write_text(json.dumps(data, indent=2) + "\n")
PY
else
  cat > /etc/docker/daemon.json <<'EOF'
{
  "dns": ["8.8.8.8", "1.1.1.1"]
}
EOF
fi

echo "==> Starting Docker..."
service docker start
sleep 2

echo "==> Testing Docker Hub connectivity..."
if docker pull eclipse-temurin:21-jre-alpine; then
  echo
  echo "SUCCESS: Docker can reach Docker Hub."
  echo "Next: cd to Legal ai and run: sudo docker compose build"
else
  echo
  echo "Pull still failed. From Windows PowerShell run:  wsl --shutdown"
  echo "Then reopen WSL and run this script again."
  exit 1
fi
