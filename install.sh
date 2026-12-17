#!/usr/bin/env bash
set -euo pipefail

install_pcbot=1
for arg in "$@"; do
  case "$arg" in
    --no-pcbot) install_pcbot=0 ;;
    -h|--help)
      printf 'Usage: ./install.sh [--no-pcbot]\n  --no-pcbot  do not install the pcbot Remote PC backend\n'
      exit 0
      ;;
    *) printf 'Unknown option: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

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

if [ "$install_pcbot" = 1 ]; then
  bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"
  if command -v uv >/dev/null 2>&1; then
    install -d -- "$bin_dir"
    install -m 755 -- "$source_dir/pcbot/pcbot" "$bin_dir/pcbot"
    printf 'Installed pcbot (Remote PC backend) into %s\n' "$bin_dir"
    if [ ! -f "${XDG_CONFIG_HOME:-$HOME/.config}/pcbot/session.session" ]; then
      printf 'Next: run  pcbot login  once (needs api_id/api_hash from https://my.telegram.org)\n'
    fi
  else
    printf 'Skipped pcbot: "uv" is not installed (https://docs.astral.sh/uv/). Re-run ./install.sh afterwards.\n' >&2
  fi
fi
