#!/usr/bin/env bash
set -euo pipefail

install_pcbot=1
setup_mode=ask      # ask | yes | no
for arg in "$@"; do
  case "$arg" in
    --no-pcbot) install_pcbot=0 ;;
    --setup)    setup_mode=yes ;;
    --no-setup) setup_mode=no ;;
    -h|--help)
      cat <<'EOF'
Usage: ./install.sh [--no-pcbot] [--setup | --no-setup]
  --no-pcbot  do not install the Remote PC backend (pcbot) or its setup tool
  --setup     run the guided Remote PC setup even if it is already configured
  --no-setup  never offer the guided Remote PC setup
By default the guided setup is offered on a fresh install when run in a terminal.
EOF
      exit 0
      ;;
    *) printf 'Unknown option: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/hsr-launcher"
bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"

install -d -- "$config_dir" "$config_dir/assets" "$config_dir/assets/sidebar"
install -m 644 -- "$source_dir/hsr_launcher.py" "$config_dir/hsr_launcher.py"
install -m 644 -- "$source_dir/style.css" "$config_dir/style.css"
install -m 755 -- "$source_dir/launch.sh" "$config_dir/launch.sh"
install -m 644 -- "$source_dir/README.md" "$config_dir/README.md"

find "$source_dir/assets" -maxdepth 1 -type f -exec install -m 644 -t "$config_dir/assets/" {} +
if [ -d "$source_dir/assets/sidebar" ]; then
  find "$source_dir/assets/sidebar" -maxdepth 1 -type f -exec install -m 644 -t "$config_dir/assets/sidebar/" {} +
fi

# ── Remote PC: backend (pcbot) and guided setup ──────────────────────────────
if [ "$install_pcbot" = 1 ]; then
  install -d -- "$bin_dir"
  if command -v uv >/dev/null 2>&1; then
    install -m 755 -- "$source_dir/pcbot/pcbot" "$bin_dir/pcbot"
    printf 'Installed pcbot (Remote PC backend) into %s\n' "$bin_dir"
  else
    printf 'Skipped pcbot: "uv" is not installed (https://docs.astral.sh/uv/). Re-run ./install.sh afterwards.\n' >&2
  fi

  if command -v python3 >/dev/null 2>&1; then
    install -m 755 -- "$source_dir/remote-pc-setup" "$bin_dir/remote-pc-setup"
    configured=0
    "$bin_dir/remote-pc-setup" --is-configured && configured=1

    run_setup=0
    if [ "$setup_mode" = yes ]; then
      run_setup=1
    elif [ "$setup_mode" = ask ] && [ "$configured" = 0 ]; then
      if [ -t 0 ] && [ -t 1 ]; then
        printf '\nThe Remote PC wheel (wake, reboot, shut down, status light, connect) is not set up yet.\n'
        read -r -p 'Run the guided setup now? [Y/n] ' reply || reply=n
        case "${reply:-Y}" in [Yy]*) run_setup=1 ;; esac
      else
        printf 'Remote PC wheel is not set up: run  remote-pc-setup  in a terminal to configure it.\n'
      fi
    fi

    if [ "$run_setup" = 1 ]; then
      "$bin_dir/remote-pc-setup" --no-restart || printf 'Remote PC setup did not finish; re-run it with:  remote-pc-setup\n'
    fi
  else
    printf 'Skipped the guided Remote PC setup: python3 is required.\n' >&2
  fi
fi

# ── Restart the daemon last so it picks up everything above ──────────────────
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

if [ "$install_pcbot" = 1 ] && [ ! -f "${XDG_CONFIG_HOME:-$HOME/.config}/pcbot/session.session" ] \
   && command -v pcbot >/dev/null 2>&1; then
  printf 'Next: run  pcbot login  once (needs api_id/api_hash from https://my.telegram.org)\n'
fi
