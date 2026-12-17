#!/usr/bin/env python3
"""
HSR Phone-Style App Launcher
CachyOS + Niri (Wayland) · GTK4 + Gtk4LayerShell

Profile resolved dynamically at startup:
  - Display name  : /etc/passwd GECOS → $USER fallback
  - Avatar        : ~/.cache/noctalia/avatar.png → ~/.face → initials
  - Accent color  : ~/.config/niri/noctalia.kdl active-color → #c8a96e

Settings saved to ~/.config/hsr-launcher/settings.ini
Run:  ~/.config/hsr-launcher/launch.sh
"""

import os
import sys
import io
import json
import time
import fcntl
import pwd
import re
import math
import datetime
import hashlib
import signal
import shutil
import shlex
import subprocess
import configparser
import glob
from PIL import Image, ImageFilter, ImageChops

CLIP_DATA_DIR   = os.path.expanduser("~/.local/share/hsr-launcher/clipboard")
CLIP_BLOBS_DIR  = os.path.join(CLIP_DATA_DIR, "blobs")
CLIP_INDEX_PATH = os.path.join(CLIP_DATA_DIR, "index.json")
CLIP_LOCK_PATH  = os.path.join(CLIP_DATA_DIR, ".lock")
CLIP_MAX_ITEMS  = 100


def _fmt_bytes_plain(n: int) -> str:
    if n >= 1_048_576:
        return f"{n / 1_048_576:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def load_clipboard_history() -> list[dict]:
    if not os.path.isfile(CLIP_INDEX_PATH):
        return []
    try:
        with open(CLIP_INDEX_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def save_clipboard_history(items: list[dict]):
    os.makedirs(CLIP_DATA_DIR, exist_ok=True)
    tmp = CLIP_INDEX_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    os.replace(tmp, CLIP_INDEX_PATH)


def capture_current_clipboard() -> bool:
    """Read current Wayland clipboard via wl-paste and persist into history."""
    if os.environ.get("CLIPBOARD_STATE", "data") in ("nil", "clear"):
        return False
    if not shutil.which("wl-paste"):
        return False
    try:
        types = subprocess.check_output(
            ["wl-paste", "--list-types"], stderr=subprocess.DEVNULL, text=True, timeout=2
        ).splitlines()
    except Exception:
        return False

    types = [t.strip() for t in types if t.strip()]
    if not types or any("passwordmanager" in t.lower() for t in types):
        return False

    img_mimes = ("image/png", "image/jpeg", "image/webp", "image/bmp", "image/gif")
    chosen_img = next((m for m in img_mimes if m in types), None)

    entry = None
    now = time.time()
    os.makedirs(CLIP_BLOBS_DIR, exist_ok=True)

    if chosen_img:
        try:
            raw = subprocess.check_output(
                ["wl-paste", "--type", chosen_img], stderr=subprocess.DEVNULL, timeout=3
            )
        except Exception:
            return False
        if not raw:
            return False
        sha = hashlib.sha256(raw).hexdigest()
        w, h, fmt = 0, 0, chosen_img.split("/", 1)[1].upper()
        try:
            im = Image.open(io.BytesIO(raw))
            w, h = im.size
            if im.format:
                fmt = im.format.upper()
            out_buf = io.BytesIO()
            im.save(out_buf, format="PNG")
            png_bytes = out_buf.getvalue()
        except Exception:
            png_bytes = raw
        ext = "png"
        entry_id = f"{int(now * 1000)}-{sha[:8]}"
        rel_blob = os.path.join("blobs", f"{entry_id}.{ext}")
        entry = {
            "id": entry_id,
            "sha256": sha,
            "kind": "image",
            "mime": "image/png",
            "fmt": fmt,
            "size": len(raw),
            "width": w,
            "height": h,
            "preview": "Image",
            "blob": rel_blob,
            "text": None,
            "timestamp": now,
            "pinned": False,
        }
        blob_abs = os.path.join(CLIP_DATA_DIR, rel_blob)
    else:
        txt_mimes = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "TEXT", "STRING")
        chosen_txt = next((m for m in txt_mimes if m in types), None)
        if not chosen_txt:
            return False
        try:
            raw = subprocess.check_output(
                ["wl-paste", "--no-newline", "--type", chosen_txt],
                stderr=subprocess.DEVNULL, timeout=2,
            )
        except Exception:
            return False
        text = raw.decode("utf-8", errors="replace")
        if not text:
            return False
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        single = " ".join(text.strip().splitlines()) or text.strip() or "(whitespace)"
        entry_id = f"{int(now * 1000)}-{sha[:8]}"
        entry = {
            "id": entry_id,
            "sha256": sha,
            "kind": "text",
            "mime": "text/plain;charset=utf-8",
            "fmt": "TXT",
            "size": len(text.encode("utf-8")),
            "lines": max(1, len(text.splitlines())),
            "preview": single[:140],
            "blob": None,
            "text": text[:200_000],
            "timestamp": now,
            "pinned": False,
        }
        png_bytes = None
        blob_abs = None

    with open(CLIP_LOCK_PATH, "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        items = load_clipboard_history()
        existing = next((it for it in items if it.get("sha256") == entry["sha256"]), None)
        if existing is not None:
            existing["timestamp"] = now
            items = [existing] + [it for it in items if it is not existing]
        else:
            if blob_abs and png_bytes is not None:
                with open(blob_abs, "wb") as bf:
                    bf.write(png_bytes)
            items.insert(0, entry)
            pinned = [it for it in items if it.get("pinned")]
            unpinned = [it for it in items if not it.get("pinned")]
            dropped = unpinned[CLIP_MAX_ITEMS:]
            for d in dropped:
                b = d.get("blob")
                if b:
                    try:
                        os.remove(os.path.join(CLIP_DATA_DIR, b))
                    except OSError:
                        pass
            items = pinned + unpinned[:CLIP_MAX_ITEMS]
        save_clipboard_history(items)
    return True


if "--clip-hook" in sys.argv:
    try:
        capture_current_clipboard()
    except Exception:
        pass
    sys.exit(0)

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("GLibUnix", "2.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk, Gdk, GLib, GLibUnix, Gio, Pango, Gtk4LayerShell
import cairo

# ─── Paths & Constants ────────────────────────────────────────────────────────

CONFIG_DIR           = os.path.expanduser("~/.config/hsr-launcher")
SIDEBAR_ICON_DIR     = os.path.join(CONFIG_DIR, "assets", "sidebar")
ICON_CACHE_DIR       = os.path.expanduser("~/.cache/hsr-launcher/icons")
WALLPAPER_IMPORT_DIR = os.path.expanduser("~/.local/share/hsr-launcher/wallpapers")
CSS_PATH             = os.path.join(CONFIG_DIR, "style.css")
SETTINGS_PATH        = os.path.join(CONFIG_DIR, "settings.ini")
DEFAULT_WALLPAPER    = os.path.join(CONFIG_DIR, "assets", "Wallpaper_Nameless_Journey.webp")
GRID_COLS         = 4
PANEL_WIDTH       = 490   # px — fixed width, full screen height
CLIPBOARD_WIDTH   = 780   # px — expanded split view for native clipboard manager
ICON_ALGO_VER     = "v4"


# ─── Persistent settings ──────────────────────────────────────────────────────

DEFAULT_FONT_SIZE = 11
MAX_PINNED        = 4

def load_settings() -> configparser.ConfigParser:
    cfg = configparser.ConfigParser(interpolation=None)
    cfg["launcher"] = {
        "side":              "right",   # left | right
        "bg_path":           DEFAULT_WALLPAPER if os.path.isfile(DEFAULT_WALLPAPER) else "",
        "bg_opacity":        "1.00",    # wallpaper visibility / panel opacity
        "font_size":         str(DEFAULT_FONT_SIZE),
        "pinned":            "[]",
        "hidden_wallpapers": "[]",
    }
    cfg.read(SETTINGS_PATH)
    return cfg


def save_settings(cfg: configparser.ConfigParser):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(SETTINGS_PATH, "w") as f:
        cfg.write(f)


# ─── Dynamic profile ──────────────────────────────────────────────────────────

def get_display_name() -> str:
    try:
        gecos = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
        if gecos:
            return gecos
    except Exception:
        pass
    return os.environ.get("USER", "User")


def get_avatar_path() -> str | None:
    for p in [
        os.path.expanduser("~/.cache/noctalia/avatar.png"),
        os.path.expanduser("~/.face"),
        os.path.expanduser("~/.face.icon"),
    ]:
        if os.path.isfile(p):
            return p
    return None


def get_accent_color() -> str:
    try:
        with open(os.path.expanduser("~/.config/niri/noctalia.kdl")) as f:
            m = re.search(r'active-color\s+"(#[0-9a-fA-F]{6,8})"', f.read())
            if m:
                return m.group(1)[:7]
    except Exception:
        pass
    return "#c8a96e"


def hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    if len(h) < 6:
        h = "c8a96e"
    return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255


def _clamp01(x: float) -> float:
    """Clamp value into [0.0, 1.0]."""
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else x)


def _ease_out_cubic(t: float) -> float:
    """Smooth deceleration curve for UI arrivals."""
    t = _clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def _ease_in_cubic(t: float) -> float:
    """Snappy acceleration curve for UI dismissals."""
    t = _clamp01(t)
    return t ** 3


def _ease_out_back(t: float, s: float = 1.25) -> float:
    """Crisp HSR-style ease-out with subtle overshoot."""
    t = _clamp01(t)
    u = t - 1.0
    return 1.0 + u * u * ((s + 1.0) * u + s)


def get_disk_usage():
    try:
        u = shutil.disk_usage(os.path.expanduser("~"))
        return u.used, u.total
    except Exception:
        return 0, 1


def fmt_bytes(n: int) -> str:
    if n >= 1_073_741_824:
        return f"{n / 1_073_741_824:.1f} GB"
    return f"{n // 1_048_576} MB"


def get_os_info() -> str:
    pretty = "Linux"
    try:
        with open("/etc/os-release") as f:
            for line in f:
                if line.startswith("PRETTY_NAME="):
                    pretty = line.split("=", 1)[1].strip().strip('"')
                    break
    except Exception:
        pass
    kernel = os.uname().release
    return f"{pretty} · {kernel}"


def get_battery_info() -> tuple[int, bool] | None:
    for p in sorted(glob.glob("/sys/class/power_supply/BAT*")):
        try:
            with open(os.path.join(p, "capacity")) as f:
                pct = int(f.read().strip())
            status = ""
            sp = os.path.join(p, "status")
            if os.path.isfile(sp):
                with open(sp) as f:
                    status = f.read().strip().lower()
            return max(0, min(100, pct)), status == "charging"
        except Exception:
            continue
    return None


def get_uptime_str() -> str:
    try:
        with open("/proc/uptime") as f:
            secs = int(float(f.read().split()[0]))
        days, rem = divmod(secs, 86400)
        hours, rem = divmod(rem, 3600)
        mins = rem // 60
        if days > 0:
            return f"{days}d {hours}h {mins}m"
        if hours > 0:
            return f"{hours}h {mins}m"
        return f"{mins}m"
    except Exception:
        return "—"


def get_datetime_str() -> str:
    return datetime.datetime.now().strftime("%a, %b %d · %H:%M")


# ─── App & Wallpaper discovery ────────────────────────────────────────────────

def clean_child_env() -> dict[str, str]:
    """Return environment without libgtk4-layer-shell.so in LD_PRELOAD."""
    env = os.environ.copy()
    preload = env.get("LD_PRELOAD", "")
    if preload:
        kept = [
            p for p in re.split(r"[:\s]+", preload.strip())
            if p and "libgtk4-layer-shell" not in p
        ]
        if kept:
            env["LD_PRELOAD"] = ":".join(kept)
        else:
            env.pop("LD_PRELOAD", None)
    return env


# Remote PC page: each action runs "<backend> <args>". The backend defaults to `pcbot`
# (see pcbot/ in this repo, installed by install.sh) and can be changed with
# [pc] command = ...  in settings.ini.
# Contract: exit 0 = success/online, 1 = negative result/offline, other = failure;
# stdout/stderr text is shown to the user. "shutdown --yes" must also answer the
# bot's own confirmation (pcbot sends /shutdown, then "yes" within the bot's 5 s window).
PC_ACTIONS = {
    "wake":     ("Waking the PC…",                             ["wake"]),
    "wakewait": ("Waking the PC and waiting until it is online…", ["wakewait"]),
    "status":   ("Checking status…",                           ["status"]),
    "reboot":   ("Rebooting the PC…",                          ["reboot", "--yes"]),
    "shutdown": ("Shutting the PC down…",                      ["shutdown", "--yes"]),
}
# Wheel picks that must be selected twice (the second pick within 5 s confirms).
PC_CONFIRM_CMDS = ("pc:reboot", "pc:shutdown")


PC_SETUP_HINT_SHORT = "pcbot is not installed. Run ./install.sh in the hsr-launcher repo, then pcbot login."
# Centre medallion of the PC wheel: (fill, ring) while the PC is online / offline.
PC_ONLINE_COLORS  = ((0.10, 0.46, 0.24), (0.47, 0.92, 0.63))
PC_OFFLINE_COLORS = ((0.56, 0.12, 0.10), (0.97, 0.53, 0.46))
PC_PROBE_INTERVAL_S = 3

PC_LABELS = {"wake": "Wake", "wakewait": "Wake & Wait", "status": "Check Status",
             "reboot": "Reboot", "shutdown": "Shut Down"}
PC_OK_TEXT = {
    "wake":     "Magic packet sent.",
    "wakewait": "PC is ONLINE.",
    "status":   "PC is ONLINE.",
    "reboot":   "PC is back ONLINE.",
    "shutdown": "Shutdown sent.",
}


def resolve_pc_backend(cfg: configparser.ConfigParser) -> list[str] | None:
    raw = cfg.get("pc", "command", fallback="pcbot").strip() or "pcbot"
    try:
        parts = shlex.split(raw)
    except ValueError:
        return None
    if not parts:
        return None
    exe = shutil.which(parts[0]) or shutil.which(
        parts[0], path=os.path.expanduser("~/.local/bin")
    )
    return [exe] + parts[1:] if exe else None


def _parse_exec_args(exec_raw: str, name: str = "", desktop_path: str = "") -> list[str]:
    """Split XDG Desktop Entry Exec string and expand/drop field codes cleanly."""
    sentinel = "\x00PCT\x00"
    prepared = exec_raw.replace("%%", sentinel)
    try:
        tokens = shlex.split(prepared)
    except ValueError:
        cleaned = re.sub(r"%[a-zA-Z]", "", prepared).replace(sentinel, "%").strip()
        return ["/bin/sh", "-c", cleaned] if cleaned else []

    args = []
    for tok in tokens:
        if re.fullmatch(r"%[fFuUdDnNickvm]", tok):
            if tok == "%c" and name:
                args.append(name)
            elif tok == "%k" and desktop_path:
                args.append(desktop_path)
            continue
        tok = tok.replace("%c", name).replace("%k", desktop_path)
        tok = re.sub(r"%[fFuUdDnNivm]", "", tok)
        tok = tok.replace(sentinel, "%")
        if tok:
            args.append(tok)
    return args


def _wrap_terminal_args(args: list[str]) -> list[str]:
    """Wrap command args in the system's available terminal emulator."""
    candidates = [
        ("xdg-terminal-exec", []),
        ("alacritty", ["-e"]),
        ("kitty", []),
        ("foot", []),
        ("wezterm", ["start", "--"]),
        ("ghostty", ["-e"]),
        ("gnome-terminal", ["--"]),
        ("xterm", ["-e"]),
    ]
    for term, flags in candidates:
        term_path = shutil.which(term)
        if term_path:
            return [term_path, *flags, *args]
    return args


def parse_desktop_files() -> list[dict]:
    dirs = [
        os.path.expanduser("~/.local/share/applications"),
        "/usr/share/applications",
        "/usr/local/share/applications",
    ]
    desktops = {
        d.strip().lower()
        for d in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
        if d.strip()
    }
    apps, seen = [], set()
    for d in dirs:
        for path in sorted(glob.glob(os.path.join(d, "*.desktop"))):
            cp = configparser.RawConfigParser(strict=False)
            try:
                cp.read(path, encoding="utf-8")
            except Exception:
                continue
            if not cp.has_section("Desktop Entry"):
                continue
            sec = cp["Desktop Entry"]
            if sec.get("Type", "") != "Application":
                continue
            if sec.get("Hidden", "false").lower() == "true":
                continue
            if sec.get("NoDisplay", "false").lower() == "true":
                continue

            only_in = {x.strip().lower() for x in sec.get("OnlyShowIn", "").split(";") if x.strip()}
            if only_in and desktops and not (only_in & desktops):
                continue
            not_in = {x.strip().lower() for x in sec.get("NotShowIn", "").split(";") if x.strip()}
            if not_in and (not_in & desktops):
                continue

            try_exec = sec.get("TryExec", "").strip()
            if try_exec and not shutil.which(try_exec) and not os.path.exists(try_exec):
                continue

            name     = sec.get("Name", "").strip()
            exec_raw = sec.get("Exec", "").strip()
            icon     = sec.get("Icon", "").strip()
            if not name or not exec_raw or name in seen:
                continue
            seen.add(name)
            apps.append({
                "name": name,
                "exec": exec_raw,
                "icon": icon,
                "terminal": sec.get("Terminal", "false").strip().lower() == "true",
                "cwd": sec.get("Path", "").strip(),
                "desktop": path,
            })
    apps.sort(key=lambda a: a["name"].lower())
    return apps


def _is_under_dir(path: str, directory: str) -> bool:
    if not path or not directory:
        return False
    try:
        real_p = os.path.realpath(path)
        real_d = os.path.realpath(directory)
        return os.path.commonpath([real_p, real_d]) == real_d
    except ValueError:
        return False


def _is_builtin_wallpaper(path: str) -> bool:
    return _is_under_dir(path, os.path.join(CONFIG_DIR, "assets"))


def _is_imported_wallpaper(path: str) -> bool:
    return _is_under_dir(path, WALLPAPER_IMPORT_DIR)


def _wallpaper_scan_dirs() -> list[str]:
    return [
        os.path.join(CONFIG_DIR, "assets"),
        WALLPAPER_IMPORT_DIR,
        os.path.expanduser("~/.config/noctalia/wallpapers"),
        os.path.expanduser("~/Pictures/Wallpaper"),
        os.path.expanduser("~/Pictures/Wallpapers"),
    ]


def _import_wallpaper_file(src_path: str) -> str:
    """Copy an external wallpaper into WALLPAPER_IMPORT_DIR so it persists and can be managed."""
    if not src_path or not os.path.isfile(src_path):
        return src_path
    for d in _wallpaper_scan_dirs():
        if _is_under_dir(src_path, d):
            return src_path

    os.makedirs(WALLPAPER_IMPORT_DIR, exist_ok=True)
    with open(src_path, "rb") as f:
        src_sha = hashlib.sha256(f.read()).hexdigest()

    for entry in sorted(os.listdir(WALLPAPER_IMPORT_DIR)):
        cand = os.path.join(WALLPAPER_IMPORT_DIR, entry)
        if os.path.isfile(cand):
            try:
                with open(cand, "rb") as f:
                    if hashlib.sha256(f.read()).hexdigest() == src_sha:
                        return cand
            except OSError:
                pass

    base = os.path.basename(src_path)
    dest = os.path.join(WALLPAPER_IMPORT_DIR, base)
    if os.path.exists(dest):
        stem, ext = os.path.splitext(base)
        dest = os.path.join(WALLPAPER_IMPORT_DIR, f"{stem}-{src_sha[:8]}{ext}")
    shutil.copy2(src_path, dest)
    return dest


def find_local_wallpapers(hidden: set[str] | None = None) -> list[str]:
    dirs = _wallpaper_scan_dirs()
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    skip = {"notification.webp", "phoneicon.webp", "avatar.png"}
    hidden_abs = {os.path.abspath(p) for p in (hidden or set())}
    seen_real = set()
    found = []
    for d in dirs:
        if not os.path.isdir(d):
            continue
        entries = os.listdir(d)
        if _is_under_dir(d, WALLPAPER_IMPORT_DIR):
            entries.sort(key=lambda e: os.path.getmtime(os.path.join(d, e)), reverse=True)
        else:
            entries.sort()
        for entry in entries:
            if entry.lower() in skip:
                continue
            p = os.path.join(d, entry)
            if not (os.path.isfile(p) and os.path.splitext(entry)[1].lower() in exts):
                continue
            if os.path.abspath(p) in hidden_abs:
                continue
            real_p = os.path.realpath(p)
            if real_p in seen_real:
                continue
            seen_real.add(real_p)
            found.append(p)
    return found[:16]


# ─── Layout & Window ──────────────────────────────────────────────────────────

class _FixedWidthLayout(Gtk.LayoutManager):
    """Clamp panel slot to exact PANEL_WIDTH/CLIPBOARD_WIDTH regardless of child natural width."""

    def __init__(self, width: int = PANEL_WIDTH):
        super().__init__()
        self._width = width

    def set_width(self, width: int):
        if width != self._width:
            self._width = width
            self.layout_changed()

    def do_measure(self, widget, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return (self._width, self._width, -1, -1)
        child = widget.get_first_child()
        if child is not None and child.should_layout():
            return child.measure(orientation, self._width)
        return (0, 0, -1, -1)

    def do_allocate(self, widget, width, height, baseline):
        child = widget.get_first_child()
        while child is not None:
            if child.should_layout():
                child.allocate(width, height, baseline, None)
            child = child.get_next_sibling()


class HSRToast(Gtk.Box):
    """HSR-styled status card shown inside the launcher panel (an overlay child).

    One card at a time: a new message replaces the current one, so a "working" card turns
    into its result instead of stacking. It never leaves the launcher panel.
    """

    ICONS = {
        "success": "toast-ok.svg",
        "error":   "toast-err.svg",
        "offline": "power.svg",
        "info":    "pc.svg",
    }
    DEFAULT_TIMEOUT = {"success": 4.5, "info": 4.5, "offline": 5.0, "error": 8.0}
    WORKING_LIMIT_S = 300   # safety net: a "working" card never stays forever

    def __init__(self):
        super().__init__(
            orientation=Gtk.Orientation.VERTICAL, spacing=0,
            halign=Gtk.Align.FILL, valign=Gtk.Align.END,
        )
        self.add_css_class("hsr-toast")
        self.set_visible(False)

        self._kind = "info"
        self._closing = False
        self._seq = 0
        self._limit_timer = 0
        self._tick_timer = 0
        self._deadline = 0.0
        self._duration = 1.0

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        row.add_css_class("hsr-toast-row")

        lead = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        lead.set_size_request(30, 30)
        self._spinner = Gtk.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self._icon = Gtk.Image(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self._icon.set_pixel_size(28)
        lead.append(self._spinner)
        lead.append(self._icon)
        row.append(lead)

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                        hexpand=True, valign=Gtk.Align.CENTER)
        self._title = Gtk.Label(xalign=0)
        self._title.add_css_class("hsr-toast-title")
        self._title.set_ellipsize(Pango.EllipsizeMode.END)
        self._text = Gtk.Label(xalign=0, wrap=True)
        self._text.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self._text.set_max_width_chars(30)
        self._text.add_css_class("hsr-toast-text")
        texts.append(self._title)
        texts.append(self._text)
        row.append(texts)

        self._bar = Gtk.ProgressBar()
        self._bar.add_css_class("hsr-toast-bar")

        self.append(row)
        self.append(self._bar)

        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: self.dismiss())
        self.add_controller(click)

    def _cancel_timers(self):
        for attr in ("_limit_timer", "_tick_timer"):
            src = getattr(self, attr)
            if src:
                GLib.source_remove(src)
                setattr(self, attr, 0)

    def _set_anim(self, state: str):
        for cls in ("anim-hidden", "anim-open", "anim-closing"):
            self.remove_css_class(cls)
        if state:
            self.add_css_class(f"anim-{state}")

    def show(self, title: str, text: str, kind: str = "info", timeout: float | None = None):
        self._seq += 1
        seq = self._seq
        self._closing = False
        self._cancel_timers()

        kind = kind if kind in ("working", "success", "error", "offline", "info") else "info"
        self.remove_css_class(f"kind-{self._kind}")
        self._kind = kind
        self.add_css_class(f"kind-{kind}")
        self._title.set_label(title)
        self._text.set_label(text)

        working = kind == "working"
        self._spinner.set_visible(working)
        self._spinner.set_spinning(working)
        self._icon.set_visible(not working)
        if not working:
            self._icon.set_from_file(os.path.join(SIDEBAR_ICON_DIR, self.ICONS[kind]))

        if working:
            self._bar.set_fraction(0.0)
            self._tick_timer = GLib.timeout_add(110, self._pulse)
            self._limit_timer = GLib.timeout_add_seconds(self.WORKING_LIMIT_S, self._on_limit)
        else:
            self._duration = max(0.5, timeout if timeout is not None
                                 else self.DEFAULT_TIMEOUT.get(kind, 4.5))
            self._deadline = time.monotonic() + self._duration
            self._bar.set_fraction(1.0)
            self._tick_timer = GLib.timeout_add(40, self._countdown)

        if not self.get_visible():
            self._set_anim("hidden")
            self.set_visible(True)

            def start() -> bool:
                if seq == self._seq and not self._closing:
                    self._set_anim("open")
                return False

            GLib.timeout_add(16, start)
        else:
            self._set_anim("open")

    def _pulse(self) -> bool:
        self._bar.pulse()
        return True

    def _countdown(self) -> bool:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0.0:
            self._tick_timer = 0
            self.dismiss()
            return False
        self._bar.set_fraction(remaining / self._duration)
        return True

    def _on_limit(self) -> bool:
        self._limit_timer = 0
        self.dismiss()
        return False

    def dismiss(self):
        if self._closing or not self.get_visible():
            return
        self._closing = True
        self._seq += 1
        seq = self._seq
        self._cancel_timers()
        self._set_anim("closing")

        def finish() -> bool:
            if self._closing and seq == self._seq:
                self.set_visible(False)
                self._closing = False
            return False

        GLib.timeout_add(190, finish)

    def reset(self):
        """Hide immediately (used when the launcher panel itself closes)."""
        self._seq += 1
        self._closing = False
        self._cancel_timers()
        self._spinner.set_spinning(False)
        self._set_anim("")
        self.set_visible(False)


class HSRLauncher(Gtk.ApplicationWindow):

    def __init__(self, app: Gtk.Application):
        super().__init__(
            application=app,
            title="hsr-launcher",
            decorated=False,
            resizable=True,
        )

        self._name              = get_display_name()
        self._avatar            = get_avatar_path()
        self._accent            = get_accent_color()
        self._os_info           = get_os_info()
        self._apps              = parse_desktop_files()
        self._query             = ""
        self._cfg               = load_settings()
        self._page              = "apps"
        self._closing           = False
        self._picking_bg        = False
        self._override_provider = None
        self._bat_area          = None
        self._uptime_lbl        = None
        self._datetime_lbl      = None
        self._storage_val_lbl   = None
        self._storage_bar       = None
        self._grid_scroll       = None
        self._app_grid          = None
        self._grid_cells        = []
        self._cell_at           = {}
        self._tile_btn_cache    = {}
        self._pinned_btn_cache  = {}
        self._nav_col           = 0
        self._tile_popover      = None
        self._sidebar_btns      = []
        self._pc_btn            = None
        self._toast             = None
        self._toast_pending     = None
        self._pc_working        = None
        self._pc_busy           = False
        self._pc_timeout_id     = 0
        self._pc_shutdown_armed = False
        self._pc_arm_timer      = 0
        self._pc_online         = None     # True / False / None (unknown or not configured)
        self._pc_probing        = False
        self._pc_probe_timer    = 0
        self._wheel_kind        = "power"
        self._wheel_defs        = {}
        self._wheel_icon_sets   = {}
        self._wheel_icon_surfaces = []
        self._clip_btn          = None
        self._clip_watch_proc   = None
        self._clip_monitor      = None
        self._clip_reload_timer = None
        self._clip_query        = ""
        self._clip_selected_id  = None
        self._clip_row_btns     = []
        self._clip_entries      = []
        self._clip_entry_widget = None
        self._clip_list_box     = None
        self._clip_list_scroll  = None
        self._clip_prev_title   = None
        self._clip_prev_meta    = None
        self._clip_prev_body    = None
        self._clip_copy_btn     = None
        self._clip_pin_btn      = None
        self._clip_del_btn      = None
        self._clip_clear_btn    = None
        self._power_actions      = []
        self._power_idx          = 0
        self._power_prev_idx     = 0
        self._power_wheel        = None
        self._power_backdrop     = None
        self._power_return_focus = None
        self._power_tick_id      = 0
        self._power_last_frame_us = 0
        self._power_anim_seq     = 0
        self._power_anim_mode    = "closed"
        self._power_open_t       = 0.0
        self._power_confirm_t    = 0.0
        self._power_confirm_cmd  = None
        self._power_wheel_angle  = -math.pi / 2.0
        self._power_hover_t      = []
        self._power_text_t       = 1.0
        self._power_select_flash = 0.0
        self._app_monitors      = []
        self._reload_timer      = None

        self._setup_layer_shell()
        self._load_css()
        self._build_ui()
        self._apply_background()
        self._apply_side_layout()
        self._add_keyboard()
        self._setup_app_monitors()
        if app.get_application_id() == "dev.mirrormira.hsr-launcher":
            capture_current_clipboard()
            self._start_clipboard_watch()
        self._setup_clipboard_monitor()
        self.connect("map", self._on_map)
        self.connect("close-request", lambda *_: (self._quit(), True)[1])
        GLib.timeout_add_seconds(30, self._refresh_status)

        if hasattr(self, "_entry"):
            self._entry.grab_focus()

    # ── Layer shell ──────────────────────────────────────────────────────

    def _setup_layer_shell(self):
        Gtk4LayerShell.init_for_window(self)
        Gtk4LayerShell.set_namespace(self, "hsr-launcher")
        Gtk4LayerShell.set_layer(self, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_keyboard_mode(self, Gtk4LayerShell.KeyboardMode.EXCLUSIVE)
        Gtk4LayerShell.set_exclusive_zone(self, -1)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.TOP,    True)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.BOTTOM, True)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.LEFT,   True)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.RIGHT,  True)

    def _apply_side_anchors(self):
        if not hasattr(self, "_panel_slot"):
            return
        side = self._cfg.get("launcher", "side", fallback="right")
        self._panel_slot.set_halign(Gtk.Align.START if side == "left" else Gtk.Align.END)

    # ── CSS ──────────────────────────────────────────────────────────────

    def _load_css(self):
        display = self.get_display()

        base = Gtk.CssProvider()
        base.load_from_path(CSS_PATH)
        Gtk.StyleContext.add_provider_for_display(
            display, base, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self._override_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            display, self._override_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )
        self._update_dynamic_css()

    def _get_opacity(self) -> float:
        try:
            val = float(self._cfg.get("launcher", "bg_opacity", fallback="0.85"))
            return max(0.20, min(1.0, val))
        except ValueError:
            return 0.85

    def _get_font_size(self) -> int:
        try:
            val = int(round(float(self._cfg.get("launcher", "font_size", fallback=str(DEFAULT_FONT_SIZE)))))
            return max(8, min(18, val))
        except ValueError:
            return DEFAULT_FONT_SIZE

    _FONT_RULES = [
        (".hsr-os-label",       11),
        (".hsr-username",       18),
        (".hsr-sublabel",       11),
        (".hsr-info-badge",      9),
        (".hsr-uptime-title",   11),
        (".hsr-uptime-value",   12),
        (".hsr-meatball-btn",   12),
        (".hsr-storage-label",  11),
        (".hsr-storage-value",  11),
        (".hsr-search-box entry", 12),
        (".hsr-pinned-kicker",   9),
        (".hsr-pinned-label",   13),
        (".hsr-context-item",   12),
        (".hsr-tile-label",     11),
        (".hsr-settings-label", 11),
        (".hsr-settings-value", 12),
        (".hsr-settings-note",  11),
        (".hsr-settings-toggle", 12),
        (".hsr-settings-btn",   12),
        (".hsr-popup-title",    12),
        (".hsr-popup-close",    14),
        (".hsr-power-title",    14),
        (".hsr-power-sub",      11),
        (".hsr-clip-title",     15),
        (".hsr-clip-preview-title", 15),
        (".hsr-clip-meta-sub",  11),
        (".hsr-clip-search entry", 12),
        (".hsr-clip-row-title", 12),
        (".hsr-clip-row-meta",  10),
        (".hsr-clip-textview",  12),
    ]

    def _update_dynamic_css(self):
        ar, ag, ab = hex_to_rgb(self._accent)
        opacity = self._get_opacity()
        bg_path = self._cfg.get("launcher", "bg_path", fallback="")
        has_bg = bool(bg_path and os.path.isfile(bg_path))

        # With wallpaper: scrim darkens smoothly as brightness decreases (1.00 = full wallpaper)
        # Without wallpaper: uniform solid dark #111111 background
        if has_bg:
            scrim_alpha = max(0.0, min(0.85, (1.0 - opacity) * 0.85))
        else:
            scrim_alpha = max(0.75, opacity)

        scale = self._get_font_size() / DEFAULT_FONT_SIZE
        lines = [
            f"@define-color accent #{int(ar*255):02x}{int(ag*255):02x}{int(ab*255):02x};",
            f"@define-color scrim_bg rgba(13, 12, 10, {scrim_alpha:.2f});",
        ]
        for selector, base_px in self._FONT_RULES:
            px = max(7, round(base_px * scale))
            lines.append(f"{selector} {{ font-size: {px}px; }}")
        badge_px = max(12, round(15 * scale))
        lines.append(f".hsr-info-badge {{ min-width: {badge_px}px; min-height: {badge_px}px; }}")

        css = ("\n".join(lines) + "\n").encode()
        self._override_provider.load_from_data(css)

    # ── Keyboard ─────────────────────────────────────────────────────────

    def _add_keyboard(self):
        ctrl = Gtk.EventControllerKey()
        ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        ctrl.connect("key-pressed", self._on_key)
        self.add_controller(ctrl)

    _ARROW_MAP = {
        Gdk.KEY_Up:       "up",
        Gdk.KEY_KP_Up:    "up",
        Gdk.KEY_Down:     "down",
        Gdk.KEY_KP_Down:  "down",
        Gdk.KEY_Left:     "left",
        Gdk.KEY_KP_Left:  "left",
        Gdk.KEY_Right:    "right",
        Gdk.KEY_KP_Right: "right",
    }

    def _on_key(self, ctrl, keyval, keycode, state):
        if self._power_anim_mode == "confirming":
            return True

        if keyval == Gdk.KEY_Escape:
            if self._is_power_open():
                self._close_power_popup(restore_focus=True)
            elif self._page == "clipboard":
                self._show_page("apps")
            else:
                self._quit()
            return True

        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            if hasattr(self, "set_focus_visible"):
                self.set_focus_visible(True)
            reverse = (
                keyval == Gdk.KEY_ISO_Left_Tab
                or bool(state & Gdk.ModifierType.SHIFT_MASK)
            )
            if self._is_power_open():
                return self._tab_power_popup(reverse)
            return self._tab_sidebar(reverse)

        direction = self._ARROW_MAP.get(keyval)
        if direction is not None:
            if hasattr(self, "set_focus_visible"):
                self.set_focus_visible(True)
            if self._is_power_open():
                return self._navigate_power(direction)
            focus = self.get_focus()
            if focus in self._sidebar_btns:
                return self._navigate_sidebar(direction)
            if self._page == "apps":
                return self._navigate_apps(direction)
            if self._page == "settings":
                return self._navigate_settings(direction)
            if self._page == "clipboard":
                return self._navigate_clipboard(direction)
            return False

        if self._is_power_open():
            if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
                self._activate_power_index(self._power_idx)
                return True
            if Gdk.KEY_1 <= keyval <= Gdk.KEY_9:
                self._set_power_index(keyval - Gdk.KEY_1)
                return True

        if self._page == "clipboard" and not self._is_power_open():
            return self._handle_clipboard_key(keyval, state)

        # When navigating app tiles, Home/End jump to first/last visible tile,
        # Ctrl+P toggles pin, and typing/BackSpace returns to search box.
        if self._page == "apps" and not self._is_power_open():
            focus = self.get_focus()
            if getattr(focus, "_is_tile_btn", False):
                if (state & Gdk.ModifierType.CONTROL_MASK) and keyval in (Gdk.KEY_p, Gdk.KEY_P):
                    app = getattr(focus, "_app", None)
                    if app is not None:
                        self._toggle_pin(app["name"])
                    return True
                all_btns = [c["btn"] for c in self._grid_cells]
                if keyval in (Gdk.KEY_Home, Gdk.KEY_KP_Home) and all_btns:
                    self._focus_tile(all_btns[0], col=0)
                    return True
                if keyval in (Gdk.KEY_End, Gdk.KEY_KP_End) and all_btns:
                    last = self._grid_cells[-1]
                    self._focus_tile(last["btn"], col=last["col"])
                    return True
                mods = state & (
                    Gdk.ModifierType.CONTROL_MASK
                    | Gdk.ModifierType.ALT_MASK
                    | Gdk.ModifierType.SUPER_MASK
                )
                if not mods:
                    if keyval == Gdk.KEY_BackSpace:
                        txt = self._entry.get_text()
                        if txt:
                            self._entry.set_text(txt[:-1])
                        self._focus_search()
                        return True
                    uni = Gdk.keyval_to_unicode(keyval)
                    ch = chr(uni) if uni else ""
                    if ch and ch.isprintable() and ch != " ":
                        self._entry.set_text(self._entry.get_text() + ch)
                        self._focus_search()
                        return True
        return False

    def _visible_pinned_buttons(self) -> list[Gtk.Button]:
        return [c["btn"] for c in self._grid_cells if c["span"] == 2]

    def _visible_tile_buttons(self) -> list[Gtk.Button]:
        return [c["btn"] for c in self._grid_cells if c["span"] == 1]

    def _focus_search(self):
        if hasattr(self, "_entry"):
            self._entry.grab_focus()
            self._entry.set_position(-1)

    def _focus_tile(self, btn: Gtk.Button, col: int | None = None):
        if col is not None:
            self._nav_col = col
        btn.grab_focus()
        if self._grid_scroll is not None and self._app_grid is not None:
            ok, bounds = btn.compute_bounds(self._app_grid)
            if ok:
                top = bounds.get_y()
                bottom = top + bounds.get_height()
                vadj = self._grid_scroll.get_vadjustment()
                val = vadj.get_value()
                page = vadj.get_page_size()
                margin = 8.0
                if top - margin < val:
                    vadj.set_value(max(0.0, top - margin))
                elif bottom + margin > val + page:
                    vadj.set_value(max(0.0, min(vadj.get_upper() - page, bottom + margin - page)))

    def _navigate_apps(self, direction: str) -> bool:
        cells = self._grid_cells
        focus = self.get_focus()
        in_search = hasattr(self, "_entry") and focus is not None and (
            focus is self._entry or focus.is_ancestor(self._entry)
        )

        if in_search:
            if direction == "down":
                if cells:
                    self._focus_tile(cells[0]["btn"], col=cells[0]["col"])
                return True
            if direction == "right" and not self._entry.get_text():
                if cells:
                    self._focus_tile(cells[0]["btn"], col=cells[0]["col"])
                return True
            if direction == "up":
                return True
            return False

        cur_idx = next((i for i, c in enumerate(cells) if c["btn"] is focus), None)
        if cur_idx is not None:
            cur = cells[cur_idx]
            r, c, span = cur["row"], cur["col"], cur["span"]
            if direction == "left":
                nxt = cells[max(0, cur_idx - 1)]
                self._focus_tile(nxt["btn"], col=nxt["col"])
            elif direction == "right":
                nxt = cells[min(len(cells) - 1, cur_idx + 1)]
                self._focus_tile(nxt["btn"], col=nxt["col"])
            elif direction == "up":
                if r == 0:
                    self._focus_search()
                else:
                    pref_col = self._nav_col if (c <= self._nav_col < c + span) else c
                    target = self._cell_at.get((r - 1, pref_col))
                    if target is None:
                        row_cells = [x for x in cells if x["row"] == r - 1]
                        target = row_cells[-1] if row_cells else cells[0]
                    self._focus_tile(target["btn"], col=pref_col)
            elif direction == "down":
                max_row = max(x["row"] for x in cells)
                if r < max_row:
                    pref_col = self._nav_col if (c <= self._nav_col < c + span) else c
                    target = self._cell_at.get((r + 1, pref_col))
                    if target is None:
                        row_cells = [x for x in cells if x["row"] == r + 1]
                        target = row_cells[-1] if row_cells else cells[-1]
                    self._focus_tile(target["btn"], col=pref_col)
            return True

        # Focus was elsewhere (e.g. just opened or on header/sidebar)
        if direction == "down" and cells:
            self._focus_tile(cells[0]["btn"], col=cells[0]["col"])
            return True
        if direction == "up":
            self._focus_search()
            return True
        return False

    def _focus_main_from_sidebar(self):
        if self._page == "apps":
            self._focus_search()
        elif hasattr(self, "_main_box"):
            self._main_box.child_focus(Gtk.DirectionType.DOWN)

    def _tab_sidebar(self, reverse: bool) -> bool:
        btns = self._sidebar_btns
        if not btns:
            return False
        focus = self.get_focus()
        if focus in btns:
            idx = btns.index(focus)
            nxt = idx - 1 if reverse else idx + 1
            if 0 <= nxt < len(btns):
                btns[nxt].grab_focus()
            else:
                self._focus_main_from_sidebar()
            return True
        btns[-1 if reverse else 0].grab_focus()
        return True

    def _navigate_sidebar(self, direction: str) -> bool:
        btns = self._sidebar_btns
        focus = self.get_focus()
        if not btns or focus not in btns:
            return False
        idx = btns.index(focus)
        if direction == "up":
            btns[(idx - 1) % len(btns)].grab_focus()
            return True
        if direction == "down":
            btns[(idx + 1) % len(btns)].grab_focus()
            return True
        side = self._cfg.get("launcher", "side", fallback="right")
        if (side == "right" and direction == "left") or (side == "left" and direction == "right"):
            self._focus_main_from_sidebar()
            return True
        return True

    def _tab_power_popup(self, reverse: bool) -> bool:
        n = len(self._power_actions)
        if not n:
            return True
        self._set_power_index(self._step_enabled(self._power_idx, -1 if reverse else 1))
        return True

    def _navigate_power(self, direction: str) -> bool:
        n = len(self._power_actions)
        if not n:
            return True
        if direction in ("right", "down"):
            self._set_power_index(self._step_enabled(self._power_idx, 1))
        elif direction in ("left", "up"):
            self._set_power_index(self._step_enabled(self._power_idx, -1))
        return True

    def _navigate_settings(self, direction: str) -> bool:
        focus = self.get_focus()
        if isinstance(focus, Gtk.Scale) and direction in ("left", "right"):
            return False
        dir_map = {
            "up": Gtk.DirectionType.UP,
            "down": Gtk.DirectionType.DOWN,
            "left": Gtk.DirectionType.LEFT,
            "right": Gtk.DirectionType.RIGHT,
        }
        return self._main_box.child_focus(dir_map[direction])

    def _on_map(self, *_):
        def start():
            if not self._closing and self.get_visible():
                self._overlay.remove_css_class("anim-hidden-right")
                self._overlay.remove_css_class("anim-hidden-left")
                self._overlay.remove_css_class("anim-closing-right")
                self._overlay.remove_css_class("anim-closing-left")
                self._overlay.add_css_class("anim-open")
                if self._page == "apps" and hasattr(self, "_entry"):
                    self._entry.grab_focus()
            return False
        GLib.timeout_add(16, start)

    def open_animated(self):
        self._closing = False
        self._set_wallpaper_pick_mode(False)
        self._close_power_popup(restore_focus=False)
        self._apply_side_anchors()
        side = self._cfg.get("launcher", "side", fallback="right")
        self._overlay.remove_css_class("anim-open")
        self._overlay.remove_css_class("anim-closing-right")
        self._overlay.remove_css_class("anim-closing-left")
        self._overlay.add_css_class(f"anim-hidden-{side}")

        if self._page != "apps":
            self._show_page("apps")
        elif hasattr(self, "_entry"):
            self._entry.set_text("")
            self._on_search(self._entry)
            self._entry.grab_focus()
        if self._grid_scroll is not None:
            self._grid_scroll.get_vadjustment().set_value(0.0)
        self._refresh_status()
        self.present()
        GLib.idle_add(lambda: (self._restore_toast(), False)[1])

    def _quit(self, *_):
        if self._closing or not self.get_visible():
            return
        if self._tile_popover is not None:
            self._tile_popover.popdown()
        self._close_power_popup(restore_focus=False)
        self._closing = True
        if self._toast is not None:
            self._toast.reset()
        side = self._cfg.get("launcher", "side", fallback="right")
        self._overlay.remove_css_class("anim-open")
        self._overlay.add_css_class(f"anim-closing-{side}")

        def finish():
            if self._closing:
                self.set_visible(False)
                self._closing = False
            return False

        GLib.timeout_add(185, finish)

    def _setup_app_monitors(self):
        dirs = [
            os.path.expanduser("~/.local/share/applications"),
            "/usr/share/applications",
            "/usr/local/share/applications",
        ]
        for d in dirs:
            if not os.path.isdir(d):
                continue
            try:
                mon = Gio.File.new_for_path(d).monitor_directory(
                    Gio.FileMonitorFlags.NONE, None
                )
                mon.connect("changed", self._on_apps_dir_changed)
                self._app_monitors.append(mon)
            except Exception:
                pass

    def _on_apps_dir_changed(self, _monitor, file, _other_file, _event_type):
        name = file.get_basename() if file else ""
        if name and not name.endswith(".desktop"):
            return
        if self._reload_timer is not None:
            GLib.source_remove(self._reload_timer)
        self._reload_timer = GLib.timeout_add(800, self._reload_apps)

    def _reload_apps(self) -> bool:
        self._reload_timer = None
        if self._app_grid is None:
            return False
        self._apps = parse_desktop_files()
        self._tile_btn_cache.clear()
        self._pinned_btn_cache.clear()
        self._layout_app_grid()
        return False

    # ── Root UI (full-panel wallpaper under BOTH main & sidebar) ─────────

    def _build_ui(self):
        side = self._cfg.get("launcher", "side", fallback="right")
        self._overlay = Gtk.Overlay(hexpand=True, vexpand=True)
        self._overlay.add_css_class("hsr-overlay")
        self._overlay.add_css_class(f"anim-hidden-{side}")
        self._overlay.set_overflow(Gtk.Overflow.HIDDEN)
        self._overlay.set_size_request(PANEL_WIDTH, -1)

        # Base child: full-panel wallpaper covering main + sidebar
        self._bg_picture = Gtk.Picture(hexpand=True, vexpand=True)
        self._bg_picture.set_content_fit(Gtk.ContentFit.COVER)
        self._bg_picture.set_can_shrink(True)
        self._overlay.set_child(self._bg_picture)

        # Uniform readability scrim over full wallpaper (no seams anywhere)
        self._scrim_box = Gtk.Box(hexpand=True, vexpand=True)
        self._scrim_box.add_css_class("hsr-scrim")
        self._overlay.add_overlay(self._scrim_box)

        # Foreground UI (main + sidebar)
        self._root_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            hexpand=True,
            vexpand=True,
        )
        self._root_box.add_css_class("hsr-root")

        self._main_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            hexpand=True,
            vexpand=True,
        )
        self._sidebar_box = self._build_sidebar()

        self._root_box.append(self._main_box)
        self._root_box.append(self._sidebar_box)
        self._overlay.add_overlay(self._root_box)

        self._toast = HSRToast()
        self._overlay.add_overlay(self._toast)

        self._power_backdrop = self._build_power_popup()
        self._overlay.add_overlay(self._power_backdrop)

        self._stage = Gtk.Overlay(hexpand=True, vexpand=True)
        self._stage.add_css_class("hsr-stage")
        self._stage.set_overflow(Gtk.Overflow.HIDDEN)

        self._outside_box = Gtk.Box(hexpand=True, vexpand=True)
        self._outside_box.set_can_focus(False)
        self._outside_box.set_focusable(False)
        outside_click = Gtk.GestureClick()
        outside_click.set_button(0)
        outside_click.connect("pressed", self._on_outside_pressed)
        self._outside_box.add_controller(outside_click)
        self._stage.set_child(self._outside_box)

        self._panel_layout = _FixedWidthLayout(PANEL_WIDTH)
        self._panel_slot = Gtk.Box(
            valign=Gtk.Align.FILL,
            hexpand=False,
            vexpand=True,
        )
        self._panel_slot.set_layout_manager(self._panel_layout)
        self._panel_slot.append(self._overlay)
        self._apply_side_anchors()
        self._stage.add_overlay(self._panel_slot)

        self.set_child(self._stage)
        self._populate_apps_page()

    def _on_outside_pressed(self, _gesture, _n_press, _x, _y):
        if self._closing or not self.get_visible() or self._picking_bg:
            return
        if self._tile_popover is not None and self._tile_popover.get_visible():
            self._tile_popover.popdown()
            return
        self._quit()

    @staticmethod
    def _load_texture(path: str) -> Gdk.Texture | None:
        try:
            return Gdk.Texture.new_from_filename(path)
        except Exception:
            try:
                # Fallback via PIL -> PNG bytes for any exotic image format
                import io
                im = Image.open(path).convert("RGBA")
                buf = io.BytesIO()
                im.save(buf, format="PNG")
                return Gdk.Texture.new_from_bytes(GLib.Bytes.new(buf.getvalue()))
            except Exception:
                return None

    def _apply_background(self):
        bg_path = self._cfg.get("launcher", "bg_path", fallback="")
        tex = self._load_texture(bg_path) if (bg_path and os.path.isfile(bg_path)) else None
        if tex is not None:
            self._bg_picture.set_paintable(tex)
            self._bg_picture.set_visible(True)
        else:
            self._bg_picture.set_paintable(None)
            self._bg_picture.set_visible(False)

        self._update_dynamic_css()

    def _apply_side_layout(self):
        side = self._cfg.get("launcher", "side", fallback="right")
        self._root_box.remove_css_class("side-left")
        self._root_box.remove_css_class("side-right")
        self._root_box.add_css_class(f"side-{side}")

        if self._root_box.get_first_child() is not None:
            self._root_box.remove(self._main_box)
            self._root_box.remove(self._sidebar_box)

        if side == "left":
            self._root_box.append(self._sidebar_box)
            self._root_box.append(self._main_box)
        else:
            self._root_box.append(self._main_box)
            self._root_box.append(self._sidebar_box)

    # ── Page switching ───────────────────────────────────────────────────

    def _clear_main(self):
        while child := self._main_box.get_first_child():
            self._main_box.remove(child)

    def _start_clipboard_watch(self):
        if not shutil.which("wl-paste"):
            return
        self._stop_clipboard_watch()
        try:
            self._clip_watch_proc = subprocess.Popen(
                [
                    "wl-paste", "--watch",
                    sys.executable, os.path.abspath(__file__), "--clip-hook",
                ],
                env=clean_child_env(),
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            self._clip_watch_proc = None

    def _stop_clipboard_watch(self):
        proc = self._clip_watch_proc
        self._clip_watch_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _setup_clipboard_monitor(self):
        os.makedirs(CLIP_DATA_DIR, exist_ok=True)
        try:
            mon = Gio.File.new_for_path(CLIP_DATA_DIR).monitor_directory(
                Gio.FileMonitorFlags.NONE, None
            )
            mon.connect("changed", self._on_clipboard_dir_changed)
            self._clip_monitor = mon
        except Exception:
            pass

    def _on_clipboard_dir_changed(self, _monitor, file, _other_file, _event_type):
        name = file.get_basename() if file else ""
        if name and name != "index.json":
            return
        if self._clip_reload_timer is not None:
            GLib.source_remove(self._clip_reload_timer)
        self._clip_reload_timer = GLib.timeout_add(120, self._on_clipboard_file_updated)

    def _on_clipboard_file_updated(self) -> bool:
        self._clip_reload_timer = None
        if self._page == "clipboard":
            self._refresh_clipboard_view()
        return False

    def _set_panel_width(self, width: int):
        if hasattr(self, "_panel_layout"):
            self._panel_layout.set_width(width)
        if hasattr(self, "_overlay"):
            self._overlay.set_size_request(width, -1)

    def _populate_apps_page(self):
        self._clear_main()
        self._set_panel_width(PANEL_WIDTH)
        self._main_box.append(self._build_header(back=False))
        self._main_box.append(self._build_storage_bar())
        self._main_box.append(self._build_search())
        self._main_box.append(self._build_app_grid())
        self._gear_btn.remove_css_class("active")
        if self._clip_btn is not None:
            self._clip_btn.remove_css_class("active")

    def _populate_settings_page(self):
        self._clear_main()
        self._set_panel_width(PANEL_WIDTH)
        self._main_box.append(self._build_header(back=True))
        self._main_box.append(self._build_settings_panel())
        self._gear_btn.add_css_class("active")
        if self._clip_btn is not None:
            self._clip_btn.remove_css_class("active")

    def _populate_clipboard_page(self):
        self._clear_main()
        self._set_panel_width(CLIPBOARD_WIDTH)
        capture_current_clipboard()
        self._main_box.append(self._build_clipboard_panel())
        self._gear_btn.remove_css_class("active")
        if self._clip_btn is not None:
            self._clip_btn.add_css_class("active")

    def _show_page(self, page: str):
        self._close_power_popup(restore_focus=False)
        self._page = page
        if page == "settings":
            self._populate_settings_page()
        elif page == "clipboard":
            self._populate_clipboard_page()
            if self._clip_entry_widget is not None:
                self._clip_entry_widget.grab_focus()
        else:
            self._populate_apps_page()
            if hasattr(self, "_entry"):
                self._entry.grab_focus()

    # ── Remote PC (radial wheel actions run the backend command) ─────────

    def _toast_visible_ok(self) -> bool:
        return self.get_visible() and not self._closing

    def _position_toast(self):
        """Keep the card inside the main area, clear of the sidebar."""
        side = self._cfg.get("launcher", "side", fallback="right")
        sidebar_w = max(58, self._sidebar_box.measure(Gtk.Orientation.HORIZONTAL, -1)[1])
        gap = 14
        self._toast.set_margin_start(sidebar_w + gap if side == "left" else gap)
        self._toast.set_margin_end(gap if side == "left" else sidebar_w + gap)
        self._toast.set_margin_bottom(18)

    def _show_toast(self, title: str, text: str, kind: str = "info",
                    timeout: float | None = None):
        """Show a status card inside the panel. If the panel is closed, a finished result
        is kept and shown the next time the launcher opens."""
        if self._toast is None:
            return
        if not self._toast_visible_ok():
            self._toast_pending = None if kind == "working" else (title, text, kind, timeout)
            return
        self._toast_pending = None
        self._position_toast()
        self._toast.show(title, text, kind, timeout)

    def _restore_toast(self):
        """On open: show a still-running command, or a result that finished while closed."""
        if self._toast is None:
            return
        if self._pc_busy and self._pc_working:
            self._position_toast()
            self._toast.show(*self._pc_working, "working")
        elif self._toast_pending is not None:
            title, text, kind, timeout = self._toast_pending
            self._toast_pending = None
            self._position_toast()
            self._toast.show(title, text, kind, timeout)

    def _pc_toast(self, action: str | None, text: str, kind: str):
        title = "Remote PC" + (f" / {PC_LABELS[action]}" if action in PC_LABELS else "")
        if kind == "working":
            self._pc_working = (title, text)
        self._show_toast(title, text, kind)

    def _pc_set_online(self, online: bool | None):
        if online != self._pc_online:
            self._pc_online = online
            if (self._wheel_kind == "pc" and self._power_actions
                    and not self._wheel_sector_enabled(self._power_idx)):
                self._set_power_index(self._step_enabled(self._power_idx, -1))
            if self._power_wheel is not None:
                self._power_wheel.queue_draw()

    def _pc_probe(self):
        """Direct TCP check of the PC (no Telegram message): drives the medallion colour."""
        host = self._cfg.get("pc", "host", fallback="").strip()
        if not host:
            self._pc_set_online(None)
            return
        try:
            port = int(self._cfg.get("pc", "port", fallback="445"))
        except ValueError:
            self._pc_set_online(None)
            return
        if self._pc_probing:
            return
        self._pc_probing = True
        client = Gio.SocketClient.new()
        client.set_timeout(2)

        def done(source, result):
            self._pc_probing = False
            try:
                conn = source.connect_to_host_finish(result)
            except GLib.Error:
                self._pc_set_online(False)
                return
            try:
                conn.close(None)
            except GLib.Error:
                pass
            self._pc_set_online(True)

        client.connect_to_host_async(f"{host}:{port}", port, None, done)

    def _pc_probe_tick(self) -> bool:
        if self._wheel_kind != "pc" or self._power_anim_mode not in ("opening", "open"):
            self._pc_probe_timer = 0
            return False
        self._pc_probe()
        return True

    def _pc_start_probing(self):
        self._pc_probe()
        if not self._pc_probe_timer:
            self._pc_probe_timer = GLib.timeout_add_seconds(PC_PROBE_INTERVAL_S, self._pc_probe_tick)

    def _pc_disarm(self):
        if self._pc_arm_timer:
            GLib.source_remove(self._pc_arm_timer)
            self._pc_arm_timer = 0
        if self._pc_shutdown_armed:
            self._pc_shutdown_armed = False
            if self._power_wheel is not None:
                self._power_wheel.queue_draw()

    def _pc_arm_shutdown(self):
        """First pick of Shut Down only arms it; picking it again within 5 s runs it."""
        self._pc_shutdown_armed = True

        def expire() -> bool:
            self._pc_arm_timer = 0
            self._pc_disarm()
            return False

        self._pc_arm_timer = GLib.timeout_add_seconds(5, expire)
        if self._power_wheel is not None:
            self._power_wheel.queue_draw()

    def _pc_run(self, action: str):
        backend = resolve_pc_backend(self._cfg)
        if backend is None:
            self._pc_toast(None, PC_SETUP_HINT_SHORT, "error")
            return
        if self._pc_busy:
            self._pc_toast(None, "Another PC command is still running.", "info")
            return
        title, extra = PC_ACTIONS[action]
        try:
            launcher = Gio.SubprocessLauncher.new(
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE
            )
            launcher.set_environ([f"{k}={v}" for k, v in clean_child_env().items()])
            proc = launcher.spawnv(backend + extra)
        except GLib.Error as e:
            self._pc_toast(action, f"Could not start the backend: {e.message}", "error")
            return

        self._pc_busy = True
        self._pc_toast(action, title, "working")

        limit = {"wakewait": 200, "shutdown": 190, "reboot": 400}.get(action, 45)

        def on_timeout() -> bool:
            self._pc_timeout_id = 0
            proc.force_exit()
            return False

        self._pc_timeout_id = GLib.timeout_add_seconds(limit, on_timeout)
        proc.communicate_utf8_async(None, None, self._on_pc_done, action)

    def _on_pc_done(self, proc, result, action: str):
        if self._pc_timeout_id:
            GLib.source_remove(self._pc_timeout_id)
            self._pc_timeout_id = 0
        try:
            _ok, out, _err = proc.communicate_utf8_finish(result)
        except GLib.Error as e:
            out = e.message
        code = proc.get_exit_status() if proc.get_if_exited() else -1

        def clean(line: str) -> str:
            return re.sub(r"^[^\w]+", "", line.strip())   # drop the bot's leading emoji

        lines = [clean(ln) for ln in (out or "").splitlines() if clean(ln)]
        last = lines[-1] if lines else ""

        if code == -1:
            kind, text = "error", "Stopped: the backend took too long."
        elif code == 0:
            kind = "offline" if action == "shutdown" else "success"
            text = last or PC_OK_TEXT.get(action, "Done.")
        elif code == 1 and action == "status":
            kind, text = "offline", last or "PC is OFFLINE."
        else:
            kind = "error"
            text = "\n".join(lines[-3:]) or f"Failed (exit code {code})."

        if self._cfg.get("pc", "host", fallback="").strip():
            if action == "status" and code in (0, 1):
                self._pc_set_online(code == 0)
            elif code == 0 and action in ("wakewait", "reboot"):
                self._pc_set_online(True)
            elif code == 0 and action == "shutdown":
                self._pc_set_online(False)
        self._pc_busy = False
        self._pc_working = None
        self._pc_toast(action, text, kind)

    # ── Header (HSR status bar + profile + uptime box) ───────────────────

    def _build_header(self, back: bool = False) -> Gtk.Widget:
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        header.add_css_class("hsr-header")

        # ── Top status row: OS info (left) + battery icon (right) ──
        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        status_row.add_css_class("hsr-status-row")

        os_lbl = Gtk.Label(label=self._os_info, xalign=0, hexpand=True)
        os_lbl.add_css_class("hsr-os-label")
        os_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        status_row.append(os_lbl)

        bat = get_battery_info()
        if bat is not None:
            pct, charging = bat
            self._bat_area = self._make_battery_icon()
            self._bat_area.set_tooltip_text(
                f"Battery: {pct}%{' (Charging)' if charging else ''}"
            )
            status_row.append(self._bat_area)

        header.append(status_row)

        # ── Profile row: avatar + name/level + meatball pill ──
        prof_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        prof_row.append(self._make_avatar_circle(60))

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                       spacing=2, valign=Gtk.Align.CENTER, hexpand=True)
        name_lbl = Gtk.Label(label=self._name, xalign=0)
        name_lbl.add_css_class("hsr-username")

        lvl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sub_lbl = Gtk.Label(label="Equilibrium Level 2", xalign=0)
        sub_lbl.add_css_class("hsr-sublabel")
        info_badge = Gtk.Label(label="i", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        info_badge.add_css_class("hsr-info-badge")
        info_badge.set_tooltip_text(
            f"{self._os_info} · {os.environ.get('XDG_CURRENT_DESKTOP', 'Wayland')}"
        )
        lvl_row.append(sub_lbl)
        lvl_row.append(info_badge)

        info.append(name_lbl)
        info.append(lvl_row)
        prof_row.append(info)

        # White pill meatball button (HSR speech-pill style)
        meatball = Gtk.Button(
            label="←" if back else "•••",
            valign=Gtk.Align.CENTER,
        )
        meatball.add_css_class("hsr-meatball-btn")
        meatball.set_tooltip_text("Back to Apps" if back else "Settings")
        meatball.connect(
            "clicked",
            lambda _: self._show_page("apps" if back else "settings"),
        )
        prof_row.append(meatball)
        header.append(prof_row)

        # ── Translucent status box below profile row (uptime + date/time) ──
        uptime_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        uptime_box.add_css_class("hsr-uptime-box")

        ut_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ut_title = Gtk.Label(label="System Uptime", xalign=0, hexpand=True)
        ut_title.add_css_class("hsr-uptime-title")
        self._uptime_lbl = Gtk.Label(label=get_uptime_str(), xalign=1)
        self._uptime_lbl.add_css_class("hsr-uptime-value")
        ut_row.append(ut_title)
        ut_row.append(self._uptime_lbl)

        dt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        dt_title = Gtk.Label(label="Date & Time", xalign=0, hexpand=True)
        dt_title.add_css_class("hsr-uptime-title")
        self._datetime_lbl = Gtk.Label(label=get_datetime_str(), xalign=1)
        self._datetime_lbl.add_css_class("hsr-uptime-value")
        dt_row.append(dt_title)
        dt_row.append(self._datetime_lbl)

        uptime_box.append(ut_row)
        uptime_box.append(dt_row)
        header.append(uptime_box)

        return header

    def _make_battery_icon(self) -> Gtk.DrawingArea:
        area = Gtk.DrawingArea(valign=Gtk.Align.CENTER)
        area.set_size_request(24, 12)
        area.set_content_width(24)
        area.set_content_height(12)

        def draw(da, cr, w, h):
            bat = get_battery_info()
            pct, charging = bat if bat is not None else (100, False)
            # Outer battery body
            bw, bh = w - 4, h - 2
            cr.set_line_width(1.3)
            cr.set_source_rgba(0.95, 0.94, 0.92, 0.92)
            cr.rectangle(1, 1, bw, bh)
            cr.stroke()
            # Positive terminal nub
            cr.rectangle(bw + 1.5, (h - 4) / 2, 2, 4)
            cr.fill()
            # Fill bar: white normally, red only when very low (<= 15%)
            fill_w = max(0.0, (bw - 3) * (pct / 100.0))
            if pct <= 15:
                cr.set_source_rgba(0.90, 0.28, 0.25, 0.96)
            else:
                cr.set_source_rgba(0.95, 0.94, 0.92, 0.95)
            if fill_w > 0:
                cr.rectangle(2.5, 2.5, fill_w, bh - 3)
                cr.fill()

        area.set_draw_func(draw)
        return area

    def _refresh_status(self) -> bool:
        if self._uptime_lbl is not None:
            self._uptime_lbl.set_label(get_uptime_str())
        if self._datetime_lbl is not None:
            self._datetime_lbl.set_label(get_datetime_str())
        if self._storage_val_lbl is not None and self._storage_bar is not None:
            used, total = get_disk_usage()
            self._storage_val_lbl.set_label(f"{fmt_bytes(used)} / {fmt_bytes(total)}")
            self._storage_bar.set_fraction(used / total if total else 0)
        bat = get_battery_info()
        if bat is not None and self._bat_area is not None:
            pct, charging = bat
            self._bat_area.set_tooltip_text(
                f"Battery: {pct}%{' (Charging)' if charging else ''}"
            )
            self._bat_area.queue_draw()
        return True

    # ── Avatar — Cairo circle clip ───────────────────────────────────────

    def _make_avatar_circle(self, size: int) -> Gtk.Widget:
        """Draw avatar clipped to a perfect circle using Cairo + PIL."""
        img_surface = None
        if self._avatar:
            try:
                im = Image.open(self._avatar).convert("RGBA").resize(
                    (size, size), Image.Resampling.LANCZOS
                )
                r, g, b, a = im.split()
                bgra = Image.merge("RGBA", (b, g, r, a)).tobytes()
                raw = bytearray(bgra)
                for idx in range(0, len(raw), 4):
                    alpha = raw[idx + 3]
                    if alpha < 255:
                        raw[idx]     = (raw[idx]     * alpha) // 255
                        raw[idx + 1] = (raw[idx + 1] * alpha) // 255
                        raw[idx + 2] = (raw[idx + 2] * alpha) // 255
                img_surface = cairo.ImageSurface.create_for_data(
                    raw, cairo.FORMAT_ARGB32, size, size, size * 4
                )
            except Exception:
                img_surface = None

        accent_rgb = hex_to_rgb(self._accent)
        initials   = "".join(w[0].upper() for w in self._name.split()[:2])

        area = Gtk.DrawingArea(
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
        )
        area.set_size_request(size, size)
        area.set_content_width(size)
        area.set_content_height(size)

        def draw(da, cr, w, h):
            cx, cy, rad = w / 2, h / 2, min(w, h) / 2

            cr.arc(cx, cy, rad - 2, 0, 2 * math.pi)
            cr.clip()

            if img_surface is not None:
                cr.set_source_surface(img_surface, 0, 0)
                cr.paint()
            else:
                cr.set_source_rgb(0.10, 0.09, 0.07)
                cr.paint()
                cr.set_source_rgb(*accent_rgb)
                cr.select_font_face("D-DIN", 0, 1)
                cr.set_font_size(rad * 0.6)
                ext = cr.text_extents(initials)
                cr.move_to(cx - ext.width / 2, cy + ext.height / 2)
                cr.show_text(initials)

            cr.reset_clip()
            cr.arc(cx, cy, rad - 1.5, 0, 2 * math.pi)
            cr.set_source_rgb(*accent_rgb)
            cr.set_line_width(2.5)
            cr.stroke()

        area.set_draw_func(draw)
        return area

    # ── Storage bar ──────────────────────────────────────────────────────

    def _build_storage_bar(self) -> Gtk.Widget:
        used, total = get_disk_usage()
        fraction = used / total if total else 0

        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        row.add_css_class("hsr-storage-row")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        lbl = Gtk.Label(label="Storage Space", xalign=0, hexpand=True)
        lbl.add_css_class("hsr-storage-label")
        val = Gtk.Label(label=f"{fmt_bytes(used)} / {fmt_bytes(total)}", xalign=1)
        val.add_css_class("hsr-storage-value")
        self._storage_val_lbl = val
        top.append(lbl)
        top.append(val)

        bar = Gtk.ProgressBar(fraction=fraction)
        bar.add_css_class("hsr-storage-bar")
        self._storage_bar = bar

        row.append(top)
        row.append(bar)
        return row

    # ── Search ───────────────────────────────────────────────────────────

    def _build_search(self) -> Gtk.Widget:
        box = Gtk.Box()
        box.add_css_class("hsr-search-box")
        self._entry = Gtk.SearchEntry()
        self._entry.set_placeholder_text("Search…")
        self._entry.set_hexpand(True)
        self._entry.connect("search-changed", self._on_search)
        self._entry.connect("activate", self._on_search_activate)
        self._entry.connect("stop-search", self._quit)
        box.append(self._entry)
        return box

    # ── Pinned & App grid ────────────────────────────────────────────────

    def _get_pinned_names(self) -> list[str]:
        raw = self._cfg.get("launcher", "pinned", fallback="[]")
        try:
            items = json.loads(raw)
        except Exception:
            items = []
        if not isinstance(items, list):
            return []
        valid = {a["name"] for a in self._apps}
        seen = []
        for name in items:
            if isinstance(name, str) and name in valid and name not in seen:
                seen.append(name)
            if len(seen) >= MAX_PINNED:
                break
        return seen

    def _save_pinned_names(self, names: list[str]):
        self._cfg["launcher"]["pinned"] = json.dumps(names[:MAX_PINNED])
        save_settings(self._cfg)

    def _toggle_pin(self, name: str):
        names = self._get_pinned_names()
        if name in names:
            names.remove(name)
        elif len(names) < MAX_PINNED:
            names.append(name)
        else:
            return
        self._save_pinned_names(names)
        self._layout_app_grid()

    def _show_tile_menu(self, btn: Gtk.Button, app: dict):
        if self._tile_popover is not None:
            self._tile_popover.popdown()
            self._tile_popover.unparent()
            self._tile_popover = None

        pop = Gtk.Popover()
        pop.set_parent(btn)
        pop.set_has_arrow(False)
        pop.set_autohide(True)
        pop.add_css_class("hsr-context-popover")

        menu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)

        launch_item = Gtk.Button(label=f"Launch {app['name']}")
        launch_item.add_css_class("hsr-context-item")
        launch_item.connect("clicked", lambda *_: (pop.popdown(), self._launch(None, app)))
        menu_box.append(launch_item)

        pinned = self._get_pinned_names()
        is_pinned = app["name"] in pinned
        if is_pinned:
            pin_item = Gtk.Button(label="Unpin from Top")
            pin_item.add_css_class("hsr-context-item")
            pin_item.connect("clicked", lambda *_: (pop.popdown(), self._toggle_pin(app["name"])))
        elif len(pinned) < MAX_PINNED:
            pin_item = Gtk.Button(label=f"Pin to Top ({len(pinned)}/{MAX_PINNED})")
            pin_item.add_css_class("hsr-context-item")
            pin_item.connect("clicked", lambda *_: (pop.popdown(), self._toggle_pin(app["name"])))
        else:
            pin_item = Gtk.Button(label=f"Pin Limit Reached ({MAX_PINNED}/{MAX_PINNED})")
            pin_item.add_css_class("hsr-context-item")
            pin_item.set_sensitive(False)
        menu_box.append(pin_item)

        def on_closed(_p):
            pop.unparent()
            if self._tile_popover is pop:
                self._tile_popover = None

        pop.connect("closed", on_closed)
        pop.set_child(menu_box)
        self._tile_popover = pop
        pop.popup()

    def _attach_tile_context(self, btn: Gtk.Button, app: dict):
        sec = Gtk.GestureClick()
        sec.set_button(3)
        sec.connect("pressed", lambda _g, _n, _x, _y: self._show_tile_menu(btn, app))
        btn.add_controller(sec)

    def _make_pinned_tile(self, app: dict, theme: Gtk.IconTheme) -> Gtk.Button:
        name = app["name"]
        cached = self._pinned_btn_cache.get(name)
        if cached is not None:
            return cached

        btn = Gtk.Button(hexpand=True)
        btn._is_tile_btn = True
        btn._app = app
        btn.add_css_class("hsr-pinned-tile")
        btn.set_tooltip_text(f"{name} · Right-click or Ctrl+P to unpin")
        btn.connect("clicked", self._launch, app)
        self._attach_tile_context(btn, app)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8,
                      hexpand=True, vexpand=True)

        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1,
                           valign=Gtk.Align.END, halign=Gtk.Align.START, hexpand=True)
        kicker = Gtk.Label(label="PINNED", xalign=0)
        kicker.add_css_class("hsr-pinned-kicker")
        lbl = Gtk.Label(label=name, xalign=0)
        lbl.add_css_class("hsr-pinned-label")
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_max_width_chars(14)
        text_col.append(kicker)
        text_col.append(lbl)

        icon = self._resolve_icon(app["icon"], theme, 46)
        icon.set_valign(Gtk.Align.CENTER)
        icon.set_halign(Gtk.Align.END)

        row.append(text_col)
        row.append(icon)
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        wrap.append(row)
        btn.set_child(wrap)
        self._pinned_btn_cache[name] = btn
        return btn

    def _layout_app_grid(self):
        if self._app_grid is None:
            return
        while child := self._app_grid.get_first_child():
            self._app_grid.remove(child)

        theme = Gtk.IconTheme.get_for_display(self.get_display())
        q = getattr(self, "_query", "").strip().lower()
        cells = []
        cell_at = {}

        def place(btn: Gtk.Button, app: dict, r: int, c: int, span: int):
            self._app_grid.attach(btn, c, r, span, 1)
            entry = {"btn": btn, "app": app, "row": r, "col": c, "span": span}
            cells.append(entry)
            for dc in range(span):
                cell_at[(r, c + dc)] = entry

        if q:
            matching = [a for a in self._apps if q in a["name"].lower()]
            for i, app in enumerate(matching):
                btn = self._make_tile(app, theme)
                place(btn, app, i // GRID_COLS, i % GRID_COLS, 1)
        else:
            pinned_names = self._get_pinned_names()
            pinned_set = set(pinned_names)
            by_name = {a["name"]: a for a in self._apps}
            pinned_apps = [by_name[n] for n in pinned_names if n in by_name]
            unpinned_apps = [a for a in self._apps if a["name"] not in pinned_set]

            # Consume left column stack (row 0 col 0, row 1 col 0) before filling right side
            pin_slots = [(0, 0), (1, 0), (0, 2), (1, 2)]
            for app, (pr, pc) in zip(pinned_apps, pin_slots):
                btn = self._make_pinned_tile(app, theme)
                place(btn, app, pr, pc, 2)

            r, c = 0, 0
            for app in unpinned_apps:
                while (r, c) in cell_at:
                    c += 1
                    if c >= GRID_COLS:
                        c = 0
                        r += 1
                btn = self._make_tile(app, theme)
                place(btn, app, r, c, 1)
                c += 1
                if c >= GRID_COLS:
                    c = 0
                    r += 1

        cells.sort(key=lambda e: (e["row"], e["col"]))
        self._grid_cells = cells
        self._cell_at = cell_at

    def _build_app_grid(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            vexpand=True,
        )
        scroll.add_css_class("hsr-grid-scroll")
        self._grid_scroll = scroll

        self._tile_btn_cache.clear()
        self._pinned_btn_cache.clear()
        self._app_grid = Gtk.Grid(
            column_spacing=8,
            row_spacing=8,
            column_homogeneous=True,
            row_homogeneous=True,
            valign=Gtk.Align.START,
        )
        self._app_grid.add_css_class("hsr-unified-grid")
        self._layout_app_grid()

        scroll.set_child(self._app_grid)
        return scroll

    def _make_tile(self, app: dict, theme: Gtk.IconTheme) -> Gtk.Button:
        name = app["name"]
        cached = self._tile_btn_cache.get(name)
        if cached is not None:
            return cached

        btn = Gtk.Button(hexpand=True)
        btn._is_tile_btn = True
        btn._app = app
        btn.add_css_class("hsr-tile")
        btn.set_tooltip_text(f"{name} · Right-click or Ctrl+P to pin")
        btn.connect("clicked", self._launch, app)
        self._attach_tile_context(btn, app)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        spacing=0, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        inner.append(self._resolve_icon(app["icon"], theme, 42))

        lbl = Gtk.Label(label=name)
        lbl.add_css_class("hsr-tile-label")
        lbl.set_wrap(True)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_lines(2)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_max_width_chars(11)
        lbl.set_justify(Gtk.Justification.CENTER)
        inner.append(lbl)

        btn.set_child(inner)
        self._tile_btn_cache[name] = btn
        return btn

    @staticmethod
    def _stylize_icon_cached(src_path: str, work_size: int = 96) -> str | None:
        """Convert an app icon to HSR line-art silver-white with subtle downward fade to black."""
        try:
            mtime = int(os.path.getmtime(src_path))
        except OSError:
            return None

        key = hashlib.sha1(f"{ICON_ALGO_VER}:{src_path}:{mtime}".encode()).hexdigest()[:20]
        os.makedirs(ICON_CACHE_DIR, exist_ok=True)
        out_path = os.path.join(ICON_CACHE_DIR, f"{key}.png")
        if os.path.isfile(out_path):
            return out_path

        try:
            if src_path.lower().endswith(".svg"):
                tmp_path = out_path + ".tmp.png"
                subprocess.run(
                    ["rsvg-convert", "-w", str(work_size), "-h", str(work_size), src_path, "-o", tmp_path],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                im = Image.open(tmp_path).convert("RGBA")
                os.remove(tmp_path)
            else:
                im = Image.open(src_path).convert("RGBA").resize(
                    (work_size, work_size), Image.Resampling.LANCZOS
                )
        except Exception:
            return None

        W, H = im.size
        px = list(im.get_flattened_data())
        opaque_idx = [i for i, (_, _, _, a) in enumerate(px) if a > 40]
        if not opaque_idx:
            im.save(out_path)
            return out_path

        coverage = len(opaque_idx) / (W * H)
        xs = [i % W for i in opaque_idx]
        ys = [i // W for i in opaque_idx]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        bw, bh = max(1, max_x - min_x + 1), max(1, max_y - min_y + 1)
        fill_ratio = len(opaque_idx) / (bw * bh)

        def color_dist(c1, c2):
            return math.sqrt((c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2 + (c1[2] - c2[2]) ** 2)

        # Strip solid container backgrounds (squircles/cards/circles)
        is_solid_container = False
        bg_rgb = (0, 0, 0)
        if coverage > 0.62 and fill_ratio > 0.78:
            ring_rgbs = []
            m1_x, m2_x = int(bw * 0.06), int(bw * 0.18)
            m1_y, m2_y = int(bh * 0.06), int(bh * 0.18)
            for i in opaque_idx:
                x, y = i % W, i // W
                dx = min(x - min_x, max_x - x)
                dy = min(y - min_y, max_y - y)
                if (m1_x <= dx <= m2_x) or (m1_y <= dy <= m2_y):
                    ring_rgbs.append(px[i][:3])
            if ring_rgbs:
                rs = sorted(c[0] for c in ring_rgbs)
                gs = sorted(c[1] for c in ring_rgbs)
                bs = sorted(c[2] for c in ring_rgbs)
                mid = len(ring_rgbs) // 2
                bg_rgb = (rs[mid], gs[mid], bs[mid])
                close = sum(1 for c in ring_rgbs if color_dist(c, bg_rgb) < 42)
                if close / len(ring_rgbs) > 0.55:
                    is_solid_container = True

        fg_alpha = [0] * (W * H)
        if is_solid_container:
            dists = [color_dist(px[i][:3], bg_rgb) for i in opaque_idx]
            max_d = max(60.0, max(dists) if dists else 60.0)
            for i in opaque_idx:
                d = color_dist(px[i][:3], bg_rgb)
                if d >= 24:
                    t = min(1.0, (d - 24) / max(30.0, max_d * 0.45))
                    fg_alpha[i] = int(px[i][3] * min(1.0, t * 1.5))
        else:
            for i in opaque_idx:
                fg_alpha[i] = px[i][3]

        # Measure thickness: if thick/solid interior, carve clean negative-space cutouts along internal seams
        mask_im = Image.new("L", (W, H))
        mask_im.putdata(fg_alpha)
        eroded = mask_im.filter(ImageFilter.MinFilter(7))
        fg_active = [i for i, a in enumerate(fg_alpha) if a > 80]
        er_px = list(eroded.get_flattened_data())
        er_count = sum(1 for a in er_px if a > 80)
        is_thick = (er_count / max(1, len(fg_active))) >= 0.34

        cutout = [0] * (W * H)
        if is_thick:
            rgb_data = [(px[i][0], px[i][1], px[i][2]) for i in range(W * H)]
            raw_edges = [0.0] * (W * H)
            for y in range(2, H - 2):
                for x in range(2, W - 2):
                    idx = y * W + x
                    if er_px[idx] <= 80:
                        continue
                    r0, g0, b0 = rgb_data[idx]
                    md = 0.0
                    for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                        nidx = ny * W + nx
                        if fg_alpha[nidx] <= 40:
                            continue
                        rn, gn, bn = rgb_data[nidx]
                        d = math.sqrt((r0 - rn) ** 2 + (g0 - gn) ** 2 + (b0 - bn) ** 2)
                        if d > md:
                            md = d
                    raw_edges[idx] = md
            edge_im = Image.new("L", (W, H))
            edge_im.putdata([min(255, int(v * 2.4)) for v in raw_edges])
            epx = list(edge_im.filter(ImageFilter.MaxFilter(3)).get_flattened_data())

            lums = [0.299 * px[i][0] + 0.587 * px[i][1] + 0.114 * px[i][2] for i in fg_active]
            l_min, l_max = (min(lums), max(lums)) if lums else (0, 255)
            l_span = l_max - l_min
            for i in fg_active:
                c_edge = 0 if epx[i] < 65 else min(255, int((epx[i] - 65) * 1.6))
                c_dark = 0
                if er_px[i] > 120 and l_span > 90:
                    lum = 0.299 * px[i][0] + 0.587 * px[i][1] + 0.114 * px[i][2]
                    rel_l = (lum - l_min) / l_span
                    if rel_l < 0.18:
                        c_dark = int(255 * (1.0 - rel_l / 0.18))
                cutout[i] = max(c_edge, c_dark)

        fg_ys = [i // W for i, a in enumerate(fg_alpha) if a > 20]
        fg_min_y = min(fg_ys) if fg_ys else min_y
        fg_max_y = max(fg_ys) if fg_ys else max_y
        fg_span_y = max(1, fg_max_y - fg_min_y)

        out = []
        for i in range(W * H):
            fa = fg_alpha[i]
            if fa <= 10:
                out.append((0, 0, 0, 0))
                continue
            y = i // W
            rel_y = (y - fg_min_y) / fg_span_y
            if rel_y <= 0.40:
                grad = 1.0
            else:
                grad = 1.0 - 0.40 * ((rel_y - 0.40) / 0.60)

            final_a = max(0, int(fa * (1.0 - cutout[i] / 255.0)))
            c = int(255 * grad)
            out.append((c, c, c, final_a))

        res = Image.new("RGBA", (W, H))
        res.putdata(out)
        res.save(out_path)
        return out_path

    @classmethod
    def _resolve_icon(cls, name: str, theme: Gtk.IconTheme, size: int) -> Gtk.Widget:
        src_path = name if (name and os.path.isabs(name) and os.path.isfile(name)) else None
        if not src_path and name:
            try:
                p = theme.lookup_icon(
                    name, None, 96, 1,
                    Gtk.TextDirection.NONE,
                    Gtk.IconLookupFlags.PRELOAD,
                )
                if p and p.get_file():
                    src_path = p.get_file().get_path()
            except Exception:
                pass

        if src_path:
            cached = cls._stylize_icon_cached(src_path, 96)
            if cached:
                img = Gtk.Image.new_from_file(cached)
                img.set_pixel_size(size)
                return img

        img = Gtk.Image.new_from_icon_name("application-x-executable")
        img.set_pixel_size(size)
        return img

    # ── Settings panel ───────────────────────────────────────────────────

    def _build_settings_panel(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            vexpand=True,
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.add_css_class("hsr-settings")

        # ── Side selector ──
        box.append(self._settings_label("Panel Side"))
        side_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                           spacing=8, homogeneous=True)
        current_side = self._cfg.get("launcher", "side", fallback="right")
        left_btn = Gtk.ToggleButton(label="◀  Left")
        right_btn = Gtk.ToggleButton(label="Right  ▶")
        right_btn.set_group(left_btn)

        for btn, value in [(left_btn, "left"), (right_btn, "right")]:
            btn.add_css_class("hsr-settings-toggle")
            if current_side == value:
                btn.set_active(True)
            btn.connect("toggled", self._on_side_toggled, value)
            side_box.append(btn)
        box.append(side_box)

        # ── Full-panel Wallpaper ──
        box.append(self._settings_label("Wallpaper"))
        current_bg = self._cfg.get("launcher", "bg_path", fallback="")
        self._bg_path_lbl = Gtk.Label(
            label=os.path.basename(current_bg) if current_bg else "None (default)",
            xalign=0,
        )
        self._bg_path_lbl.add_css_class("hsr-settings-value")
        self._bg_path_lbl.set_ellipsize(Pango.EllipsizeMode.START)
        box.append(self._bg_path_lbl)

        bg_btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pick_btn = Gtk.Button(label="Choose image…")
        pick_btn.add_css_class("hsr-settings-btn")
        pick_btn.connect("clicked", self._on_pick_bg)
        clear_btn = Gtk.Button(label="Clear")
        clear_btn.add_css_class("hsr-settings-btn")
        clear_btn.connect("clicked", self._on_clear_bg)
        self._remove_bg_btn = Gtk.Button(label="Remove")
        self._remove_bg_btn.add_css_class("hsr-settings-btn")
        self._remove_bg_btn.add_css_class("danger")
        self._remove_bg_btn.set_tooltip_text("Remove current imported wallpaper from launcher")
        self._remove_bg_btn.connect(
            "clicked",
            lambda *_: self._remove_wallpaper(self._cfg.get("launcher", "bg_path", fallback="")),
        )
        bg_btn_row.append(pick_btn)
        bg_btn_row.append(clear_btn)
        bg_btn_row.append(self._remove_bg_btn)
        box.append(bg_btn_row)

        self._wall_thumb_btns = []
        self._wall_thumb_flow = Gtk.FlowBox(
            max_children_per_line=4,
            min_children_per_line=4,
            homogeneous=True,
            selection_mode=Gtk.SelectionMode.NONE,
            column_spacing=6,
            row_spacing=6,
        )
        box.append(self._wall_thumb_flow)
        self._rebuild_wall_thumbs()
        self._sync_wall_controls(current_bg)

        # ── Background opacity ──
        box.append(self._settings_label("Wallpaper Brightness"))
        opacity_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0.20, 1.0, 0.01
        )
        opacity_scale.set_value(self._get_opacity())
        opacity_scale.set_draw_value(True)
        opacity_scale.set_value_pos(Gtk.PositionType.RIGHT)
        opacity_scale.add_css_class("hsr-settings-scale")
        opacity_scale.connect("value-changed", self._on_opacity_changed)
        box.append(opacity_scale)

        # ── Font size ──
        box.append(self._settings_label("Font Size"))
        font_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cur_font = self._get_font_size()
        self._font_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 8, 18, 1
        )
        self._font_scale.set_digits(0)
        self._font_scale.set_round_digits(0)
        self._font_scale.set_draw_value(False)
        self._font_scale.set_hexpand(True)
        self._font_scale.set_value(cur_font)
        self._font_scale.add_css_class("hsr-settings-scale")
        self._font_scale.connect("value-changed", self._on_font_size_changed)

        self._font_val_lbl = Gtk.Label(label=f"{cur_font} px", xalign=1)
        self._font_val_lbl.add_css_class("hsr-settings-value")
        self._font_val_lbl.set_size_request(42, -1)

        reset_font_btn = Gtk.Button(label="Reset")
        reset_font_btn.add_css_class("hsr-settings-btn")
        reset_font_btn.connect("clicked", lambda *_: self._font_scale.set_value(DEFAULT_FONT_SIZE))

        font_row.append(self._font_scale)
        font_row.append(self._font_val_lbl)
        font_row.append(reset_font_btn)
        box.append(font_row)

        note = Gtk.Label(label="Changes are saved and applied live · Esc to close", xalign=0)
        note.add_css_class("hsr-settings-note")
        box.append(note)

        scroll.set_child(box)
        return scroll

    @staticmethod
    def _settings_label(text: str) -> Gtk.Label:
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.add_css_class("hsr-settings-label")
        return lbl

    # ── Power menu popup (HSR Radial Wheel) ──────────────────────────────

    def _wheel_btn(self):
        return self._pc_btn if self._wheel_kind == "pc" else self._power_btn

    def _pc_connect_command(self) -> str:
        """The [pc] connect command with {host} filled in, or "" when not configured."""
        cmd = self._cfg.get("pc", "connect", fallback="").strip()
        host = self._cfg.get("pc", "host", fallback="").strip()
        return cmd.replace("{host}", host) if cmd else ""

    def _set_wheel_kind(self, kind: str):
        self._wheel_kind = kind
        actions = list(self._wheel_defs[kind])
        icons = list(self._wheel_icon_sets[kind])
        if kind == "pc" and not self._pc_connect_command():
            keep = [i for i, a in enumerate(actions) if a[3] != "pc:connect"]
            actions = [actions[i] for i in keep]
            icons = [icons[i] for i in keep]
        self._power_actions = actions
        self._wheel_icon_surfaces = icons
        self._power_idx = 0
        self._power_hover_t = [1.0 if i == 0 else 0.0 for i in range(len(actions))]

    def _pc_connect_available(self) -> bool:
        """Connect is selectable while the PC is online (or when there is no status to go by)."""
        if self._pc_online is True:
            return True
        return self._pc_online is None and not self._cfg.get("pc", "host", fallback="").strip()

    def _wheel_sector_enabled(self, i: int) -> bool:
        if not (0 <= i < len(self._power_actions)):
            return False
        if self._power_actions[i][3] == "pc:connect":
            return self._pc_connect_available()
        return True

    def _step_enabled(self, start: int, delta: int) -> int:
        """Next selectable sector from `start` in the given direction (wraps; start if none)."""
        n = len(self._power_actions)
        for k in range(1, n + 1):
            cand = (start + delta * k) % n
            if self._wheel_sector_enabled(cand):
                return cand
        return start

    def _toggle_wheel(self, kind: str):
        mode = self._power_anim_mode
        if mode == "confirming":
            return
        if self._is_power_open() and self._wheel_kind == kind:
            self._close_power_popup(restore_focus=True)
            return
        if mode != "closed" and (self._wheel_kind != kind or mode in ("opening", "open")):
            self._close_power_popup(restore_focus=False)
        self._set_wheel_kind(kind)
        self._open_power_popup()

    def _run_wheel_cmd(self, cmd: str):
        if cmd == "pc:connect":
            command = self._pc_connect_command()
            if command:
                self._sidebar_action(None, command)
            return
        if cmd.startswith("pc:"):
            self._close_power_popup(restore_focus=False)
            if self._page == "apps" and hasattr(self, "_entry"):
                self._entry.grab_focus()
            self._pc_run(cmd[3:])
        else:
            self._sidebar_action(None, cmd)

    def _is_power_open(self) -> bool:
        return (
            self._power_backdrop is not None
            and self._power_backdrop.get_visible()
            and self._power_anim_mode in ("opening", "open")
        )

    def _stop_power_tick(self):
        """Cancel any active frame-clock animation callback for the power wheel."""
        if self._power_tick_id and self._power_wheel is not None:
            self._power_wheel.remove_tick_callback(self._power_tick_id)
        self._power_tick_id = 0
        self._power_last_frame_us = 0

    def _ensure_power_tick(self):
        """Start the frame-clock tick callback if not already running."""
        if self._power_wheel is None or self._power_tick_id:
            return
        self._power_last_frame_us = 0
        self._power_tick_id = self._power_wheel.add_tick_callback(self._on_power_tick)

    def _set_power_index(self, idx: int):
        """Switch active power sector and trigger smooth wedge/text transitions."""
        n = len(self._power_actions)
        if not (0 <= idx < n) or idx == self._power_idx or not self._wheel_sector_enabled(idx):
            return
        self._pc_disarm()
        self._power_prev_idx = self._power_idx
        self._power_idx = idx
        self._power_text_t = 0.0
        self._power_select_flash = 1.0
        self._ensure_power_tick()
        if self._power_wheel is not None:
            self._power_wheel.queue_draw()

    def _on_power_tick(self, widget: Gtk.Widget, frame_clock: Gdk.FrameClock) -> bool:
        """Advance HSR radial wheel open, hover glide, confirm, and close animations."""
        now_us = frame_clock.get_frame_time()
        if self._power_last_frame_us == 0:
            dt = 1.0 / 60.0
        else:
            dt = max(0.001, min(0.050, (now_us - self._power_last_frame_us) / 1_000_000.0))
        self._power_last_frame_us = now_us

        animating = False
        mode = self._power_anim_mode

        if mode == "opening":
            self._power_open_t = min(1.0, self._power_open_t + dt / 0.25)
            if self._power_open_t >= 1.0:
                self._power_anim_mode = "open"
            else:
                animating = True
        elif mode == "closing":
            self._power_open_t = max(0.0, self._power_open_t - dt / 0.15)
            if self._power_open_t <= 0.0:
                self._power_anim_mode = "closed"
                self._power_tick_id = 0
                self._power_last_frame_us = 0
                if self._power_backdrop is not None:
                    self._power_backdrop.remove_css_class("is-open")
                    self._power_backdrop.remove_css_class("is-closing")
                    self._power_backdrop.set_visible(False)
                return GLib.SOURCE_REMOVE
            animating = True
        elif mode == "confirming":
            self._power_confirm_t = min(1.0, self._power_confirm_t + dt / 0.115)
            if self._power_confirm_t >= 1.0:
                cmd = self._power_confirm_cmd
                self._power_confirm_cmd = None
                self._power_tick_id = 0
                self._power_last_frame_us = 0
                if cmd:
                    self._run_wheel_cmd(cmd)
                return GLib.SOURCE_REMOVE
            animating = True

        n = len(self._power_actions)
        if n and mode in ("opening", "open", "confirming"):
            step = (2.0 * math.pi) / n
            start_base = -math.pi / 2.0
            target_ang = start_base + self._power_idx * step
            diff = (target_ang - self._power_wheel_angle + math.pi) % (2.0 * math.pi) - math.pi
            if abs(diff) > 0.0012:
                self._power_wheel_angle += diff * (1.0 - math.exp(-24.0 * dt))
                animating = True
            else:
                self._power_wheel_angle = target_ang

            if len(self._power_hover_t) != n:
                self._power_hover_t = [1.0 if i == self._power_idx else 0.0 for i in range(n)]
            for i in range(n):
                target_h = 1.0 if i == self._power_idx else 0.0
                dh = target_h - self._power_hover_t[i]
                if abs(dh) > 0.004:
                    speed = 22.0 if target_h > 0.5 else 16.0
                    self._power_hover_t[i] += dh * (1.0 - math.exp(-speed * dt))
                    animating = True
                else:
                    self._power_hover_t[i] = target_h

            if self._power_text_t < 1.0:
                self._power_text_t = min(1.0, self._power_text_t + dt / 0.135)
                animating = True

            if self._power_select_flash > 0.002:
                self._power_select_flash = max(0.0, self._power_select_flash - dt / 0.20)
                animating = True
            else:
                self._power_select_flash = 0.0

        widget.queue_draw()
        if not animating:
            self._power_tick_id = 0
            self._power_last_frame_us = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _open_power_popup(self):
        if self._power_backdrop is None:
            return
        self._pc_disarm()
        self._power_anim_seq += 1
        seq = self._power_anim_seq
        self._power_return_focus = self.get_focus()
        self._power_confirm_cmd = None
        self._power_confirm_t = 0.0

        n = len(self._power_actions)
        self._power_idx = 0
        self._power_prev_idx = 0
        self._power_text_t = 1.0
        self._power_select_flash = 0.35
        self._power_wheel_angle = -math.pi / 2.0
        self._power_hover_t = [1.0 if i == 0 else 0.0 for i in range(n)]

        reversing_close = (
            self._power_anim_mode == "closing" and self._power_backdrop.get_visible()
        )
        if not reversing_close:
            self._power_open_t = 0.0
            self._power_backdrop.remove_css_class("is-open")
            self._power_backdrop.remove_css_class("is-closing")
            self._power_backdrop.set_visible(True)

        self._power_anim_mode = "opening"

        def start_backdrop():
            if seq == self._power_anim_seq and self._power_anim_mode in ("opening", "open"):
                self._power_backdrop.remove_css_class("is-closing")
                self._power_backdrop.add_css_class("is-open")
            return False

        GLib.timeout_add(16, start_backdrop)
        self._wheel_btn().add_css_class("active")
        if self._wheel_kind == "pc":
            self._pc_start_probing()
        self._ensure_power_tick()
        if self._power_wheel is not None:
            self._power_wheel.queue_draw()
            self._power_wheel.grab_focus()

    def _remove_wheel_btn_active(self):
        for btn in (getattr(self, "_power_btn", None), self._pc_btn):
            if btn is not None:
                btn.remove_css_class("active")

    def _close_power_popup(self, restore_focus: bool = True):
        self._pc_disarm()
        self._power_anim_seq += 1
        self._power_confirm_cmd = None
        self._power_confirm_t = 0.0
        was_open = self._is_power_open()

        if not restore_focus:
            self._stop_power_tick()
            self._power_anim_mode = "closed"
            self._power_open_t = 0.0
            if self._power_backdrop is not None:
                self._power_backdrop.remove_css_class("is-open")
                self._power_backdrop.remove_css_class("is-closing")
                self._power_backdrop.set_visible(False)
            self._remove_wheel_btn_active()
            self._power_return_focus = None
            return

        if (
            self._power_backdrop is None
            or not self._power_backdrop.get_visible()
            or self._power_anim_mode in ("closed", "closing")
        ):
            self._power_return_focus = None
            return

        self._power_anim_mode = "closing"
        self._power_backdrop.remove_css_class("is-open")
        self._power_backdrop.add_css_class("is-closing")
        self._remove_wheel_btn_active()
        if was_open:
            prev = self._power_return_focus
            if prev is not None and prev.get_mapped():
                prev.grab_focus()
            elif self._wheel_btn() is not None:
                self._wheel_btn().grab_focus()
        self._power_return_focus = None
        self._ensure_power_tick()

    def _toggle_power_popup(self):
        self._toggle_wheel("power")

    def _activate_power_index(self, idx: int):
        if self._power_anim_mode in ("closing", "confirming"):
            return
        if 0 <= idx < len(self._power_actions) and self._wheel_sector_enabled(idx):
            self._set_power_index(idx)
            _icon_file, _title, _sub, cmd = self._power_actions[idx]
            if cmd == "pc:status" and self._cfg.get("pc", "host", fallback="").strip():
                # Silent refresh: re-check the PC, flash the wedge, keep the wheel open.
                self._pc_probe()
                self._power_select_flash = 1.0
                self._ensure_power_tick()
                return
            if cmd in PC_CONFIRM_CMDS and not self._pc_shutdown_armed:
                self._pc_arm_shutdown()
                return
            self._pc_disarm()
            self._power_anim_seq += 1
            self._power_anim_mode = "confirming"
            self._power_confirm_t = 0.0
            self._power_confirm_cmd = cmd
            self._power_select_flash = 1.0
            if self._power_backdrop is not None:
                self._power_backdrop.remove_css_class("is-open")
                self._power_backdrop.add_css_class("is-closing")
            self._ensure_power_tick()

    @staticmethod
    def _load_white_svg_surface(path: str, size: int = 80) -> cairo.ImageSurface | None:
        """Render an SVG into a pure crisp white (#ffffff) premultiplied Cairo surface."""
        try:
            png_bytes = subprocess.check_output(
                ["rsvg-convert", "-w", str(size), "-h", str(size), path],
                stderr=subprocess.DEVNULL, timeout=2,
            )
            im = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
            raw = bytearray(im.size[0] * im.size[1] * 4)
            px = list(im.get_flattened_data())
            for i, (_r, _g, _b, a) in enumerate(px):
                off = i * 4
                raw[off]     = a
                raw[off + 1] = a
                raw[off + 2] = a
                raw[off + 3] = a
            return cairo.ImageSurface.create_for_data(
                raw, cairo.FORMAT_ARGB32, im.size[0], im.size[1], im.size[0] * 4
            )
        except Exception:
            return None

    def _build_power_popup(self) -> Gtk.Widget:
        backdrop = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            hexpand=True,
            vexpand=True,
        )
        backdrop.add_css_class("hsr-power-backdrop")
        backdrop.set_visible(False)

        self._wheel_defs = {
            "power": [
                ("lock.svg",    "Lock Screen", "Lock current session",
                 "/home/mirrormira/.local/share/quickshell-lockscreen/lock.sh || loginctl lock-session"),
                ("suspend.svg", "Suspend",     "Lock & enter sleep",
                 "/home/mirrormira/.local/share/quickshell-lockscreen/lock-and-suspend"),
                ("logout.svg",  "Log Out",     "Exit Niri session",
                 "niri msg action quit --skip-confirmation"),
                ("reboot.svg",  "Reboot",      "Restart system",
                 "systemctl reboot"),
                ("power.svg",   "Shut Down",   "Power off system",
                 "systemctl poweroff"),
            ],
            # Remote PC: "pc:<action>" is run through the backend command (see PC_ACTIONS).
            "pc": [
                ("pc-wake.svg",   "Wake",         "Send the magic packet",       "pc:wake"),
                ("pc-wait.svg",   "Wake & Wait",  "Wake and wait until online",  "pc:wakewait"),
                ("pc-status.svg", "Check Status", "Is the PC online?",           "pc:status"),
                ("pc-connect.svg", "Connect",     "Open a remote session",       "pc:connect"),
                ("reboot.svg",    "Reboot",       "Restart the PC",              "pc:reboot"),
                ("power.svg",     "Shut Down",    "Power off the PC",            "pc:shutdown"),
            ],
        }

        icon_size = 40
        self._wheel_icon_sets = {
            kind: [
                self._load_white_svg_surface(os.path.join(SIDEBAR_ICON_DIR, fn), icon_size * 2)
                for fn, *_ in actions
            ]
            for kind, actions in self._wheel_defs.items()
        }
        self._wheel_kind = "power"
        self._power_actions = self._wheel_defs["power"]
        self._wheel_icon_surfaces = self._wheel_icon_sets["power"]

        wheel_size = 424
        r_outer = 166.0
        r_halo = r_outer + 22.0
        r_wedge = r_outer + 10.0
        r_inner = 92.0
        r_icon = (r_inner + r_outer) / 2.0
        n_sec = len(self._power_actions)
        step = (2.0 * math.pi) / n_sec
        start_base = -math.pi / 2.0
        self._power_hover_t = [1.0 if i == 0 else 0.0 for i in range(n_sec)]

        wheel = Gtk.DrawingArea(
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            hexpand=True,
            vexpand=True,
        )
        wheel.set_size_request(wheel_size, wheel_size)
        wheel.set_content_width(wheel_size)
        wheel.set_content_height(wheel_size)
        wheel.set_can_focus(True)
        self._power_wheel = wheel

        def point_to_sector(x: float, y: float) -> tuple[float, int | None]:
            n_sec = len(self._power_actions)
            step = (2.0 * math.pi) / n_sec
            cx = wheel.get_width() / 2.0
            cy = wheel.get_height() / 2.0
            dx, dy = x - cx, y - cy
            dist = math.hypot(dx, dy)
            if r_inner <= dist <= r_halo:
                ang = (math.atan2(dy, dx) - (start_base - step / 2.0)) % (2.0 * math.pi)
                return dist, int(ang // step) % n_sec
            return dist, None

        def draw_action_text(cr, cx: float, cy: float, idx: int, alpha: float, y_off: float, fscale: float):
            if alpha <= 0.01 or not (0 <= idx < len(self._power_actions)):
                return
            _, title, sub, cmd = self._power_actions[idx]
            if self._pc_shutdown_armed and cmd in PC_CONFIRM_CMDS:
                sub = "Select again to confirm"
            cr.select_font_face("D-DIN", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(16.0 * fscale)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.98 * alpha)
            text = cr.text_extents(title)
            cr.move_to(cx - text.width / 2.0 - text.x_bearing, cy + 18.0 + y_off)
            cr.show_text(title)

            cr.select_font_face("D-DIN", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(10.5 * fscale)
            cr.set_source_rgba(0.83, 0.77, 0.63, 0.78 * alpha)
            sext = cr.text_extents(sub)
            cr.move_to(cx - sext.width / 2.0 - sext.x_bearing, cy + 37.0 + y_off)
            cr.show_text(sub)

        def draw(da, cr, w, h):
            mode = self._power_anim_mode
            if mode == "closed":
                return

            n_sec = len(self._power_actions)
            step = (2.0 * math.pi) / n_sec
            icon_surfaces = self._wheel_icon_surfaces
            cx, cy = w / 2.0, h / 2.0
            accent_rgb = hex_to_rgb(self._accent)
            fscale = self._get_font_size() / DEFAULT_FONT_SIZE

            p = self._power_open_t
            confirm_boost = 0.0
            global_alpha = 1.0
            open_sweep = 0.0

            if mode == "closing":
                c = 1.0 - p
                ce = _ease_in_cubic(c)
                ce_out = _ease_out_cubic(c)
                hub_scale = 1.0 - 0.22 * ce
                hub_alpha = 1.0 - ce_out
                ring_scale = 1.0 - 0.24 * ce
                ring_rot = 0.14 * ce_out
                ring_alpha = 1.0 - ce_out
                wedge_e = max(0.0, 1.0 - 1.15 * ce_out)
                med_e = 1.0 - 0.30 * ce
                arrow_e = max(0.0, 1.0 - 1.2 * ce_out)
                text_p = max(0.0, 1.0 - 1.4 * ce_out)
                global_alpha = 1.0 - ce_out
            elif mode == "confirming":
                cf = self._power_confirm_t
                confirm_boost = math.sin(min(1.0, cf / 0.65) * math.pi)
                punch = 1.0 + 0.045 * math.sin(cf * math.pi * 0.8)
                hub_scale = punch
                hub_alpha = 1.0
                ring_scale = punch
                ring_rot = 0.0
                ring_alpha = 1.0
                wedge_e = 1.0
                med_e = 1.0 + 0.08 * confirm_boost
                arrow_e = 1.0
                text_p = 1.0
                global_alpha = 1.0 - _ease_in_cubic(_clamp01((cf - 0.35) / 0.65))
            else:
                hub_p = _clamp01(p / 0.72)
                hub_scale = 0.68 + 0.32 * _ease_out_back(hub_p, 1.25)
                hub_alpha = _ease_out_cubic(_clamp01(p / 0.42))
                ring_p = _clamp01((p - 0.05) / 0.80)
                ring_e = _ease_out_cubic(ring_p)
                ring_scale = 0.72 + 0.28 * ring_e
                ring_rot = -0.22 * (1.0 - ring_e)
                ring_alpha = _ease_out_cubic(_clamp01((p - 0.03) / 0.45))
                wedge_e = _ease_out_cubic(_clamp01((p - 0.10) / 0.78))
                med_e = _ease_out_back(_clamp01((p - 0.08) / 0.68), 1.35)
                arrow_e = _ease_out_back(_clamp01((p - 0.16) / 0.68), 1.20)
                text_p = _ease_out_cubic(_clamp01((p - 0.16) / 0.64))
                if mode == "opening" and 0.04 < p < 0.94:
                    open_sweep = math.sin(_clamp01((p - 0.04) / 0.90) * math.pi)

            if global_alpha <= 0.005:
                return

            # Outer frosted ring, cardinal dots, and golden gliding wedge
            ring_op = ring_alpha * global_alpha
            if ring_op > 0.005:
                cr.save()
                cr.translate(cx, cy)
                cr.rotate(ring_rot)
                cr.scale(ring_scale, ring_scale)
                cr.translate(-cx, -cy)

                ring_grad = cairo.RadialGradient(cx, cy, r_inner, cx, cy, r_halo)
                ring_grad.add_color_stop_rgba(0.00, 0.12, 0.13, 0.17, 0.92 * ring_op)
                ring_grad.add_color_stop_rgba(0.45, 0.09, 0.10, 0.14, 0.86 * ring_op)
                ring_grad.add_color_stop_rgba(0.68, 0.07, 0.08, 0.11, 0.68 * ring_op)
                ring_grad.add_color_stop_rgba(0.84, 0.05, 0.06, 0.09, 0.28 * ring_op)
                ring_grad.add_color_stop_rgba(1.00, 0.04, 0.05, 0.08, 0.00)
                cr.new_path()
                cr.arc(cx, cy, r_halo, 0, 2.0 * math.pi)
                cr.arc_negative(cx, cy, r_inner, 2.0 * math.pi, 0)
                cr.close_path()
                cr.set_source(ring_grad)
                cr.fill()

                # Brief HSR holographic outer-rim dual sweep arcs during open animation
                if open_sweep > 0.01:
                    sweep_span = math.pi * wedge_e
                    cr.set_line_width(1.25)
                    cr.set_line_cap(cairo.LINE_CAP_ROUND)
                    cr.set_source_rgba(*accent_rgb, 0.36 * open_sweep * ring_op)
                    cr.arc(cx, cy, r_outer + 2.0, start_base, start_base + sweep_span)
                    cr.stroke()
                    cr.arc(cx, cy, r_outer + 2.0, start_base + math.pi, start_base + math.pi + sweep_span)
                    cr.stroke()

                # Gliding golden selection wedge + white inner-rim indicator arc
                if wedge_e > 0.02:
                    half_span = (step / 2.0) * (0.28 + 0.72 * wedge_e)
                    a0 = self._power_wheel_angle - half_span
                    a1 = self._power_wheel_angle + half_span
                    r_w_cur = r_inner + (r_wedge - r_inner) * (0.25 + 0.75 * wedge_e)
                    flash = max(self._power_select_flash * 0.45, confirm_boost * 0.90)
                    w_alpha = min(1.0, wedge_e) * ring_op

                    wg = cairo.RadialGradient(cx, cy, r_inner, cx, cy, r_w_cur)
                    wg.add_color_stop_rgba(
                        0.00,
                        0.88 + 0.11 * flash, 0.75 + 0.16 * flash, 0.45 + 0.25 * flash,
                        min(1.0, (0.90 + 0.08 * flash) * w_alpha),
                    )
                    wg.add_color_stop_rgba(
                        0.55,
                        0.78 + 0.14 * flash, 0.65 + 0.16 * flash, 0.36 + 0.20 * flash,
                        min(1.0, (0.72 + 0.12 * flash) * w_alpha),
                    )
                    wg.add_color_stop_rgba(0.82, 0.68, 0.56, 0.30, 0.34 * w_alpha)
                    wg.add_color_stop_rgba(1.00, 0.58, 0.48, 0.26, 0.00)
                    cr.new_path()
                    cr.arc(cx, cy, r_w_cur, a0, a1)
                    cr.arc_negative(cx, cy, r_inner, a1, a0)
                    cr.close_path()
                    cr.set_source(wg)
                    cr.fill()

                    if a1 - a0 > 0.09:
                        arc_a0, arc_a1 = a0 + 0.04, a1 - 0.04
                        if flash > 0.02:
                            cr.set_line_width(9.0)
                            cr.set_line_cap(cairo.LINE_CAP_ROUND)
                            cr.set_source_rgba(*accent_rgb, 0.30 * flash * w_alpha)
                            cr.arc(cx, cy, r_inner + 4.0, arc_a0, arc_a1)
                            cr.stroke()

                        cr.set_line_width(4.5 + 1.2 * flash)
                        cr.set_line_cap(cairo.LINE_CAP_ROUND)
                        cr.set_source_rgba(1.0, 1.0, 1.0, 0.96 * w_alpha)
                        cr.arc(cx, cy, r_inner + 4.0, arc_a0, arc_a1)
                        cr.stroke()

                # Subtle 4 cardinal dots near outer perimeter
                dot_scale = 0.35 + 0.65 * min(1.0, ring_scale)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.75 * ring_op)
                for ang in (-math.pi / 2.0, 0.0, math.pi / 2.0, math.pi):
                    cr.arc(
                        cx + (r_outer - 2.0) * math.cos(ang),
                        cy + (r_outer - 2.0) * math.sin(ang),
                        2.1 * dot_scale, 0, 2.0 * math.pi,
                    )
                    cr.fill()

                cr.restore()

            # Crisp white sector icons (staggered radial pop-in & smooth hover lift)
            hover_list = self._power_hover_t if len(self._power_hover_t) == n_sec else [0.0] * n_sec
            sector_ok = [self._wheel_sector_enabled(k) for k in range(n_sec)]
            for i in range(n_sec):
                surf = icon_surfaces[i] if i < len(icon_surfaces) else None
                if surf is None:
                    continue
                if mode == "closing":
                    c_val = 1.0 - p
                    ie = 1.0 - 0.26 * _ease_in_cubic(c_val)
                    ia = 1.0 - _ease_out_cubic(c_val)
                elif mode == "confirming":
                    ie = 1.0
                    ia = 1.0
                else:
                    delay = i * 0.052
                    ti = _clamp01((p - 0.10 - delay) / 0.56)
                    ie = _ease_out_back(ti, 1.32)
                    ia = _ease_out_cubic(_clamp01((p - 0.10 - delay) / 0.34))

                alpha = ia * global_alpha
                if not sector_ok[i]:
                    alpha *= 0.26           # unavailable (e.g. Connect while the PC is off)
                if alpha <= 0.01:
                    continue

                ht = hover_list[i] if sector_ok[i] else 0.0
                mid = start_base + i * step + ring_rot
                r_cur = (r_inner + 10.0 + (r_icon - r_inner - 10.0) * ie) * ring_scale + 4.5 * ht
                icx = cx + r_cur * math.cos(mid)
                icy = cy + r_cur * math.sin(mid)
                c_pop = 0.10 * confirm_boost if i == self._power_idx else 0.0
                icon_scale = (0.58 + 0.42 * ie) * (1.0 + 0.16 * ht + c_pop)

                if ht > 0.02:
                    aura = cairo.RadialGradient(icx, icy, 2.0, icx, icy, 28.0 * icon_scale)
                    aura.add_color_stop_rgba(0.0, 1.0, 0.94, 0.78, 0.24 * ht * alpha)
                    aura.add_color_stop_rgba(1.0, 1.0, 0.94, 0.78, 0.00)
                    cr.arc(icx, icy, 28.0 * icon_scale, 0, 2.0 * math.pi)
                    cr.set_source(aura)
                    cr.fill()

                cr.save()
                cr.translate(icx, icy)
                draw_scale = (icon_size / float(max(1, surf.get_width()))) * icon_scale
                cr.scale(draw_scale, draw_scale)
                cr.set_source_surface(surf, -surf.get_width() / 2.0, -surf.get_height() / 2.0)
                cr.get_source().set_filter(cairo.FILTER_BILINEAR)
                cr.paint_with_alpha(alpha * (0.80 + 0.20 * ht))
                cr.restore()

            # Inner hub circle
            hub_op = hub_alpha * global_alpha
            if hub_op > 0.005:
                r_hub = r_inner * hub_scale
                hub_grad = cairo.RadialGradient(
                    cx - 24.0 * hub_scale, cy - 28.0 * hub_scale, 12.0 * hub_scale,
                    cx, cy, r_hub,
                )
                hub_grad.add_color_stop_rgba(0.0, 0.22, 0.23, 0.27, 0.95 * hub_op)
                hub_grad.add_color_stop_rgba(1.0, 0.09, 0.10, 0.13, 0.96 * hub_op)
                cr.arc(cx, cy, r_hub, 0, 2.0 * math.pi)
                cr.set_source(hub_grad)
                cr.fill()

                cr.set_line_width(1.6)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.50 * hub_op)
                cr.arc(cx, cy, r_hub, 0, 2.0 * math.pi)
                cr.stroke()

                if r_hub > 12.0:
                    cr.set_line_width(1.0)
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.14 * hub_op)
                    cr.arc(cx, cy, r_hub - 6.0, 0, 2.0 * math.pi)
                    cr.stroke()

            # Center confirm medallion + 4 cardinal gold arrows + active compass arc
            med_op = _clamp01(med_e) * global_alpha
            my = cy - 22.0 * hub_scale
            if med_op > 0.01:
                r_med = 15.0 * max(0.35, med_e)
                state = self._pc_online if self._wheel_kind == "pc" else None
                if state is None:
                    cr.set_source_rgba(0.05, 0.05, 0.06, 0.96 * med_op)
                    ring_rgb = accent_rgb
                else:
                    fill_rgb, ring_rgb = PC_ONLINE_COLORS if state else PC_OFFLINE_COLORS
                    glow = cairo.RadialGradient(cx - 4.0, my - 5.0, 1.0, cx, my, r_med)
                    glow.add_color_stop_rgba(0.0, min(1.0, fill_rgb[0] + 0.22), min(1.0, fill_rgb[1] + 0.22),
                                             min(1.0, fill_rgb[2] + 0.22), 0.98 * med_op)
                    glow.add_color_stop_rgba(1.0, *fill_rgb, 0.98 * med_op)
                    cr.set_source(glow)
                cr.arc(cx, my, r_med, 0, 2.0 * math.pi)
                cr.fill()
                cr.set_line_width(1.6)
                cr.set_source_rgba(*ring_rgb, 0.92 * med_op)
                cr.arc(cx, my, r_med, 0, 2.0 * math.pi)
                cr.stroke()

                # Rotating directional gold compass arc tracking the active wedge angle
                cr.set_line_width(2.6)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.set_source_rgba(
                    min(1.0, accent_rgb[0] + 0.18),
                    min(1.0, accent_rgb[1] + 0.18),
                    min(1.0, accent_rgb[2] + 0.15),
                    0.95 * med_op,
                )
                cr.arc(cx, my, r_med, self._power_wheel_angle - 0.52, self._power_wheel_angle + 0.52)
                cr.stroke()

                if arrow_e > 0.01:
                    for ang in (-math.pi / 2.0, 0.0, math.pi / 2.0, math.pi):
                        align = max(0.0, math.cos(ang - self._power_wheel_angle)) ** 2
                        ca, sa = math.cos(ang), math.sin(ang)
                        px_v, py_v = -sa, ca
                        base = 9.0 + 9.0 * arrow_e + 1.8 * align
                        tip = base + 5.0 + 0.8 * align
                        hw = 3.2
                        cr.set_source_rgba(
                            *accent_rgb,
                            (0.76 + 0.24 * align) * _clamp01(arrow_e) * global_alpha,
                        )
                        cr.move_to(cx + tip * ca, my + tip * sa)
                        cr.line_to(cx + base * ca + hw * px_v, my + base * sa + hw * py_v)
                        cr.line_to(cx + base * ca - hw * px_v, my + base * sa - hw * py_v)
                        cr.close_path()
                        cr.fill()

                # Crisp vector return glyph (avoids missing-glyph tofu box in D-DIN)
                s = max(0.4, min(1.1, med_e))
                cr.save()
                cr.translate(cx, my)
                cr.scale(s, s)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.95 * med_op)
                cr.set_line_width(1.8)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                # Stem + horizontal return shaft
                cr.move_to(4.2, -3.6)
                cr.line_to(4.2, 1.8)
                cr.line_to(-4.2, 1.8)
                cr.stroke()
                # Left-pointing arrowhead
                cr.move_to(-1.5, -1.0)
                cr.line_to(-4.5, 1.8)
                cr.line_to(-1.5, 4.6)
                cr.stroke()
                cr.restore()

            # Active action title & subtitle centered inside hub (crossfaded on switch)
            txt_alpha = text_p * global_alpha
            if txt_alpha > 0.01:
                base_slide = 7.0 * (1.0 - text_p)
                tt = self._power_text_t
                if tt < 1.0 and self._power_prev_idx != self._power_idx:
                    out_t = _clamp01(tt / 0.45)
                    in_t = _clamp01((tt - 0.38) / 0.62)
                    if out_t < 1.0:
                        oe = _ease_out_cubic(out_t)
                        draw_action_text(
                            cr, cx, cy,
                            self._power_prev_idx,
                            (1.0 - oe) * txt_alpha,
                            base_slide - 5.0 * oe,
                            fscale,
                        )
                    if in_t > 0.0:
                        ie = _ease_out_cubic(in_t)
                        draw_action_text(
                            cr, cx, cy,
                            self._power_idx,
                            ie * txt_alpha,
                            base_slide + 6.0 * (1.0 - ie),
                            fscale,
                        )
                else:
                    draw_action_text(cr, cx, cy, self._power_idx, txt_alpha, base_slide, fscale)

        wheel.set_draw_func(draw)

        motion = Gtk.EventControllerMotion()
        def on_motion(_m, x, y):
            if self._power_anim_mode in ("closing", "confirming"):
                return
            _dist, sec = point_to_sector(x, y)
            if sec is not None:
                self._set_power_index(sec)
        motion.connect("motion", on_motion)
        wheel.add_controller(motion)

        wclick = Gtk.GestureClick()
        wclick.set_button(1)
        def on_wheel_press(_g, _n_press, x, y):
            if self._power_anim_mode in ("closing", "confirming"):
                return
            dist, sec = point_to_sector(x, y)
            if sec is not None:
                self._activate_power_index(sec)
            elif dist < r_inner:
                self._activate_power_index(self._power_idx)
            else:
                self._close_power_popup(restore_focus=True)
        wclick.connect("pressed", on_wheel_press)
        wheel.add_controller(wclick)

        bg_click = Gtk.GestureClick()
        def on_backdrop_press(_g, _n_press, x, y):
            if self._power_anim_mode in ("closing", "confirming"):
                return
            target = backdrop.pick(x, y, Gtk.PickFlags.DEFAULT)
            if target is None or (target is not wheel and not target.is_ancestor(wheel)):
                self._close_power_popup(restore_focus=True)
        bg_click.connect("pressed", on_backdrop_press)
        backdrop.add_controller(bg_click)

        backdrop.append(wheel)
        return backdrop

    # ── Sidebar (downloaded .webp + matching HSR line-art SVGs) ──────────

    @classmethod
    def _sidebar_icon(cls, filename: str, size: int = 22) -> Gtk.Image:
        path = os.path.join(SIDEBAR_ICON_DIR, filename)
        if not filename.lower().endswith(".svg"):
            tex = cls._load_texture(path)
            if tex is not None:
                img = Gtk.Image.new_from_paintable(tex)
                img.set_pixel_size(size)
                return img
        img = Gtk.Image.new_from_file(path)
        img.set_pixel_size(size)
        return img

    def _build_sidebar(self) -> Gtk.Widget:
        bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                      spacing=0, valign=Gtk.Align.FILL, vexpand=True)
        bar.add_css_class("hsr-sidebar")

        # Larger HSR close icon at top above the capsule (color change on hover/focus, no box highlight)
        close_img = self._sidebar_icon("close.svg", 36)
        close_btn = Gtk.Button(halign=Gtk.Align.CENTER)
        close_btn.set_child(close_img)
        close_btn.add_css_class("hsr-sidebar-btn")
        close_btn.add_css_class("hsr-sidebar-close")
        close_btn.set_tooltip_text("Close (Esc)")
        close_btn.connect("clicked", self._quit)
        close_state = {"hovered": False}
        def sync_close_icon(*_):
            hot = close_state["hovered"] or close_btn.has_focus()
            fn = "close-hover.svg" if hot else "close.svg"
            close_img.set_from_file(os.path.join(SIDEBAR_ICON_DIR, fn))
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: (close_state.__setitem__("hovered", True), sync_close_icon()))
        motion.connect("leave", lambda *_: (close_state.__setitem__("hovered", False), sync_close_icon()))
        close_btn.add_controller(motion)
        close_btn.connect("notify::has-focus", sync_close_icon)
        bar.append(close_btn)

        # Thin rounded pill capsule encircling the function buttons + power button
        capsule = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                          spacing=6, valign=Gtk.Align.FILL, vexpand=True,
                          halign=Gtk.Align.CENTER)
        capsule.add_css_class("hsr-sidebar-capsule")

        notif_btn = Gtk.Button(halign=Gtk.Align.CENTER)
        notif_btn.set_child(self._sidebar_icon("notification.webp", 26))
        notif_btn.add_css_class("hsr-sidebar-btn")
        notif_btn.set_tooltip_text("System Notifications")
        notif_btn.connect(
            "clicked",
            self._sidebar_action,
            "noctalia msg panel-open control-center notifications",
        )
        capsule.append(notif_btn)

        self._clip_btn = Gtk.Button(halign=Gtk.Align.CENTER)
        self._clip_btn.set_child(self._sidebar_icon("clipboard.svg", 30))
        self._clip_btn.add_css_class("hsr-sidebar-btn")
        self._clip_btn.set_tooltip_text("Clipboard")
        self._clip_btn.connect("clicked", self._on_clipboard_clicked)
        capsule.append(self._clip_btn)

        cam_btn = Gtk.Button(halign=Gtk.Align.CENTER)
        cam_btn.set_child(self._sidebar_icon("camera.svg", 30))
        cam_btn.add_css_class("hsr-sidebar-btn")
        cam_btn.set_tooltip_text("Screenshot")
        cam_btn.connect("clicked", self._sidebar_action, "niri msg action screenshot")
        capsule.append(cam_btn)

        self._pc_btn = Gtk.Button(halign=Gtk.Align.CENTER)
        self._pc_btn.set_child(self._sidebar_icon("pc.svg", 30))
        self._pc_btn.add_css_class("hsr-sidebar-btn")
        self._pc_btn.set_tooltip_text("Remote PC")
        self._pc_btn.connect("clicked", lambda _: self._toggle_wheel("pc"))
        capsule.append(self._pc_btn)

        self._gear_btn = Gtk.Button(halign=Gtk.Align.CENTER)
        self._gear_btn.set_child(self._sidebar_icon("gear.svg", 30))
        self._gear_btn.add_css_class("hsr-sidebar-btn")
        self._gear_btn.set_tooltip_text("Settings")
        self._gear_btn.connect(
            "clicked",
            lambda _: self._show_page("apps" if self._page == "settings" else "settings")
        )
        capsule.append(self._gear_btn)

        capsule.append(Gtk.Box(vexpand=True))

        # Larger HSR power button raised cleanly inside bottom of capsule
        self._power_btn = Gtk.Button(halign=Gtk.Align.CENTER)
        self._power_btn.set_child(self._sidebar_icon("power.svg", 36))
        self._power_btn.add_css_class("hsr-sidebar-btn")
        self._power_btn.add_css_class("hsr-sidebar-power")
        self._power_btn.set_tooltip_text("Power Menu")
        self._power_btn.connect("clicked", lambda _: self._toggle_wheel("power"))
        capsule.append(self._power_btn)

        self._sidebar_btns = [
            notif_btn,
            self._clip_btn,
            cam_btn,
            self._pc_btn,
            self._gear_btn,
            self._power_btn,
            close_btn,
        ]

        bar.append(capsule)
        return bar

    # ── Event handlers ───────────────────────────────────────────────────

    def _on_search(self, entry):
        self._query = entry.get_text().lower()
        self._layout_app_grid()

    def _on_search_activate(self, entry):
        if self._grid_cells:
            self._launch(None, self._grid_cells[0]["app"])

    def _launch(self, btn, target):
        env = clean_child_env()
        try:
            if isinstance(target, dict):
                args = _parse_exec_args(
                    target["exec"], target.get("name", ""), target.get("desktop", "")
                )
                if args:
                    if target.get("terminal"):
                        args = _wrap_terminal_args(args)
                    cwd = target.get("cwd") or None
                    if cwd and not os.path.isdir(cwd):
                        cwd = None
                    subprocess.Popen(
                        args, cwd=cwd, env=env, start_new_session=True,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
            else:
                subprocess.Popen(
                    target, shell=True, env=env, start_new_session=True,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
        except Exception as e:
            print(f"[hsr-launcher] launch failed: {target!r} — {e}")
        self._quit()

    def _sidebar_action(self, btn, cmd: str):
        subprocess.Popen(
            cmd, shell=True, env=clean_child_env(), start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self._quit()

    def _on_clipboard_clicked(self, btn):
        self._show_page("apps" if self._page == "clipboard" else "clipboard")

    # ── Native HSR Clipboard Manager ─────────────────────────────────────

    @staticmethod
    def _fmt_rel_time(ts: float) -> str:
        diff = max(0, int(time.time() - ts))
        if diff < 60:
            return "just now"
        if diff < 3600:
            return f"{diff // 60} min ago"
        if diff < 86400:
            return f"{diff // 3600} hr ago"
        return f"{diff // 86400} d ago"

    def _sorted_clip_items(self) -> list[dict]:
        items = load_clipboard_history()
        pinned = [it for it in items if it.get("pinned")]
        unpinned = [it for it in items if not it.get("pinned")]
        pinned.sort(key=lambda it: it.get("timestamp", 0), reverse=True)
        unpinned.sort(key=lambda it: it.get("timestamp", 0), reverse=True)
        return pinned + unpinned

    def _selected_clip_item(self) -> dict | None:
        if not self._clip_entries:
            return None
        for it in self._clip_entries:
            if it.get("id") == self._clip_selected_id:
                return it
        return self._clip_entries[0]

    def _build_clipboard_panel(self) -> Gtk.Widget:
        self._clip_query = ""
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12,
                       hexpand=True, vexpand=True)
        root.add_css_class("hsr-clip-root")

        # ── Left pane: Header + Filter + Entry List ──
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        left.add_css_class("hsr-clip-left")
        left.set_size_request(254, -1)

        lhdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ltitle = Gtk.Label(label="Clipboard", xalign=0, hexpand=True)
        ltitle.add_css_class("hsr-clip-title")

        clear_btn = Gtk.Button(halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        clear_btn.set_child(self._sidebar_icon("trash.svg", 16))
        clear_btn.add_css_class("hsr-clip-action")
        clear_btn.add_css_class("danger")
        clear_btn.set_tooltip_text("Clear Unpinned History")
        clear_btn.connect("clicked", lambda *_: self._clear_clip_history())
        self._clip_clear_btn = clear_btn
        lhdr.append(ltitle)
        lhdr.append(clear_btn)
        left.append(lhdr)

        sbox = Gtk.Box()
        sbox.add_css_class("hsr-clip-search")
        centry = Gtk.SearchEntry()
        centry.set_placeholder_text("Filter clipboard…")
        centry.set_hexpand(True)
        centry.connect("search-changed", self._on_clip_filter_changed)
        centry.connect("activate", lambda *_: self._activate_selected_clip(close=True))
        sbox.append(centry)
        self._clip_entry_widget = centry
        left.append(sbox)

        lscroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            vexpand=True,
        )
        lscroll.add_css_class("hsr-clip-list-scroll")
        self._clip_list_scroll = lscroll

        lbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self._clip_list_box = lbox
        lscroll.set_child(lbox)
        left.append(lscroll)

        # ── Right pane: Preview Header + Actions + Preview Body ──
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                        hexpand=True, vexpand=True)

        rhdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ptitle = Gtk.Label(label="Clipboard Entry", xalign=0, hexpand=True)
        ptitle.add_css_class("hsr-clip-preview-title")
        ptitle.set_ellipsize(Pango.EllipsizeMode.END)
        self._clip_prev_title = ptitle
        rhdr.append(ptitle)

        copy_btn = Gtk.Button()
        copy_btn.set_child(self._sidebar_icon("copy.svg", 16))
        copy_btn.add_css_class("hsr-clip-action")
        copy_btn.set_tooltip_text("Copy to Clipboard (Enter)")
        copy_btn.connect("clicked", lambda *_: self._activate_selected_clip(close=False))
        self._clip_copy_btn = copy_btn

        pin_btn = Gtk.Button()
        pin_btn.set_child(self._sidebar_icon("pin.svg", 16))
        pin_btn.add_css_class("hsr-clip-action")
        pin_btn.set_tooltip_text("Pin / Unpin Entry (Ctrl+P)")
        pin_btn.connect("clicked", lambda *_: self._toggle_pin_selected_clip())
        self._clip_pin_btn = pin_btn

        del_btn = Gtk.Button()
        del_btn.set_child(self._sidebar_icon("trash.svg", 16))
        del_btn.add_css_class("hsr-clip-action")
        del_btn.add_css_class("danger")
        del_btn.set_tooltip_text("Delete Entry (Del)")
        del_btn.connect("clicked", lambda *_: self._delete_selected_clip())
        self._clip_del_btn = del_btn

        close_btn = Gtk.Button(label="✕")
        close_btn.add_css_class("hsr-clip-action")
        close_btn.add_css_class("hsr-clip-close")
        close_btn.set_tooltip_text("Back to Apps (Esc)")
        close_btn.connect("clicked", lambda *_: self._show_page("apps"))

        for ab in (copy_btn, pin_btn, del_btn, close_btn):
            rhdr.append(ab)
        right.append(rhdr)

        pmeta = Gtk.Label(label="", xalign=0)
        pmeta.add_css_class("hsr-clip-meta-sub")
        pmeta.set_ellipsize(Pango.EllipsizeMode.END)
        self._clip_prev_meta = pmeta
        right.append(pmeta)

        pbody = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        hexpand=True, vexpand=True)
        pbody.add_css_class("hsr-clip-preview-box")
        self._clip_prev_body = pbody
        right.append(pbody)

        root.append(left)
        root.append(right)

        self._refresh_clipboard_view()
        return root

    def _on_clip_filter_changed(self, entry):
        self._clip_query = entry.get_text().strip().lower()
        self._refresh_clipboard_view()

    def _make_clip_row(self, entry: dict) -> Gtk.Button:
        btn = Gtk.Button()
        btn.add_css_class("hsr-clip-row")
        btn._clip_id = entry.get("id")
        if btn._clip_id == self._clip_selected_id:
            btn.add_css_class("selected")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        thumb_wrap = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        thumb_wrap.add_css_class("hsr-clip-thumb")

        if entry.get("kind") == "image" and entry.get("blob"):
            blob_path = os.path.join(CLIP_DATA_DIR, entry["blob"])
            tex = self._load_texture(blob_path) if os.path.isfile(blob_path) else None
            if tex is not None:
                pic = Gtk.Picture()
                pic.set_paintable(tex)
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_can_shrink(True)
                pic.set_size_request(38, 38)
                thumb_wrap.append(pic)
            else:
                thumb_wrap.append(self._sidebar_icon("doc.svg", 20))
        else:
            thumb_wrap.append(self._sidebar_icon("doc.svg", 20))

        txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                      valign=Gtk.Align.CENTER, hexpand=True)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        title = Gtk.Label(label=entry.get("preview") or "Clipboard Entry",
                          xalign=0, hexpand=True)
        title.add_css_class("hsr-clip-row-title")
        title.set_ellipsize(Pango.EllipsizeMode.END)
        top.append(title)
        if entry.get("pinned"):
            pb = Gtk.Label(label="★", xalign=1)
            pb.add_css_class("hsr-clip-pin-badge")
            top.append(pb)

        rel = self._fmt_rel_time(entry.get("timestamp", 0))
        sz = _fmt_bytes_plain(entry.get("size", 0))
        meta = Gtk.Label(label=f"{rel} · {sz}", xalign=0)
        meta.add_css_class("hsr-clip-row-meta")
        meta.set_ellipsize(Pango.EllipsizeMode.END)

        txt.append(top)
        txt.append(meta)
        row.append(thumb_wrap)
        row.append(txt)
        btn.set_child(row)

        def on_click(_b):
            self._select_clip_entry(entry.get("id"))
        btn.connect("clicked", on_click)

        dbl = Gtk.GestureClick()
        dbl.set_button(1)
        def on_dbl(_g, n_press, _x, _y):
            if n_press == 2:
                self._select_clip_entry(entry.get("id"))
                self._activate_selected_clip(close=True)
        dbl.connect("pressed", on_dbl)
        btn.add_controller(dbl)
        return btn

    def _refresh_clipboard_view(self):
        if self._clip_list_box is None:
            return
        all_items = self._sorted_clip_items()
        q = self._clip_query
        if q:
            filtered = [
                it for it in all_items
                if q in (it.get("preview") or "").lower()
                or q in (it.get("text") or "").lower()
                or q in (it.get("fmt") or "").lower()
                or q in (it.get("kind") or "").lower()
            ]
        else:
            filtered = all_items

        self._clip_entries = filtered
        ids = [it.get("id") for it in filtered]
        if self._clip_selected_id not in ids:
            self._clip_selected_id = ids[0] if ids else None

        while child := self._clip_list_box.get_first_child():
            self._clip_list_box.remove(child)
        self._clip_row_btns = []

        for it in filtered:
            btn = self._make_clip_row(it)
            self._clip_list_box.append(btn)
            self._clip_row_btns.append(btn)

        if not filtered:
            empty = Gtk.Label(
                label="No matching entries" if q else "No clipboard entries yet",
                halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True,
            )
            empty.add_css_class("hsr-clip-empty")
            self._clip_list_box.append(empty)

        self._render_clip_preview()

    def _select_clip_entry(self, entry_id: str | None, scroll_into_view: bool = False):
        self._clip_selected_id = entry_id
        for btn in self._clip_row_btns:
            if btn._clip_id == entry_id:
                btn.add_css_class("selected")
                if scroll_into_view and self._clip_list_scroll is not None and self._clip_list_box is not None:
                    ok, bounds = btn.compute_bounds(self._clip_list_box)
                    if ok:
                        top = bounds.get_y()
                        bottom = top + bounds.get_height()
                        vadj = self._clip_list_scroll.get_vadjustment()
                        val = vadj.get_value()
                        page = vadj.get_page_size()
                        if top - 6 < val:
                            vadj.set_value(max(0.0, top - 6))
                        elif bottom + 6 > val + page:
                            vadj.set_value(max(0.0, min(vadj.get_upper() - page, bottom + 6 - page)))
            else:
                btn.remove_css_class("selected")
        self._render_clip_preview()

    def _render_clip_preview(self):
        if self._clip_prev_body is None:
            return
        while child := self._clip_prev_body.get_first_child():
            self._clip_prev_body.remove(child)

        entry = self._selected_clip_item()
        has_entry = entry is not None
        for b in (self._clip_copy_btn, self._clip_pin_btn, self._clip_del_btn):
            if b is not None:
                b.set_sensitive(has_entry)

        if not has_entry:
            self._clip_prev_title.set_label("Clipboard Preview")
            self._clip_prev_meta.set_label("Copy text or images to see them here")
            if self._clip_pin_btn is not None:
                self._clip_pin_btn.remove_css_class("active")
            lbl = Gtk.Label(
                label="Clipboard History Empty",
                halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                hexpand=True, vexpand=True,
            )
            lbl.add_css_class("hsr-clip-empty")
            self._clip_prev_body.append(lbl)
            return

        rel = self._fmt_rel_time(entry.get("timestamp", 0))
        sz = _fmt_bytes_plain(entry.get("size", 0))
        if self._clip_pin_btn is not None:
            if entry.get("pinned"):
                self._clip_pin_btn.add_css_class("active")
            else:
                self._clip_pin_btn.remove_css_class("active")

        if entry.get("kind") == "image":
            self._clip_prev_title.set_label("Image Clipboard Entry")
            dims = f"{entry.get('width', 0)}×{entry.get('height', 0)}"
            fmt = entry.get("fmt", "PNG")
            self._clip_prev_meta.set_label(f"{rel} · {sz} · {fmt} · {dims}")

            blob_path = os.path.join(CLIP_DATA_DIR, entry.get("blob") or "")
            tex = self._load_texture(blob_path) if os.path.isfile(blob_path) else None
            if tex is not None:
                pic = Gtk.Picture()
                pic.set_paintable(tex)
                pic.set_content_fit(Gtk.ContentFit.CONTAIN)
                pic.set_can_shrink(True)
                pic.set_hexpand(True)
                pic.set_vexpand(True)
                self._clip_prev_body.append(pic)
            else:
                lbl = Gtk.Label(label="Image file unavailable", hexpand=True, vexpand=True)
                lbl.add_css_class("hsr-clip-empty")
                self._clip_prev_body.append(lbl)
        else:
            self._clip_prev_title.set_label("Text Clipboard Entry")
            lines = entry.get("lines", 1)
            self._clip_prev_meta.set_label(
                f"{rel} · {sz} · TXT · {lines} line{'s' if lines != 1 else ''}"
            )
            scroll = Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                hexpand=True, vexpand=True,
            )
            tv = Gtk.TextView(editable=False, cursor_visible=False,
                              wrap_mode=Gtk.WrapMode.WORD_CHAR)
            tv.add_css_class("hsr-clip-textview")
            tv.get_buffer().set_text(entry.get("text") or "")
            scroll.set_child(tv)
            self._clip_prev_body.append(scroll)

    def _activate_selected_clip(self, close: bool = True):
        entry = self._selected_clip_item()
        if entry is None or not shutil.which("wl-copy"):
            return
        env = clean_child_env()
        try:
            if entry.get("kind") == "image" and entry.get("blob"):
                blob_path = os.path.join(CLIP_DATA_DIR, entry["blob"])
                with open(blob_path, "rb") as bf:
                    subprocess.Popen(
                        ["wl-copy", "--type", "image/png"],
                        stdin=bf, env=env, start_new_session=True,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
            else:
                data = (entry.get("text") or "").encode("utf-8")
                p = subprocess.Popen(
                    ["wl-copy", "--type", "text/plain;charset=utf-8"],
                    stdin=subprocess.PIPE, env=env, start_new_session=True,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                if p.stdin:
                    p.stdin.write(data)
                    p.stdin.close()
        except Exception as e:
            print(f"[hsr-launcher] wl-copy failed: {e}")
        if close:
            self._quit()
        elif self._clip_prev_meta is not None:
            cur = self._clip_prev_meta.get_label()
            if not cur.startswith("Copied · "):
                self._clip_prev_meta.set_label(f"Copied · {cur}")

    def _toggle_pin_selected_clip(self):
        entry = self._selected_clip_item()
        if entry is None:
            return
        eid = entry.get("id")
        os.makedirs(CLIP_DATA_DIR, exist_ok=True)
        with open(CLIP_LOCK_PATH, "w") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            items = load_clipboard_history()
            for it in items:
                if it.get("id") == eid:
                    it["pinned"] = not it.get("pinned", False)
                    break
            save_clipboard_history(items)
        self._refresh_clipboard_view()

    def _delete_selected_clip(self):
        entry = self._selected_clip_item()
        if entry is None:
            return
        eid = entry.get("id")
        os.makedirs(CLIP_DATA_DIR, exist_ok=True)
        with open(CLIP_LOCK_PATH, "w") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            items = load_clipboard_history()
            kept = []
            for it in items:
                if it.get("id") == eid:
                    b = it.get("blob")
                    if b:
                        try:
                            os.remove(os.path.join(CLIP_DATA_DIR, b))
                        except OSError:
                            pass
                else:
                    kept.append(it)
            save_clipboard_history(kept)
        self._refresh_clipboard_view()

    def _clear_clip_history(self):
        os.makedirs(CLIP_DATA_DIR, exist_ok=True)
        with open(CLIP_LOCK_PATH, "w") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            items = load_clipboard_history()
            kept = []
            for it in items:
                if it.get("pinned"):
                    kept.append(it)
                elif it.get("blob"):
                    try:
                        os.remove(os.path.join(CLIP_DATA_DIR, it["blob"]))
                    except OSError:
                        pass
            save_clipboard_history(kept)
        self._refresh_clipboard_view()

    def _navigate_clipboard(self, direction: str) -> bool:
        if not self._clip_entries:
            return False
        if direction not in ("up", "down"):
            return False
        ids = [it.get("id") for it in self._clip_entries]
        if self._clip_selected_id in ids:
            idx = ids.index(self._clip_selected_id)
            nxt = (idx - 1) % len(ids) if direction == "up" else (idx + 1) % len(ids)
        else:
            nxt = 0 if direction == "down" else len(ids) - 1
        focus = self.get_focus()
        self._select_clip_entry(ids[nxt], scroll_into_view=True)
        if focus in self._clip_row_btns and 0 <= nxt < len(self._clip_row_btns):
            self._clip_row_btns[nxt].grab_focus()
        return True

    def _handle_clipboard_key(self, keyval: int, state) -> bool:
        if (state & Gdk.ModifierType.CONTROL_MASK) and keyval in (Gdk.KEY_p, Gdk.KEY_P):
            self._toggle_pin_selected_clip()
            return True
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            focus = self.get_focus()
            in_filter = self._clip_entry_widget is not None and focus is not None and (
                focus is self._clip_entry_widget or focus.is_ancestor(self._clip_entry_widget)
            )
            if not in_filter:
                self._delete_selected_clip()
                return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            focus = self.get_focus()
            if focus is None or not isinstance(focus, Gtk.Button) or focus in self._clip_row_btns:
                self._activate_selected_clip(close=True)
                return True
        return False

    def _on_side_toggled(self, btn, value: str):
        if btn.get_active():
            self._cfg["launcher"]["side"] = value
            save_settings(self._cfg)
            self._apply_side_anchors()
            self._apply_side_layout()

    def _set_wallpaper_pick_mode(self, active: bool):
        """Drop launcher below normal windows and pass through outside clicks while FileDialog is open."""
        self._picking_bg = active
        if active:
            Gtk4LayerShell.set_layer(self, Gtk4LayerShell.Layer.BOTTOM)
            Gtk4LayerShell.set_keyboard_mode(self, Gtk4LayerShell.KeyboardMode.ON_DEMAND)
        else:
            Gtk4LayerShell.set_layer(self, Gtk4LayerShell.Layer.OVERLAY)
            Gtk4LayerShell.set_keyboard_mode(self, Gtk4LayerShell.KeyboardMode.EXCLUSIVE)

        surf = self.get_surface()
        if surf is None:
            return
        if active and hasattr(self, "_panel_slot") and hasattr(self, "_stage"):
            ok, bounds = self._panel_slot.compute_bounds(self._stage)
            if ok and bounds.get_width() > 0 and bounds.get_height() > 0:
                rect = cairo.RectangleInt(
                    int(bounds.get_x()),
                    int(bounds.get_y()),
                    int(math.ceil(bounds.get_width())),
                    int(math.ceil(bounds.get_height())),
                )
                surf.set_input_region(cairo.Region(rect))
                return
            surf.set_input_region(cairo.Region())
        else:
            surf.set_input_region(None)

    def _on_pick_bg(self, btn):
        dialog = Gtk.FileDialog.new()
        dialog.set_title("Choose wallpaper")
        f = Gtk.FileFilter()
        f.set_name("Images")
        f.add_mime_type("image/png")
        f.add_mime_type("image/jpeg")
        f.add_mime_type("image/webp")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(f)
        dialog.set_filters(filters)

        self._bg_dialog = dialog
        self._set_wallpaper_pick_mode(True)
        dialog.open(None, None, self._on_bg_chosen)

    def _on_bg_chosen(self, dialog, result):
        self._bg_dialog = None
        self._set_wallpaper_pick_mode(False)
        try:
            file = dialog.open_finish(result)
        except GLib.Error as e:
            if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                print(f"[hsr-launcher] wallpaper picker error: {e.message}")
            return
        except Exception as e:
            print(f"[hsr-launcher] wallpaper picker error: {e}")
            return

        if file is not None:
            path = file.get_path()
            if path:
                self._unhide_wallpaper(path)
                imported = _import_wallpaper_file(path)
                self._unhide_wallpaper(imported)
                self._on_select_wallpaper(None, imported)
                self._rebuild_wall_thumbs()

    def _get_hidden_wallpapers(self) -> list[str]:
        raw = self._cfg.get("launcher", "hidden_wallpapers", fallback="[]")
        try:
            items = json.loads(raw)
            if isinstance(items, list):
                return [p for p in items if isinstance(p, str)]
        except Exception:
            pass
        return []

    def _save_hidden_wallpapers(self, paths: list[str]):
        self._cfg["launcher"]["hidden_wallpapers"] = json.dumps(paths)
        save_settings(self._cfg)

    def _unhide_wallpaper(self, path: str):
        abs_p = os.path.abspath(path)
        hidden = self._get_hidden_wallpapers()
        filtered = [p for p in hidden if os.path.abspath(p) != abs_p]
        if len(filtered) != len(hidden):
            self._save_hidden_wallpapers(filtered)

    def _rebuild_wall_thumbs(self):
        flow = getattr(self, "_wall_thumb_flow", None)
        if flow is None:
            return
        while child := flow.get_first_child():
            flow.remove(child)
        self._wall_thumb_btns = []

        current_bg = self._cfg.get("launcher", "bg_path", fallback="")
        wallpapers = find_local_wallpapers(set(self._get_hidden_wallpapers()))
        flow.set_visible(bool(wallpapers))
        for wp in wallpapers:
            item = Gtk.Overlay()
            item.add_css_class("hsr-wall-item")

            tbtn = Gtk.Button()
            tbtn.add_css_class("hsr-wall-thumb")
            if wp == current_bg:
                tbtn.add_css_class("selected")
            tbtn.set_tooltip_text(os.path.basename(wp))
            pic = Gtk.Picture()
            tex = self._load_texture(wp)
            if tex is not None:
                pic.set_paintable(tex)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_can_shrink(True)
            pic.set_size_request(62, 40)
            tbtn.set_child(pic)
            tbtn.connect("clicked", self._on_select_wallpaper, wp)
            item.set_child(tbtn)

            if not _is_builtin_wallpaper(wp):
                rm_btn = Gtk.Button(
                    label="×",
                    halign=Gtk.Align.END,
                    valign=Gtk.Align.START,
                )
                rm_btn.add_css_class("hsr-wall-remove")
                rm_btn.set_tooltip_text("Remove wallpaper from launcher")
                rm_btn.connect("clicked", lambda _b, p=wp: self._remove_wallpaper(p))
                item.add_overlay(rm_btn)

            self._wall_thumb_btns.append((tbtn, wp))
            flow.append(item)

    def _sync_wall_controls(self, active_path: str):
        for tbtn, wp in getattr(self, "_wall_thumb_btns", []):
            if wp == active_path:
                tbtn.add_css_class("selected")
            else:
                tbtn.remove_css_class("selected")
        if hasattr(self, "_remove_bg_btn") and self._remove_bg_btn is not None:
            removable = bool(active_path and not _is_builtin_wallpaper(active_path))
            self._remove_bg_btn.set_sensitive(removable)

    def _remove_wallpaper(self, path: str):
        """Delete an imported copy or hide an external wallpaper from the launcher."""
        if not path or _is_builtin_wallpaper(path):
            return
        abs_p = os.path.abspath(path)
        if _is_imported_wallpaper(path):
            try:
                if os.path.isfile(path):
                    os.remove(path)
            except OSError:
                pass
        else:
            hidden = self._get_hidden_wallpapers()
            if abs_p not in {os.path.abspath(p) for p in hidden}:
                hidden.append(abs_p)
                self._save_hidden_wallpapers(hidden)

        current_bg = self._cfg.get("launcher", "bg_path", fallback="")
        if current_bg and os.path.abspath(current_bg) == abs_p:
            self._on_clear_bg(None)
        else:
            self._sync_wall_controls(current_bg)
        self._rebuild_wall_thumbs()

    def _on_select_wallpaper(self, btn, path: str):
        self._cfg["launcher"]["bg_path"] = path
        save_settings(self._cfg)
        if hasattr(self, "_bg_path_lbl"):
            self._bg_path_lbl.set_label(os.path.basename(path))
        self._sync_wall_controls(path)
        self._apply_background()

    def _on_clear_bg(self, btn):
        self._cfg["launcher"]["bg_path"] = ""
        save_settings(self._cfg)
        if hasattr(self, "_bg_path_lbl"):
            self._bg_path_lbl.set_label("None (default)")
        self._sync_wall_controls("")
        self._apply_background()

    def _on_opacity_changed(self, scale):
        self._cfg["launcher"]["bg_opacity"] = f"{scale.get_value():.2f}"
        save_settings(self._cfg)
        self._apply_background()

    def _on_font_size_changed(self, scale):
        size = int(round(scale.get_value()))
        self._cfg["launcher"]["font_size"] = str(size)
        save_settings(self._cfg)
        if hasattr(self, "_font_val_lbl"):
            self._font_val_lbl.set_label(f"{size} px")
        self._update_dynamic_css()


# ─── Entry point ──────────────────────────────────────────────────────────────

def main():
    is_daemon = "--daemon" in sys.argv
    app = Gtk.Application(
        application_id="dev.mirrormira.hsr-launcher",
        flags=Gio.ApplicationFlags.FLAGS_NONE,
    )
    state = {"win": None, "held": False, "skip_initial": is_daemon}

    def ensure_win(a):
        if state["win"] is None:
            state["win"] = HSRLauncher(a)
        return state["win"]

    def on_startup(a):
        if not state["held"]:
            a.hold()
            state["held"] = True
        if is_daemon:
            ensure_win(a)

    def on_activate(a):
        if state["skip_initial"]:
            state["skip_initial"] = False
            return
        win = ensure_win(a)
        if win.get_visible() and not win._closing:
            win._quit()
        else:
            win.open_animated()

    def on_shutdown(a):
        if state["win"] is not None:
            state["win"]._stop_clipboard_watch()

    app.connect("startup", on_startup)
    app.connect("activate", on_activate)
    app.connect("shutdown", on_shutdown)
    GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])
    GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (app.quit(), False)[1])

    app.run(None)


if __name__ == "__main__":
    main()
