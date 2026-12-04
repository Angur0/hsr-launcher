# HSR Launcher

A Honkai: Star Rail Phone Menu–inspired Wayland application launcher built with **Python**, **GTK 4**, and **gtk4-layer-shell** (designed for **Niri** on Arch / CachyOS).

---

## Features

- **Instant Toggle Daemon (`--daemon`)**
  - Runs pre-warmed in the background on D-Bus (`dev.mirrormira.hsr-launcher`).
  - `launch.sh` resolves its own directory dynamically and sends a D-Bus `Activate` call via `busctl` for near-instant open/close animations (`230ms` slide-in / `180ms` slide-out).
  - Clicking anywhere outside the launcher panel dismisses it cleanly via a transparent fullscreen LayerShell stage.
  - Live `Gio.FileMonitor` reloads `.desktop` entries automatically when apps are installed or removed.
- **Pinned Apps & Unified 4-Column Grid**
  - Pin up to **4** apps via right-click context menu or `Ctrl+P`.
  - Pinned apps appear as wide `2×1` HSR rectangles stacked down the left columns first, while unpinned apps fill the remaining space beside them until more slots are pinned.
  - Monochrome silver-gradient icon styling with disk caching (`~/.cache/hsr-launcher/icons`).
  - Clean child process launching: strips `libgtk4-layer-shell.so` from `LD_PRELOAD` for launched apps, honors `Path=`, `TryExec`, `OnlyShowIn` / `NotShowIn`, and wraps `Terminal=true` apps automatically (`alacritty`, `kitty`, `foot`, `wezterm`, `ghostty`, `xdg-terminal-exec`).
- **Native Split-Pane Clipboard Manager**
  - Captures text and image clipboard copies in real time using `wl-paste --watch` and stores persistent history in `~/.local/share/hsr-launcher/clipboard/`.
  - Expands smoothly (`780px` wide) to show a filterable entry list with thumbnails, timestamps, and byte sizes alongside a live image/text preview pane with **Copy**, **Pin**, **Delete**, and **Clear Unpinned** actions.
- **HSR Radial Power Wheel**
  - Panel-centered 5-sector frosted radial wheel (`Lock Screen`, `Suspend`, `Log Out`, `Reboot`, `Shut Down`) rendered in Cairo with pure white icons, golden active wedge highlight, and soft outer perimeter fade.
  - Animated via `GdkFrameClock` (`add_tick_callback`): smooth backdrop fade, dial pop-in with rotational settle and dual gold rim sweep arcs, staggered clockwise icon reveal, shortest-arc gliding highlight wedge with orbiting center medallion compass arc and crossfaded labels, confirm burst, and collapse close animation.
- **Dynamic Profile Header & Live Settings**
  - Displays OS & kernel info, battery gauge, circular avatar, `System Uptime`, `Date & Time`, and home directory `Storage Space` bar.
  - Settings panel lets you switch panel side (`Left` / `Right`), pick local wallpapers (from `assets/`, `~/.config/noctalia/wallpapers`, `~/Pictures/Wallpaper`, `~/Pictures/Wallpapers`) or custom images via the system file picker, adjust wallpaper brightness scrim, and scale UI font size (`8–18 px`) live.
- **Full Keyboard Navigation**
  - `Up` / `Down` / `Left` / `Right`: Navigate apps grid (2D across wide pinned cards and square tiles), radial wheel, clipboard list, and settings.
  - `Tab` / `Shift+Tab`: Step through sidebar buttons (`Notifications`, `Clipboard`, `Screenshot`, `Settings`, `Power Menu`, `Close`) and back to search.
  - `Ctrl+P`: Pin/unpin focused app or clipboard entry.
  - `Home` / `End`: Jump to first/last app tile; typing on a focused tile filters search immediately.
  - `Esc`: Dismiss active popup/clipboard view or close the launcher.

---

## Dependencies

- **Python 3** with **PyGObject** (`Gtk 4.0`, `Gdk 4.0`, `GLibUnix 2.0`, `Gtk4LayerShell 1.0`)
- **PyCairo** (`cairo`) & **Pillow** (`PIL`)
- **librsvg** (`rsvg-convert`) for SVG icon rendering
- **wl-clipboard** (`wl-copy`, `wl-paste`) for native clipboard capture & pasting
- **systemd** (`busctl`, `systemctl`, `loginctl`)
- **Niri** (screenshot & session integration) and **Noctalia** (optional notification center trigger & accent color sync)
- **D-DIN** font (recommended for authentic HSR typography)

---

## Setup & Usage

1. Clone the repository and run the installer (installs into `~/.config/hsr-launcher` without overwriting `settings.ini`, and restarts any running daemon):
   ```bash
   git clone https://github.com/Angur0/hsr-launcher.git ~/Projects/hsr-launcher
   cd ~/Projects/hsr-launcher
   ./install.sh
   ```

2. Autostart the background daemon in Niri (`~/.config/niri/cfg/autostart.kdl`):
   ```kdl
   spawn-at-startup "/home/<your-user>/.config/hsr-launcher/launch.sh" "--daemon"
   ```

3. Bind your launcher hotkey in Niri (`~/.config/niri/cfg/keybinds.kdl`):
   ```kdl
   Mod+D { spawn "/home/<your-user>/.config/hsr-launcher/launch.sh"; }
   ```

4. Optional avatar: place an image at `~/.face`, `~/.face.icon`, or `~/.cache/noctalia/avatar.png`.

---

## Files

| File | Purpose |
| :--- | :--- |
| `hsr_launcher.py` | Main GTK4 + LayerShell launcher, clipboard watcher/UI, animated Cairo radial wheel, and D-Bus daemon |
| `style.css` | HSR glassmorphism, tile, sidebar capsule, clipboard, and animation styling |
| `launch.sh` | Fast-path D-Bus toggle script with portable `SCRIPT_DIR` resolution and cold-start `LD_PRELOAD` fallback |
| `install.sh` | Installs launcher files & assets into `~/.config/hsr-launcher` and restarts the running daemon |
| `assets/` | Default wallpaper and sidebar/wheel SVG & WebP icons |
| `settings.ini` | Auto-generated user settings (side, wallpaper, opacity, font size, pinned apps) |
