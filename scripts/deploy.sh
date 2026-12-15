#!/usr/bin/env bash
# Copy the project to the board and restart the clock service if installed.
#
# Usage: scripts/deploy.sh [debian@HOST]
set -euo pipefail

HOST="${1:-debian@192.168.1.140}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REMOTE_DIR="${REMOTE_DIR:-ce_psu4250}"

echo "Copying $REPO_DIR to $HOST:$REMOTE_DIR"
rsync -az \
    --exclude ".git" \
    --exclude "__pycache__" \
    --exclude "*.pyc" \
    --exclude ".venv" \
    --exclude "config/calendars.local.json" \
    --exclude "config/webapp.local.json" \
    --exclude ".env" \
    "$REPO_DIR/" "$HOST:$REMOTE_DIR/"

echo "Running the test suite on the board"
ssh "$HOST" "cd $REMOTE_DIR && python3 -m unittest discover -s tests"

if ssh "$HOST" "systemctl list-unit-files oz64-clock.service >/dev/null 2>&1"; then
    echo "Restarting oz64-clock.service"
    ssh "$HOST" "sudo -n systemctl restart oz64-clock.service"
else
    echo "Service is not installed yet. On the board run:"
    echo "  cd ~/$REMOTE_DIR && sudo bash scripts/install_service.sh"
fi
