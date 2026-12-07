#!/usr/bin/env bash
# Installs the keep-alive as a systemd user service (no root needed).
set -euo pipefail
cd "$(dirname "$0")"

install -Dm755 xbox-bt-keepalive.py      "$HOME/.local/bin/xbox-bt-keepalive.py"
install -Dm644 xbox-bt-keepalive.service "$HOME/.config/systemd/user/xbox-bt-keepalive.service"

systemctl --user daemon-reload
systemctl --user enable --now xbox-bt-keepalive.service

echo "Installed. Follow the log with: journalctl --user -u xbox-bt-keepalive -f"
