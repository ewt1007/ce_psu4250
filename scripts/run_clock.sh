#!/usr/bin/env bash
# Draw the clock once, or run it in the foreground until interrupted.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 -m src.main --config "$REPO_DIR/config/settings.json" "$@"
