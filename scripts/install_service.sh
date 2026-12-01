#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$unit_dir"
cat > "$unit_dir/clickup-techtime.service" <<EOF
[Unit]
Description=ClickUp to TechTime local agent
After=graphical-session.target
[Service]
Type=simple
WorkingDirectory=$project_dir
EnvironmentFile=%h/.config/clickup-techtime/agent.env
ExecStart=$project_dir/.venv/bin/python -m src.main run
Restart=on-failure
RestartSec=10
[Install]
WantedBy=graphical-session.target
EOF
systemctl --user daemon-reload
echo "Installed $unit_dir/clickup-techtime.service; review environment before enabling."
