#!/usr/bin/env bash
# Fast path (~5ms): toggle the resident daemon over DBus if it is already running.
if [[ "${1:-}" != "--daemon" ]]; then
    if busctl --user call dev.mirrormira.hsr-launcher /dev/mirrormira/hsr_launcher \
        org.freedesktop.Application Activate 'a{sv}' 0 >/dev/null 2>&1; then
        exit 0
    fi
fi

# Cold start: preload libgtk4-layer-shell before libwayland-client.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec env LD_PRELOAD=/usr/lib/libgtk4-layer-shell.so \
    python3 "${SCRIPT_DIR}/hsr_launcher.py" "$@"
