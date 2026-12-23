"""
Background care: low-space notifications and optional automatic cleaning.

* Notifies when a drive is low on space or the Trash grows past a limit.
  This is on by default and keeps running after a restart (a small background
  process started at login), so the user hears about it even with the app closed.
* If the user turns it on, frees space automatically when the system drive is
  nearly full: first the safe junk categories (caches, logs, temp files), then,
  only if that separate opt-in is also on, the Trash. Cleaning is off by default.
* Notifications are rate-limited. Only one monitor runs at a time (file lock).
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
    "monitor_enabled": True,      # notify about low space (notifications only)
    "start_at_login": True,       # keep watching with the app closed and after a restart
    "watch_all_drives": True,     # also watch other internal/external drives, not just the system one
    "low_disk_percent": 10,       # notify when free space falls below this %
    "low_disk_gb": 10,            # ...or below this many GB
    "trash_limit_gb": 5,          # notify when the Trash is bigger than this
    "auto_clean_junk": False,     # when nearly full, clean caches/logs/temp
    "auto_empty_trash": False,    # when still nearly full, also empty the Trash (permanent)
    "critical_percent": 5,        # "nearly full" threshold
    "check_minutes": 30,
    "auto_update": True,          # download and install new versions from GitHub Releases
    "menubar_icon": True,         # quick-view icon in the menu bar (macOS) / system tray
    "update_notify": True,        # notification when a new version of OpenSweep is out
    "memory_guard": True,         # warn before memory runs out (and when there's no disk left for swap)
}
LIMITS = {
    "low_disk_percent": (1, 50), "low_disk_gb": (1, 500), "trash_limit_gb": (1, 500),
    "critical_percent": (1, 25), "check_minutes": (5, 1440),
}
NOTIFY_EVERY = {"freed": 6 * 3600, "trash": 24 * 3600}
REMIND_EVERY = 24 * 3600        # an unchanged disk problem is repeated once a day, not every check
PERCENT_CAP = 500 * GB          # "% free" limits stop growing beyond this size (5% of 4 TB isn't "nearly full")
RANK = {"ok": 0, "low": 1, "critical": 2}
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
    if wants_background(s):
        _release()
        ensure_running()
    return s


def load_state() -> dict:
    st = _read("monitor-state.json")
    st.setdefault("last_notified", {})
    st.setdefault("events", [])
    st.setdefault("alerts", {})      # disk problems already reported, per drive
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


def _other_mounts() -> list[tuple[str, str]]:
    """(path, name) of other writable local drives: internal and external disks, not network shares."""
    out = []
    if core.OS == "windows":
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            mask = k32.GetLogicalDrives()
            sysd = os.environ.get("SystemDrive", "C:").upper()
            for i in range(26):
                if mask >> i & 1:
                    letter = f"{chr(65 + i)}:"
                    # 3 = DRIVE_FIXED (internal or external hard disk / SSD); skips USB sticks, CDs, network
                    if letter != sysd and k32.GetDriveTypeW(letter + "\\") == 3:
                        out.append((letter + "\\", letter))
        except Exception:
            pass
    elif core.OS == "mac":
        try:
            r = subprocess.run(["mount"], capture_output=True, text=True, timeout=10).stdout
        except Exception:
            return out
        for line in r.splitlines():
            if " on /Volumes/" not in line or "(" not in line:
                continue
            path = line.split(" on ", 1)[1].rsplit(" (", 1)[0]
            flags = line.rsplit(" (", 1)[1]
            if "local" in flags and "read-only" not in flags and "nobrowse" not in flags:
                out.append((path, os.path.basename(path)))
    else:
        try:
            for line in Path("/proc/mounts").read_text().splitlines():
                dev, path, fs, opts = line.split()[:4]
                if dev.startswith("/dev/") and path.startswith(("/media/", "/mnt/", "/run/media/", "/home")) \
                        and "ro" not in opts.split(",") and fs not in ("squashfs", "iso9660"):
                    out.append((path.replace("\\040", " "), os.path.basename(path) or path))
        except OSError:
            pass
    return out


def system_name() -> str:
    if core.OS == "windows":
        return os.environ.get("SystemDrive", "C:")
    if core.OS == "mac":
        # /Volumes holds a link to "/" named after the startup disk (usually "Macintosh HD")
        try:
            for e in os.scandir("/Volumes"):
                if e.is_symlink() and os.path.realpath(e.path) == "/":
                    return e.name
        except OSError:
            pass
        return "Macintosh HD"
    return "Your system disk"


def drives(all_drives: bool = True) -> list[dict]:
    """System drive first, then (optionally) other drives. Drives smaller than 8 GB (installers, sticks) are skipped."""
    d = dict(disk(), path=system_drive(), name=system_name(), system=True)
    res, seen = [d], {(d["total"], d["free"])}
    for path, name in (_other_mounts() if all_drives else []):
        try:
            du = shutil.disk_usage(path)
        except OSError:
            continue
        if du.total < 8 * GB or (du.total, du.free) in seen:  # same APFS container shows up twice
            continue
        seen.add((du.total, du.free))
        res.append({"path": path, "name": name, "total": du.total, "free": du.free, "used": du.used, "system": False})
    return res


def trash_size(limit: float | None = None) -> int | None:
    """Bytes in the Trash / Recycle Bin, or None if it can't be read (e.g. no Full Disk Access)
    or measuring takes longer than `limit` seconds."""
    end = time.time() + limit if limit else None
    try:
        if core.OS == "windows":
            return core._win_recycle_bin_info()[0]
        root = core.HOME / ".Trash" if core.OS == "mac" else core._linux_trash_dir() / "files"
        if not root.exists():
            return 0
        os.listdir(root)  # raises PermissionError without access
        return core.tree_size(str(root), (lambda: time.time() > end) if end else None)[0]
    except (OSError, core.Cancelled):
        return None


def status() -> dict:
    s, t = load_settings(), trash_size()
    ds = drives(s["watch_all_drives"])
    for x in ds:
        x["level"] = level(x, s)
        x["free_percent"] = round(100 * x["free"] / x["total"], 1) if x["total"] else 100
    d = ds[0]
    return {"settings": s, "disk": {k: d[k] for k in ("total", "free", "used")}, "free_percent": d["free_percent"],
            "drives": ds, "trash": t, "level": d["level"], "events": load_state()["events"][:15],
            "login_item": login_item_installed(), "background": is_running()}


def low_limit(d: dict, s: dict) -> float:
    """Free bytes below which a drive counts as low."""
    return max(min(d["total"], PERCENT_CAP) * s["low_disk_percent"] / 100, s["low_disk_gb"] * GB)


def level(d: dict, s: dict) -> str:
    if not d["total"]:
        return "ok"
    if d["free"] < min(d["total"], PERCENT_CAP) * s["critical_percent"] / 100:
        return "critical"
    return "low" if d["free"] < low_limit(d, s) else "ok"


def disk_alert_due(alerts: dict, key: str, d: dict, s: dict, now: float) -> bool:
    """One alert per problem: when a drive becomes low, when it gets worse (a higher level,
    or half the space that was left), and one reminder a day while it lasts. A drive hovering
    around a limit doesn't alert again until it has clearly recovered."""
    lvl, prev = level(d, s), alerts.get(key)
    if lvl == "ok":
        if prev and d["free"] >= 1.2 * low_limit(d, s):
            del alerts[key]
        return False
    return (prev is None or RANK[lvl] > RANK[prev["level"]] or d["free"] < prev["free"] / 2
            or now - prev["time"] >= REMIND_EVERY)


# --------------------------------------------------------------------------- #
# Notifications
# --------------------------------------------------------------------------- #

_mac_delegate = None
last_error = None


def _mac_native_notify(title: str, body: str, page: str = "") -> bool | None:
    """Post a notification as OpenSweep itself (its name and icon, opens OpenSweep when
    clicked). Returns None when that isn't possible here, e.g. when running from source."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        import objc  # noqa: F401
        import UserNotifications as UN
        from Foundation import NSObject
    except ImportError:
        return None
    global _mac_delegate
    try:
        center = UN.UNUserNotificationCenter.currentNotificationCenter()
    except Exception:
        return None
    if _mac_delegate is None:
        class _Delegate(NSObject):
            # Show banners even while OpenSweep is the active app.
            def userNotificationCenter_willPresentNotification_withCompletionHandler_(self, c, n, handler):
                handler(getattr(UN, "UNNotificationPresentationOptionBanner", 1 << 4)
                        | getattr(UN, "UNNotificationPresentationOptionList", 1 << 3)
                        | UN.UNNotificationPresentationOptionSound)
        _mac_delegate = _Delegate.alloc().init()
        center.setDelegate_(_mac_delegate)

    res = {}

    def wait(key, seconds):
        end = time.time() + seconds
        while key not in res and time.time() < end:
            time.sleep(0.05)

    center.requestAuthorizationWithOptions_completionHandler_(
        UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound,
        lambda granted, err: res.update(auth=bool(granted), err=err))
    wait("auth", 60)  # the first time, macOS asks the user to allow notifications
    if not res.get("auth"):
        global last_error
        e = res.get("err")
        last_error = str(e.localizedDescription()) if e is not None else "Notifications are turned off for OpenSweep"
        # Builds without an Apple Developer ID can't use the modern API; the older one
        # still posts as OpenSweep (its name and icon), with no permission prompt.
        return _mac_legacy_notify(title, body, page)
    content = UN.UNMutableNotificationContent.alloc().init()
    content.setTitle_(title)
    content.setBody_(body)
    content.setSound_(UN.UNNotificationSound.defaultSound())
    req = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(f"opensweep-{time.time()}", content, None)
    center.addNotificationRequest_withCompletionHandler_(req, lambda err: res.__setitem__("sent", err is None))
    wait("sent", 10)
    return bool(res.get("sent"))


_legacy_delegate = None


def _mac_legacy_notify(title: str, body: str, page: str = "") -> bool:
    try:
        from Foundation import NSObject, NSUserNotification, NSUserNotificationCenter
        center = NSUserNotificationCenter.defaultUserNotificationCenter()
        if center is None:
            return False
        global _legacy_delegate
        if _legacy_delegate is None:
            class _Clicks(NSObject):
                def userNotificationCenter_shouldPresentNotification_(self, c, n):
                    return True  # show it even while OpenSweep is the active app

                def userNotificationCenter_didActivateNotification_(self, c, n):
                    info = n.userInfo() or {}
                    try:
                        from . import menubar
                        threading.Thread(target=menubar.open_app, args=(str(info.get("page", "")),), daemon=True).start()
                    except Exception:
                        pass
            _legacy_delegate = _Clicks.alloc().init()
            center.setDelegate_(_legacy_delegate)
        n = NSUserNotification.alloc().init()
        n.setTitle_(title)
        n.setInformativeText_(body)
        if page:
            n.setUserInfo_({"page": page})
        n.setSoundName_("NSUserNotificationDefaultSoundName")
        center.deliverNotification_(n)
        return True
    except Exception as e:
        global last_error
        last_error = str(e)
        return False


def request_notification_permission() -> None:
    """Ask once, from the app window, so the macOS prompt names OpenSweep and shows up
    while the user is looking (not later from the background)."""
    if core.OS != "mac" or not getattr(sys, "frozen", False):
        return
    try:
        import UserNotifications as UN
        UN.UNUserNotificationCenter.currentNotificationCenter().requestAuthorizationWithOptions_completionHandler_(
            UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound, lambda g, e: None)
    except Exception:
        pass


def notify(title: str, body: str, page: str = "") -> bool:
    """Show a system notification. On macOS, clicking it opens OpenSweep (at `page`)."""
    try:
        if core.OS == "mac":
            native = _mac_native_notify(title, body, page)
            if native is not None:  # the packaged app: never fall back to a script's icon
                return native
            # Running from source: there's no app bundle to send as, so use AppleScript.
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
    # Only look at what would be cleaned: never walk opt-in folders like Xcode's, which can take hours.
    scan = scan or (lambda: core.scan_junk_within(90, lambda c: c.id == "trash" if include_trash else c.default))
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
               cleaner=None, settings: dict | None = None, measure_others=None) -> dict:
    """Run one check. All side-effect functions are injectable for testing."""
    now = now or time.time()
    s = settings or load_settings()
    measure_disk = measure_disk or disk
    if measure_others is None:
        measure_others = (lambda: drives(True)[1:]) if s["watch_all_drives"] else (lambda: [])
    measure_trash = measure_trash or (lambda: trash_size(limit=30))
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

    def reported(key, drive):
        st["alerts"][key] = {"level": level(drive, s), "free": drive["free"], "time": now}

    d = measure_disk()
    lvl = level(d, s)

    cleaned = announced = False
    if lvl == "critical" and s["auto_clean_junk"]:
        cleaned = True
        freed, emptied = cleaner(False), 0
        d = measure_disk()
        if level(d, s) == "critical" and s["auto_empty_trash"]:
            emptied = cleaner(True)
            d = measure_disk()
        lvl = level(d, s)
        if freed + emptied >= 200 * 1024 ** 2 or emptied:  # only mention a cleanup worth mentioning
            what = f"Cleaned {_gb(freed + emptied)} of junk" + (" and permanently emptied the Trash" if emptied else "")
            body = f"Your disk was nearly full. {what}; {_gb(d['free'])} is free now."
            if emptied or due("freed"):  # emptying the Trash can't be undone, so always say so
                send("freed", "OpenSweep freed space automatically", body)
                announced = True
                if lvl != "ok":
                    reported("system", d)
            else:
                add_event("freed", body, st)
    if not announced and disk_alert_due(st["alerts"], "system", d, s, now):
        if lvl == "critical":
            send("critical", "Your disk is nearly full", f"Only {_gb(d['free'])} left" + (
                " and there was no more junk to clean. Open OpenSweep's Large files or Space lens." if cleaned
                else ". Open OpenSweep to free some space."))
        else:
            send("low", "Your disk is running low", f"{_gb(d['free'])} free. A Smart Scan in OpenSweep can free some space.")
        reported("system", d)

    others = []
    try:
        others = measure_others()
    except Exception:
        pass
    for o in others:  # other drives: alerts only, never cleaned automatically
        if not disk_alert_due(st["alerts"], o["path"], o, s, now):
            continue
        if level(o, s) == "critical":
            send("critical", f"{o['name']} is nearly full", f"Only {_gb(o['free'])} left on {o['name']}.")
        else:
            send("low", f"{o['name']} is running low", f"{_gb(o['free'])} free on {o['name']}.")
        reported(o["path"], o)

    t = measure_trash()
    if t is not None and t > s["trash_limit_gb"] * GB and due("trash"):
        send("trash", "Your Trash is getting big", f"The Trash holds {_gb(t)}. Empty it to get that space back.")

    st["last_check"] = now
    _write("monitor-state.json", st)
    return {"level": lvl, "actions": done, "free": d["free"], "trash": t,
            "others": [{"name": o["name"], "free": o["free"], "level": level(o, s)} for o in others]}


def wants_background(s: dict) -> bool:
    return s["monitor_enabled"] and s["start_at_login"]


_held = None  # open lock file while this process is the active monitor


def _lock_file(f) -> bool:
    try:
        if core.OS == "windows":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _acquire() -> bool:
    global _held
    if _held:
        return True
    f = open(config_dir() / "monitor.lock", "a+")
    if _lock_file(f):
        _held = f
        return True
    f.close()
    return False


def _release() -> None:
    global _held
    if _held:
        _held.close()  # closing the file drops the lock
        _held = None


def is_running() -> bool:
    """True if some process (this one or another) is currently the active monitor."""
    if _held:
        return True
    with open(config_dir() / "monitor.lock", "a+") as f:
        if _lock_file(f):
            if core.OS == "windows":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            return False
    return True


UPDATE_EVERY = 24 * 3600


def check_updates(now: float | None = None, settings: dict | None = None, latest=None, prepare=None,
                  notifier=None, frozen=None) -> str | None:
    """Once a day: if a newer OpenSweep is out, get it ready (packaged apps with automatic
    updates on) and send one notification for that version. Returns the version notified."""
    from . import updater
    now = now or time.time()
    s = settings or load_settings()
    if not s.get("update_notify", True):
        return None
    st = load_state()
    if now - st.get("update_checked", 0) < UPDATE_EVERY:
        return None
    st["update_checked"] = now
    _write("monitor-state.json", st)
    v = (latest or updater.latest_version)()
    if not updater.newer(v, core.VERSION) or st.get("update_notified") == v:
        return None
    is_frozen = updater.frozen() if frozen is None else frozen
    ready = False
    if is_frozen and s.get("auto_update", True):
        try:
            (prepare or updater.prepare)(v)
            ready = True
        except Exception as e:
            add_event("error", f"Couldn't download {v}: {e}")
    nice = v.lstrip("v")
    if ready:
        title, body = f"OpenSweep {nice} is ready", "Downloaded and checked. Click to open OpenSweep and install it."
    elif is_frozen:
        title, body = f"OpenSweep {nice} is available", "Click to open OpenSweep and update."
    else:
        title, body = f"OpenSweep {nice} is available", "You're running from source: update with git pull."
    (notifier or notify)(title, body, "about")
    st = load_state()
    st["update_notified"] = v
    add_event("update", f"{title}. {body}", st)
    _write("monitor-state.json", st)
    return v


MEMORY_EVERY = {"mem_critical": 30 * 60, "mem_warning": 12 * 3600, "swap": 24 * 3600}  # remind, don't nag


def memory_guard(now: float | None = None, settings: dict | None = None, read=None, top=None, notifier=None) -> str | None:
    """Warn before the computer runs out of memory. Never quits anything by itself.
    Returns the kind of alert sent, if any."""
    from . import memory
    now = now or time.time()
    s = settings or load_settings()
    if not s.get("memory_guard", True):
        return None
    m = read() if read else memory.status(light=True)
    # Low memory and "no room for swap" are separate problems: one must not hide the other.
    kinds = [k for k, on in (("mem_critical", m["pressure"] == "critical"), ("swap", m.get("swap_risk")),
                             ("mem_warning", m["pressure"] == "warning")) if on]
    if not kinds:
        return None
    st = load_state()
    kind = next((k for k in kinds if now - st["last_notified"].get(k, 0) >= MEMORY_EVERY[k]), None)
    if not kind:
        return None
    hog = ""
    if kind != "swap":
        try:
            apps = [a for a in (top or memory.top_apps)(6) if not a["protected"]]
            if apps:
                hog = f"{apps[0]['name']} is using {_gb(apps[0]['mem'])}. "
        except Exception:
            pass
    if kind == "mem_critical":
        title, body, page = "Memory is almost full", hog + "Click to free up memory before your computer freezes.", "memory"
    elif kind == "mem_warning":
        title, body, page = "Memory is running low", hog + "Click to see what's using it and free some up.", "memory"
    else:
        df = m.get("disk_free") or 0
        title = "Not enough free disk for memory"
        body = (f"Only {_gb(df)} free, and {_gb(m.get('swap_used', 0))} of memory is already on the disk. "
                f"Aim for at least {_gb(memory.swap_reserve(m))} free so your computer doesn't freeze.")
        page = "space"
    (notifier or notify)(title, body, page)
    st["last_notified"][kind] = now
    add_event("memory", f"{title}. {body}", st)
    _write("monitor-state.json", st)
    return kind


def _memory_logged(s: dict) -> None:
    try:
        memory_guard(settings=s)
    except Exception as e:
        add_event("error", f"Memory check failed: {e}")


def _updates_logged(s: dict) -> None:
    try:
        check_updates(settings=s)
    except Exception as e:  # offline, GitHub unreachable…: try again tomorrow
        add_event("error", f"Update check failed: {e}")


def _check_logged(s: dict) -> None:
    try:
        check_once(settings=s)
    except Exception as e:
        add_event("error", f"Check failed: {e}")


def run_forever(stop: threading.Event | None = None) -> None:
    """`--monitor`: the background process started at login. Exits if another monitor is running
    or once the user turns background watching off."""
    stop = stop or threading.Event()
    if not _acquire():
        return
    last = 0.0
    me = _exe_id()
    try:
        while not stop.is_set():
            s = load_settings()  # re-read every minute so settings changes apply quickly
            if not wants_background(s):
                return
            if me and _exe_id() != me:
                return  # OpenSweep was updated: exit so the new version's watcher takes over
            _memory_logged(s)   # first, because it's urgent and cheap: a few kernel counters
            if time.time() - last >= s["check_minutes"] * 60:
                last = time.time()
                _check_logged(s)
            _updates_logged(s)  # does nothing until a day has passed since the last check
            stop.wait(60)
    finally:
        _release()


def _exe_id():
    """Identity of the installed program file (changes when an update replaces it)."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        st = os.stat(sys.executable)
        return (st.st_ino, st.st_mtime)
    except OSError:
        return ("gone",)


def ensure_running() -> bool:
    """Start the background monitor now (detached) if settings want it and none is running."""
    if not wants_background(load_settings()) or is_running():
        return False
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if core.OS == "windows":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    try:
        subprocess.Popen(_command(), **kw)
        return True
    except OSError as e:
        add_event("error", f"Couldn't start background watching: {e}")
        return False


def app_loop(stop: threading.Event | None = None) -> None:
    """Runs inside the app while it is open. Makes sure the login item points at this copy of
    the app and the background monitor is running; if background watching is off but
    monitoring is on, does the checks itself while the app is open."""
    stop = stop or threading.Event()
    if load_settings()["monitor_enabled"]:
        request_notification_permission()
    try:
        s = load_settings()
        if login_item_installed() != wants_background(s) or wants_background(s):
            set_login_item(wants_background(s))  # also refreshes the path if the app was moved
    except Exception as e:
        add_event("error", f"Couldn't update start-at-login: {e}")
    last = 0.0
    while not stop.is_set():
        s = load_settings()
        if wants_background(s):
            _release()
            ensure_running()
        elif s["monitor_enabled"] and _acquire():
            if time.time() - last >= s["check_minutes"] * 60:
                last = time.time()
                _check_logged(s)
            _updates_logged(s)
            _memory_logged(s)
        else:
            _release()
        stop.wait(60)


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
            data = plistlib.dumps({"Label": LOGIN_ID, "ProgramArguments": cmd, "RunAtLoad": True,
                                   # not "Background"/low-priority: macOS then starves it exactly when
                                   # the computer is struggling, which is when the alerts matter
                                   "ProcessType": "Interactive",
                                   # restart it if macOS kills it (e.g. when memory runs out);
                                   # a normal exit (turned off, or handing over after an update) stays down
                                   "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 60})
            if not p.exists() or p.read_bytes() != data:  # rewrite only when it changed
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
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
