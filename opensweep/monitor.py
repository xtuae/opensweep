"""
Background care: low-space notifications and optional automatic cleaning.

* Notifies when the system drive is low on space or the Trash grows past a limit.
* If the user turns it on, frees space automatically when the drive is nearly full:
  first the safe junk categories (caches, logs, temp files), then, only if that
  separate opt-in is also on, the Trash.
* Everything is off by default. Notifications are rate-limited.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import core

GB = 1024 ** 3

DEFAULTS = {
    "monitor_enabled": False,     # run checks in the background
    "start_at_login": False,      # also run the checks after a restart
    "low_disk_percent": 10,       # notify when free space falls below this %
    "low_disk_gb": 10,            # ...or below this many GB
    "trash_limit_gb": 5,          # notify when the Trash is bigger than this
    "auto_clean_junk": False,     # when nearly full, clean caches/logs/temp
    "auto_empty_trash": False,    # when still nearly full, also empty the Trash (permanent)
    "critical_percent": 5,        # "nearly full" threshold
    "check_minutes": 30,
}
LIMITS = {
    "low_disk_percent": (1, 50), "low_disk_gb": (1, 500), "trash_limit_gb": (1, 500),
    "critical_percent": (1, 25), "check_minutes": (5, 1440),
}
NOTIFY_EVERY = {"low": 6 * 3600, "critical": 3600, "trash": 24 * 3600}
LOGIN_ID = "com.xtremetechnologies.opensweep.monitor"
_lock = threading.Lock()


# --------------------------------------------------------------------------- #
# Settings & state (JSON files in the app's config folder)
# --------------------------------------------------------------------------- #

def config_dir() -> Path:
    if core.OS == "windows":
        base = core.env_path("APPDATA", core.HOME / "AppData" / "Roaming")
    elif core.OS == "mac":
        base = core.HOME / "Library" / "Application Support"
    else:
        base = core.env_path("XDG_CONFIG_HOME", core.HOME / ".config")
    d = base / core.APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(name: str) -> dict:
    try:
        return json.loads((config_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(name: str, data: dict) -> None:
    p = config_dir() / name
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def load_settings() -> dict:
    s = dict(DEFAULTS)
    for k, v in _read("settings.json").items():
        if k in DEFAULTS and type(v) is type(DEFAULTS[k]):
            s[k] = v
    return s


def validate(update: dict) -> dict:
    """Return a clean settings dict, or raise ValueError for bad input."""
    s = load_settings()
    for k, v in update.items():
        if k not in DEFAULTS:
            raise ValueError(f"Unknown setting: {k}")
        want = type(DEFAULTS[k])
        if want is bool:
            if not isinstance(v, bool):
                raise ValueError(f"{k} must be true or false")
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError(f"{k} must be a number")
            lo, hi = LIMITS[k]
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be between {lo} and {hi}")
            v = int(v)
        s[k] = v
    if s["critical_percent"] >= s["low_disk_percent"]:
        raise ValueError("The auto-clean threshold must be lower than the warning threshold")
    if s["auto_empty_trash"] and not s["auto_clean_junk"]:
        raise ValueError("Turn on automatic junk cleaning before automatic Trash emptying")
    return s


def save_settings(update: dict) -> dict:
    s = validate(update)
    with _lock:
        _write("settings.json", s)
    try:
        set_login_item(s["monitor_enabled"] and s["start_at_login"])
    except Exception as e:  # login item problems shouldn't lose the settings
        add_event("error", f"Couldn't update start-at-login: {e}")
    return s


def load_state() -> dict:
    st = _read("monitor-state.json")
    st.setdefault("last_notified", {})
    st.setdefault("events", [])
    return st


def add_event(kind: str, message: str, state: dict | None = None) -> None:
    own = state is None
    st = load_state() if own else state
    st["events"] = ([{"time": time.time(), "kind": kind, "message": message}] + st["events"])[:30]
    if own:
        _write("monitor-state.json", st)


# --------------------------------------------------------------------------- #
# Measuring
# --------------------------------------------------------------------------- #

def system_drive() -> str:
    if core.OS == "windows":
        return os.environ.get("SystemDrive", "C:") + "\\"
    if core.OS == "mac" and os.path.isdir("/System/Volumes/Data"):
        return "/System/Volumes/Data"
    return "/"


def disk() -> dict:
    du = shutil.disk_usage(system_drive())
    return {"total": du.total, "free": du.free, "used": du.used}


def trash_size() -> int | None:
    """Bytes in the Trash / Recycle Bin, or None if it can't be read (e.g. no Full Disk Access)."""
    try:
        if core.OS == "windows":
            return core._win_recycle_bin_info()[0]
        root = core.HOME / ".Trash" if core.OS == "mac" else core._linux_trash_dir() / "files"
        if not root.exists():
            return 0
        os.listdir(root)  # raises PermissionError without access
        return core.tree_size(str(root))[0]
    except (PermissionError, OSError):
        return None


def status() -> dict:
    s, d, t = load_settings(), disk(), trash_size()
    free_pct = 100 * d["free"] / d["total"] if d["total"] else 100
    return {"settings": s, "disk": d, "free_percent": round(free_pct, 1), "trash": t,
            "level": level(d, s), "events": load_state()["events"][:15], "login_item": login_item_installed()}


def level(d: dict, s: dict) -> str:
    free_pct = 100 * d["free"] / d["total"] if d["total"] else 100
    if free_pct < s["critical_percent"]:
        return "critical"
    if free_pct < s["low_disk_percent"] or d["free"] < s["low_disk_gb"] * GB:
        return "low"
    return "ok"


# --------------------------------------------------------------------------- #
# Notifications
# --------------------------------------------------------------------------- #

def notify(title: str, body: str) -> bool:
    try:
        if core.OS == "mac":
            esc = lambda x: x.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e", f'display notification "{esc(body)}" with title "{esc(title)}"'],
                           capture_output=True, timeout=15)
            return True
        if core.OS == "windows":
            # Text is passed via environment variables, never pasted into the script.
            ps = (
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
                "$t=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                "$x=$t.GetElementsByTagName('text');"
                "$x.Item(0).AppendChild($t.CreateTextNode($env:OS_TITLE)) > $null;"
                "$x.Item(1).AppendChild($t.CreateTextNode($env:OS_BODY)) > $null;"
                "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
                "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe')"
                ".Show([Windows.UI.Notifications.ToastNotification]::new($t))"
            )
            env = dict(os.environ, OS_TITLE=title, OS_BODY=body)
            subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                           capture_output=True, timeout=30, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", "-a", core.APP_NAME, title, body], capture_output=True, timeout=15)
            return True
    except Exception:
        pass
    return False


def _gb(b: int) -> str:
    return f"{b / GB:.1f} GB"


# --------------------------------------------------------------------------- #
# The check
# --------------------------------------------------------------------------- #

def auto_clean(include_trash: bool, scan=None, clean=None) -> int:
    """Clean the default (safe) junk categories, optionally the Trash. Returns bytes freed."""
    scan = scan or core.scan_junk
    clean = clean or core.clean_junk
    sel = {}
    for c in scan():
        if c["id"] == "trash":
            if include_trash and c["items"]:
                sel["trash"] = [i["path"] for i in c["items"]]
        elif c["default"] and c["items"]:
            sel[c["id"]] = [i["path"] for i in c["items"]]
    if not sel:
        return 0
    return clean(sel)["freed"]


def check_once(now: float | None = None, measure_disk=None, measure_trash=None, notifier=None,
               cleaner=None, settings: dict | None = None) -> dict:
    """Run one check. All side-effect functions are injectable for testing."""
    now = now or time.time()
    s = settings or load_settings()
    measure_disk = measure_disk or disk
    measure_trash = measure_trash or trash_size
    notifier = notifier or notify
    cleaner = cleaner or auto_clean
    st = load_state()
    done = []

    def due(kind):
        return now - st["last_notified"].get(kind, 0) >= NOTIFY_EVERY[kind]

    def send(kind, title, body):
        notifier(title, body)
        st["last_notified"][kind] = now
        add_event(kind, body, st)
        done.append(kind)

    d = measure_disk()
    lvl = level(d, s)

    if lvl == "critical" and s["auto_clean_junk"]:
        freed = cleaner(False)
        d = measure_disk()
        if level(d, s) == "critical" and s["auto_empty_trash"]:
            freed += cleaner(True)
            d = measure_disk()
        lvl = level(d, s)
        if freed:
            send("critical", "OpenSweep freed space automatically",
                 f"Your disk was nearly full. Cleaned {_gb(freed)} of junk; {_gb(d['free'])} is free now.")
        elif due("critical"):
            send("critical", "Your disk is nearly full",
                 f"Only {_gb(d['free'])} left and there was no junk to clean. Open OpenSweep's Large files or Space lens.")
    elif lvl == "critical" and due("critical"):
        send("critical", "Your disk is nearly full", f"Only {_gb(d['free'])} left. Open OpenSweep to free some space.")
    elif lvl == "low" and due("low"):
        send("low", "Your disk is running low", f"{_gb(d['free'])} free. A Smart Scan in OpenSweep can free some space.")

    t = measure_trash()
    if t is not None and t > s["trash_limit_gb"] * GB and due("trash"):
        send("trash", "Your Trash is getting big", f"The Trash holds {_gb(t)}. Empty it to get that space back.")

    st["last_check"] = now
    _write("monitor-state.json", st)
    return {"level": lvl, "actions": done, "free": d["free"], "trash": t}


def run_forever(stop: threading.Event | None = None) -> None:
    """Loop used by `--monitor` and by the app while it is open."""
    stop = stop or threading.Event()
    while not stop.is_set():
        s = load_settings()
        if s["monitor_enabled"]:
            try:
                check_once(settings=s)
            except Exception as e:
                add_event("error", f"Check failed: {e}")
        stop.wait(s["check_minutes"] * 60 if s["monitor_enabled"] else 300)


# --------------------------------------------------------------------------- #
# Start at login
# --------------------------------------------------------------------------- #

def _command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--monitor"]
    py = sys.executable
    if core.OS == "windows":
        w = Path(py).with_name("pythonw.exe")
        py = str(w) if w.exists() else py
    return [py, str(Path(__file__).resolve().parents[1] / "run.py"), "--monitor"]


def _login_path() -> Path:
    if core.OS == "mac":
        return core.HOME / "Library" / "LaunchAgents" / f"{LOGIN_ID}.plist"
    return core.env_path("XDG_CONFIG_HOME", core.HOME / ".config") / "autostart" / "opensweep-monitor.desktop"


def login_item_installed() -> bool:
    if core.OS == "windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, "OpenSweep Monitor")
            return True
        except OSError:
            return False
    return _login_path().exists()


def set_login_item(on: bool) -> None:
    cmd = _command()
    if core.OS == "mac":
        import plistlib
        p = _login_path()
        if on:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "wb") as f:
                plistlib.dump({"Label": LOGIN_ID, "ProgramArguments": cmd, "RunAtLoad": True,
                               "ProcessType": "Background", "LowPriorityIO": True}, f)
        elif p.exists():
            core.run(["launchctl", "unload", str(p)])
            p.unlink()
    elif core.OS == "windows":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "OpenSweep Monitor", 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
            else:
                try:
                    winreg.DeleteValue(k, "OpenSweep Monitor")
                except OSError:
                    pass
    else:
        p = _login_path()
        if on:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("[Desktop Entry]\nType=Application\nName=OpenSweep Monitor\n"
                         f"Exec={' '.join(_q(c) for c in cmd)}\nX-GNOME-Autostart-enabled=true\nNoDisplay=true\n")
        elif p.exists():
            p.unlink()


def _q(s: str) -> str:
    return '"' + s.replace('"', '\\"') + '"' if any(c in s for c in ' "\'') else s
