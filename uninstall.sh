#!/usr/bin/env bash
# Removes the keep-alive user service and script.
set -euo pipefail

systemctl --user disable --now xbox-bt-keepalive.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/xbox-bt-keepalive.service" \
      "$HOME/.local/bin/xbox-bt-keepalive.py"
systemctl --user daemon-reload

echo "Uninstalled."
