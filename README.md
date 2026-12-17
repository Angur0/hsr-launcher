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
- **Remote PC Wheel**
  - A sidebar button (monitor icon) opens a second radial wheel, styled and animated like the power wheel, with **Wake**, **Wake & Wait**, **Check Status**, **Connect**, **Reboot** and **Shut Down**.
  - **Connect** (only shown when `[pc] connect` is set) opens a remote session with your own command, for example a Parsec link. It is dimmed and cannot be hovered, clicked or reached with the keyboard while the PC is offline, and picking it closes the launcher.
  - **Reboot** and **Shut Down** need a second pick within 5 seconds ("Select again to confirm" shows in the hub); the other sectors run at once.
  - Picking a sector runs the backend command in the background while the launcher stays open. Progress and results appear as an HSR-style **status card inside the panel** (bottom of the main area): a spinner while it works, then green (success), grey (PC offline) or red (error) with a countdown bar. Click the card to dismiss it. Nothing is drawn over the rest of your desktop. If you close the launcher before a command finishes, the result is shown the next time you open it.
  - The medallion in the middle of the PC wheel is a live status light: **green** when the PC is online, **red** when it is off, black when unknown. It comes from a direct LAN check (no Telegram message), refreshed every 3 seconds while the wheel is open. Picking **Check Status** with a `host` set is a silent refresh too: the wheel stays open, the wedge flashes, and no toast or Telegram message is produced (without `host` it runs `pcbot status` and shows a card). Enable it with `[pc] host = <PC IP>` and optionally `port = 445` (default) in `settings.ini`.
  - The default backend is `pcbot` (Telegram Wake-on-LAN bot client, bundled in `pcbot/` and installed by `install.sh`); override it with `[pc] command = ...` in `settings.ini`.
  - Backend contract: `<command> wake|wakewait|status|reboot --yes|shutdown --yes`, exit `0` = success/online, `1` = negative/offline, output text is shown on the status card. `shutdown --yes` must also answer the bot's own confirmation: `pcbot` sends `/shutdown` and then `yes` within the bot's 5-second window, so the launcher's second pick is the only confirmation you give.
- **Full Keyboard Navigation**
  - `Up` / `Down` / `Left` / `Right`: Navigate apps grid (2D across wide pinned cards and square tiles), radial wheel, clipboard list, and settings.
  - `Tab` / `Shift+Tab`: Step through sidebar buttons (`Notifications`, `Clipboard`, `Screenshot`, `Remote PC`, `Settings`, `Power Menu`, `Close`) and back to search.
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
   ./install.sh            # add --no-pcbot to skip the Remote PC backend
   ```
   The installer also installs `pcbot` and the guided `remote-pc-setup` tool into `~/.local/bin` (`pcbot` needs [uv](https://docs.astral.sh/uv/)). On a fresh install, run in a terminal, it offers to run the guided Remote PC setup straight away (`--setup` forces it, `--no-setup` skips it).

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

## Remote PC setup

The Remote PC wheel controls another computer (wake, reboot, shut down) through a small ESP32
Wake-on-LAN device and its Telegram bot.

### Guided setup

`remote-pc-setup` configures the whole menu for you. It is offered by `./install.sh` on a fresh install, and you can run it at any time:

```bash
remote-pc-setup            # guided, re-runnable (existing values are offered as defaults)
remote-pc-setup --status   # show the current settings and checks, change nothing
```

It walks through five steps: the Telegram login for `pcbot`, a test that your bot answers, your PC's IP address
(suggested from the devices your computer has seen on the LAN), the status port (auto-detected while the PC is on),
and how the **Connect** sector opens a session (Parsec, with the peer id taken from Parsec's history, RDP, your own
command, or none). It writes the `[pc]` section of `settings.ini` (keeping a `settings.ini.bak`) and restarts the
launcher. For scripts, everything has a flag:

```bash
remote-pc-setup --yes --host 192.168.1.50 --port 445 --connect parsec:<peer id> --no-restart
remote-pc-setup --yes --host 192.168.1.50 --connect none     # no Connect sector
```

The setup does not create the Wake-on-LAN bot, the ESP32 or the PC agent; those are in the ESP32 project (see its README).

### What it configures (manual reference)

The launcher needs three things:

1. **The bot and the ESP32 firmware** (a separate project; see its own README). The bot only accepts
   commands from your Telegram account, and asks for a `yes` reply within 5 seconds before it
   reboots or shuts the PC down.
2. **`pcbot`**, installed by `./install.sh`. It logs in to Telegram as *you* and talks to the bot:
   ```bash
   pcbot login      # one time: api_id/api_hash from https://my.telegram.org, phone number, login code
   pcbot status     # quick end-to-end check
   ```
3. **Settings** in `~/.config/hsr-launcher/settings.ini` (all optional):
   ```ini
   [pc]
   host = 192.168.1.50     # the PC's IP; enables the status light and the silent Check Status
   port = 445              # TCP port that is open while the PC is on (445 Windows file sharing, 3389 RDP, 22 SSH)
   command = pcbot         # backend command; see the contract above
   connect = parsecd peer_id=<host peer id>   # what the Connect sector runs ({host} is replaced by host)
   ```

| Key | Default | Effect |
| :--- | :--- | :--- |
| `host` | empty | Without it the medallion stays black and Check Status runs `pcbot status` (one Telegram message plus a card). |
| `port` | `445` | Port probed on `host` to decide green or red. |
| `command` | `pcbot` | Backend executable and arguments. It is looked up on `PATH` and in `~/.local/bin`. |
| `connect` | empty | Shell command for the **Connect** sector; without it the sector is not shown. `{host}` is replaced by `host`, so an RDP client works too (`xfreerdp /v:{host}`). Selectable only while the PC is online (or when no `host` is set, since the state is then unknown). |

For Parsec, use `parsecd peer_id=<id>` (Parsec's documented command line: it starts the app and connects straight to
that online computer; you must already be logged in to Parsec). The id is shown in Parsec's Computers tab; if you have
connected to that computer before, it is also the `host_peer_id` in `~/.parsec/metrics_client.json`. Note that a
`parsec://…` link is *not* accepted on the command line.

`pcbot` stores its login in `~/.config/pcbot/` (mode 600). That session is a full login to your Telegram
account: never commit or share it, and run `pcbot logout` to end it.

---

## Files

| File | Purpose |
| :--- | :--- |
| `hsr_launcher.py` | Main GTK4 + LayerShell launcher, clipboard watcher/UI, animated Cairo radial wheel, and D-Bus daemon |
| `style.css` | HSR glassmorphism, tile, sidebar capsule, clipboard, and animation styling |
| `launch.sh` | Fast-path D-Bus toggle script with portable `SCRIPT_DIR` resolution and cold-start `LD_PRELOAD` fallback |
| `install.sh` | Installs launcher files & assets into `~/.config/hsr-launcher` and restarts the running daemon |
| `pcbot/` | Telegram Wake-on-LAN bot client (`pcbot`) used by the Remote PC wheel; installed to `~/.local/bin` by `install.sh` |
| `remote-pc-setup` | Guided, re-runnable setup for the whole Remote PC menu (login, PC address, status port, Connect); installed to `~/.local/bin` |
| `assets/` | Default wallpaper and sidebar/wheel SVG & WebP icons |
| `settings.ini` | Auto-generated user settings (side, wallpaper, opacity, font size, pinned apps, optional `[pc]` section) |
