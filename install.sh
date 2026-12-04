#!/usr/bin/env bash
set -euo pipefail

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/hsr-launcher"

install -d -- "$config_dir" "$config_dir/assets" "$config_dir/assets/sidebar"
install -m 644 -- "$source_dir/hsr_launcher.py" "$config_dir/hsr_launcher.py"
install -m 644 -- "$source_dir/style.css" "$config_dir/style.css"
install -m 755 -- "$source_dir/launch.sh" "$config_dir/launch.sh"
install -m 644 -- "$source_dir/README.md" "$config_dir/README.md"

find "$source_dir/assets" -maxdepth 1 -type f -exec install -m 644 -t "$config_dir/assets/" {} +
if [ -d "$source_dir/assets/sidebar" ]; then
  find "$source_dir/assets/sidebar" -maxdepth 1 -type f -exec install -m 644 -t "$config_dir/assets/sidebar/" {} +
fi

if pgrep -u "$USER" -f 'hsr_launcher\.py --daemon' >/dev/null 2>&1; then
  pkill -u "$USER" -f 'hsr_launcher\.py --daemon' || true
  for _ in $(seq 1 20); do
    pgrep -u "$USER" -f 'hsr_launcher\.py --daemon' >/dev/null 2>&1 || break
    sleep 0.05
  done
  if command -v niri >/dev/null 2>&1 && niri msg version >/dev/null 2>&1; then
    niri msg action spawn -- "$config_dir/launch.sh" --daemon >/dev/null 2>&1
  else
    nohup "$config_dir/launch.sh" --daemon </dev/null >/dev/null 2>&1 &
    disown || true
  fi
  printf 'Updated and restarted HSR Launcher daemon in %s\n' "$config_dir"
else
  printf 'Installed HSR Launcher into %s\n' "$config_dir"
fi
