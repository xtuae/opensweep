"""
Memory: honest readings, the apps using the most memory, and a safe way to quit them.

Why this matters: when memory runs out the system moves memory to swap files on the
startup disk. If that disk is also nearly full, swap can't grow and the whole computer
freezes until the watchdog restarts it. So we watch two things together:

* the kernel's own memory-pressure level (not "percent used", which is always high), and
* how much swap is in use versus how much free disk is left for it.

"Free up memory" quits the apps the user ticks, gracefully (they can ask to save).
Nothing is quit automatically. There is no fake "RAM booster".
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import core

GB = 1024 ** 3
MB = 1024 ** 2
SWAP_RESERVE = 6 * GB        # always keep at least this much disk free so swap can grow
SWAP_RESERVE_MAX = 20 * GB   # ...and never ask for more than this

# Never offered for quitting: the system itself, and OpenSweep.
PROTECTED_NAMES = {"kernel_task", "launchd", "WindowServer", "loginwindow", "Finder", "Dock", "SystemUIServer",
                   "ControlCenter", "NotificationCenter", "Spotlight", "coreaudiod", "OpenSweep", "explorer.exe",
                   "dwm.exe", "csrss.exe", "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe", "System",
                   "systemd", "Xorg", "gnome-shell", "plasmashell", "kwin_x11", "kwin_wayland"}
SYSTEM_DIRS = ("/System/", "/usr/libexec/", "/usr/sbin/", "/sbin/", "/Library/Apple/", "C:\\Windows\\")


# --------------------------------------------------------------------------- #
# Readings
# --------------------------------------------------------------------------- #

_libc = None


def _sysctl(name: str, ctype):
    global _libc
    try:
        if _libc is None:
            _libc = ctypes.CDLL(ctypes.util.find_library("c"))
        v = ctype()
        size = ctypes.c_size_t(ctypes.sizeof(v))
        if _libc.sysctlbyname(name.encode(), ctypes.byref(v), ctypes.byref(size), None, 0) == 0:
            return v
    except Exception:
        pass
    return None


class _XswUsage(ctypes.Structure):
    _fields_ = [("total", ctypes.c_uint64), ("avail", ctypes.c_uint64), ("used", ctypes.c_uint64),
                ("pagesize", ctypes.c_uint32), ("encrypted", ctypes.c_bool)]


def _mac_light_memory() -> dict:
    """Total and used memory from kernel counters only (no programs started)."""
    total = _sysctl("hw.memsize", ctypes.c_uint64)
    free_pct = _sysctl("kern.memorystatus_level", ctypes.c_int)
    if total is None or free_pct is None:
        return core.memory_info()
    t = int(total.value)
    return {"total": t, "used": int(t * (100 - free_pct.value) / 100)}


def status(light: bool = False) -> dict:
    """{"pressure": normal|warning|critical, "total", "used", "swap_used", "swap_total", "disk_free"}.
    With light=True (the background guard, the menu bar) everything comes from kernel counters,
    so it still works when the machine is struggling and nothing new is started."""
    mem = _mac_light_memory() if light and core.OS == "mac" else core.memory_info()
    out = {"pressure": "normal", "total": mem.get("total", 0), "used": mem.get("used", 0),
           "swap_used": 0, "swap_total": 0, "disk_free": None}
    try:
        from . import monitor
        out["disk_free"] = monitor.disk()["free"]
    except Exception:
        pass
    if core.OS == "mac":
        lvl = _sysctl("kern.memorystatus_vm_pressure_level", ctypes.c_int)
        if lvl is not None:
            out["pressure"] = {1: "normal", 2: "warning", 4: "critical"}.get(lvl.value, "normal")
        sw = _sysctl("vm.swapusage", _XswUsage)
        if sw is not None:
            out["swap_used"], out["swap_total"] = int(sw.used), int(sw.total)
    elif core.OS == "linux":
        try:
            kv = {}
            for line in Path("/proc/meminfo").read_text().splitlines():
                k, v = line.split(":", 1)
                kv[k] = int(v.split()[0]) * 1024
            out["swap_total"] = kv.get("SwapTotal", 0)
            out["swap_used"] = kv.get("SwapTotal", 0) - kv.get("SwapFree", 0)
            avail = kv.get("MemAvailable", kv.get("MemFree", 0)) / max(1, kv.get("MemTotal", 1))
            some = 0.0
            p = Path("/proc/pressure/memory")
            if p.exists():
                m = re.search(r"some avg10=([\d.]+)", p.read_text())
                some = float(m.group(1)) if m else 0.0
            out["pressure"] = "critical" if avail < 0.05 or some > 40 else "warning" if avail < 0.12 or some > 10 else "normal"
        except Exception:
            pass
    else:
        try:
            class MEMSTAT(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MEMSTAT()
            m.dwLength = ctypes.sizeof(m)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            out["swap_total"] = max(0, m.ullTotalPageFile - m.ullTotalPhys)
            out["swap_used"] = max(0, (m.ullTotalPageFile - m.ullAvailPageFile) - (m.ullTotalPhys - m.ullAvailPhys))
            commit = 1 - m.ullAvailPageFile / max(1, m.ullTotalPageFile)
            out["pressure"] = "critical" if commit > 0.95 else "warning" if commit > 0.85 else "normal"
        except Exception:
            pass
    out["swap_reserve"] = swap_reserve(out)
    out["swap_risk"] = swap_risk(out)
    return out


def swap_reserve(st: dict) -> int:
    """Free disk to keep for swap. A computer already using a lot of swap needs more room."""
    return int(min(SWAP_RESERVE_MAX, max(SWAP_RESERVE, 1.5 * st.get("swap_used", 0))))


def swap_risk(st: dict) -> bool:
    """True when memory is overflowing into swap but the disk has little room left for it."""
    df = st.get("disk_free")
    return df is not None and df < swap_reserve(st) and (st.get("swap_used", 0) > GB or st.get("pressure") != "normal")


# --------------------------------------------------------------------------- #
# Who is using the memory
# --------------------------------------------------------------------------- #

_last_scan: dict[str, dict] = {}


def _mem_value(text: str) -> int:
    m = re.match(r"([\d.]+)([BKMGT]?)", text.strip().upper())
    if not m:
        return 0
    return int(float(m.group(1)) * {"": 1, "B": 1, "K": 1024, "M": MB, "G": GB, "T": 1024 * GB}[m.group(2)])


def _app_of(path: str) -> str | None:
    """The outermost .app bundle a program belongs to (helpers are grouped under their app)."""
    m = re.match(r"(.*?\.app)(/|$)", path)
    return m.group(1) if m else None


def _mac_processes() -> list[dict]:
    me = os.getuid()
    top = subprocess.run(["top", "-l", "1", "-o", "mem", "-n", "200", "-stats", "pid,mem"],
                         capture_output=True, text=True, timeout=20).stdout
    mem = {}
    seen_header = False
    for line in top.splitlines():
        if line.strip().startswith("PID"):
            seen_header = True
            continue
        if seen_header:
            parts = line.split()
            if len(parts) >= 2 and parts[0].isdigit():
                mem[int(parts[0])] = _mem_value(parts[1])
    ps = subprocess.run(["ps", "-axo", "pid=,uid=,lstart=,comm="], capture_output=True, text=True, timeout=20).stdout
    procs = []
    for line in ps.splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+(\w{3} \w{3}\s+\d+ [\d:]+ \d{4})\s+(.*)$", line)
        if not m:
            continue
        pid, uid, start, path = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)
        if pid in mem:
            procs.append({"pid": pid, "uid": uid, "start": start, "path": path, "mem": mem[pid], "mine": uid == me})
    return procs


def _generic_processes() -> list[dict]:
    """Linux and Windows: resident memory per process."""
    procs = []
    if core.OS == "linux":
        me = os.getuid()
        for d in Path("/proc").iterdir():
            if not d.name.isdigit():
                continue
            try:
                status_txt = (d / "status").read_text()
                rss = int(re.search(r"VmRSS:\s+(\d+)", status_txt).group(1)) * 1024
                uid = int(re.search(r"Uid:\s+(\d+)", status_txt).group(1))
                exe = os.readlink(d / "exe") if (d / "exe").exists() else (d / "comm").read_text().strip()
                start = (d / "stat").read_text().split()[21]
                procs.append({"pid": int(d.name), "uid": uid, "start": start, "path": exe, "mem": rss, "mine": uid == me})
            except (OSError, AttributeError, IndexError, ValueError):
                continue
    elif core.OS == "windows":
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-Process -IncludeUserName -ErrorAction SilentlyContinue | Where-Object { $_.UserName -eq \"$env:USERDOMAIN\\$env:USERNAME\" } | "
                              "ForEach-Object { \"$($_.Id)`t$($_.WorkingSet64)`t$($_.StartTime.Ticks)`t$($_.Path)`t$($_.ProcessName)\" }"],
                             capture_output=True, text=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        for line in out.splitlines():
            f = line.split("\t")
            if len(f) >= 5 and f[0].isdigit():
                procs.append({"pid": int(f[0]), "uid": 0, "start": f[2], "path": f[3] or f[4], "mem": int(f[1] or 0), "mine": True})
    return procs


def top_apps(limit: int = 15) -> list[dict]:
    """Apps (helpers grouped) and other programs of this user, biggest first."""
    procs = _mac_processes() if core.OS == "mac" else _generic_processes()
    groups: dict[str, dict] = {}
    own = {os.getpid(), os.getppid()}
    for p in procs:
        name_from_path = os.path.basename(p["path"].rstrip("/")) or p["path"]
        app = _app_of(p["path"]) if core.OS == "mac" else None
        key = app or (p["path"] if core.OS != "mac" else f"proc:{p['pid']}")
        name = os.path.basename(app)[:-4] if app else name_from_path
        protected = (not p["mine"] or p["pid"] in own or name in PROTECTED_NAMES or name_from_path in PROTECTED_NAMES
                     or (not app and p["path"].startswith(SYSTEM_DIRS)) or (app or "").startswith("/System/"))
        g = groups.setdefault(key, {"id": key, "name": name, "app": app, "mem": 0, "pids": [], "protected": False})
        g["mem"] += p["mem"]
        g["pids"].append({"pid": p["pid"], "start": p["start"]})
        g["protected"] = g["protected"] or protected
    out = sorted(groups.values(), key=lambda g: -g["mem"])[:limit]
    _last_scan.clear()
    for g in out:
        _last_scan[g["id"]] = g
    return [{k: v for k, v in g.items() if k != "pids"} | {"processes": len(g["pids"])} for g in out]


# --------------------------------------------------------------------------- #
# Free up memory: quit what the user ticked
# --------------------------------------------------------------------------- #

def _still_same(pid: int, start: str) -> bool:
    """The pid still belongs to the same program (pids get reused)."""
    try:
        if core.OS == "mac":
            out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=10).stdout
            return " ".join(out.split()) == " ".join(start.split())
        if core.OS == "linux":
            return Path(f"/proc/{pid}/stat").read_text().split()[21] == start
        return True  # Windows: checked by Stop-Process against the same pid moments later
    except Exception:
        return False


def _alive(pid: int, start: str) -> bool:
    """Still running, and still the same program (pids get reused)."""
    if core.OS == "windows":
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            return str(pid) in out
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return _still_same(pid, start)


def quit_apps(ids: list[str], wait: float = 15.0) -> dict:
    """Quit the chosen apps from the last scan. Apps are asked to quit normally, so they
    can save; other programs get a polite terminate signal. Then we check which really
    closed: an app showing "Save changes?" stays open until the user answers."""
    before = status()
    asked, refused, needs_permission = [], [], []
    for i in ids:
        g = _last_scan.get(i)
        if not g or g["protected"]:
            refused.append(i)
            continue
        live = [p for p in g["pids"] if _alive(p["pid"], p["start"])]
        if not live:
            asked.append((g, []))
            continue
        sent = False
        if core.OS == "mac" and g["app"]:
            bid = None
            try:
                import plistlib
                with open(os.path.join(g["app"], "Contents", "Info.plist"), "rb") as f:
                    bid = plistlib.load(f).get("CFBundleIdentifier")
            except Exception:
                pass
            if bid and re.fullmatch(r"[\w.-]+", bid):
                try:
                    r = subprocess.run(["osascript", "-e", f'tell application id "{bid}" to quit'],
                                       capture_output=True, text=True, timeout=20)
                    if r.returncode != 0 and ("-1743" in r.stderr or "not allowed" in r.stderr.lower()):
                        needs_permission.append(g["name"])   # macOS: OpenSweep isn't allowed to control this app
                    sent = r.returncode == 0
                except subprocess.TimeoutExpired:
                    sent = True   # the app is probably asking whether to save; it may still quit
        if not sent and g["name"] not in needs_permission:
            for p in live:
                try:
                    if core.OS == "windows":
                        subprocess.run(["taskkill", "/PID", str(p["pid"])], capture_output=True, timeout=15,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    else:
                        os.kill(p["pid"], signal.SIGTERM)
                except (OSError, subprocess.SubprocessError):
                    pass
        asked.append((g, live))
    deadline = time.time() + wait
    while time.time() < deadline and any(_alive(p["pid"], p["start"]) for _, live in asked for p in live):
        time.sleep(0.5)
    quit_, still_open = [], []
    for g, live in asked:
        if g["name"] in needs_permission:
            continue
        (still_open if any(_alive(p["pid"], p["start"]) for p in live) else quit_).append(g["name"])
    after = status()
    return {"quit": quit_, "still_open": still_open, "needs_permission": needs_permission, "refused": refused,
            "before": before, "after": after, "freed": max(0, before["used"] - after["used"])}


def available() -> int:
    """Memory the system can hand out right now (free + reclaimable cache), in bytes."""
    if core.OS == "mac":
        vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=10).stdout
        page = int(re.search(r"page size of (\d+)", vm).group(1)) if "page size" in vm else 16384

        def pages(label):
            m = re.search(label + r":\s+(\d+)", vm)
            return int(m.group(1)) if m else 0
        return (pages("Pages free") + pages("Pages inactive") + pages("Pages speculative") + pages("Pages purgeable")) * page
    st = status()
    return max(0, st["total"] - st["used"])


def clear_cache() -> dict:
    """Clear the system's memory cache with macOS's own `purge` tool.

    It needs an administrator: macOS shows its standard password prompt and the user
    types the password there (OpenSweep never sees it). This frees cached memory at once;
    the system refills the cache as files are used again, so it helps for a moment.
    Quitting apps is what keeps memory free."""
    if core.OS != "mac":
        raise RuntimeError("Clearing the memory cache is only available on macOS")
    before_avail = available()
    r = subprocess.run(["osascript", "-e", 'do shell script "/usr/sbin/purge" with administrator privileges'],
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        if "-128" in r.stderr or "canceled" in r.stderr.lower():
            raise RuntimeError("Cancelled. Nothing was changed.")
        raise RuntimeError(r.stderr.strip() or "macOS couldn't clear the memory cache")
    after_avail = available()
    # purge empties file cache, which "in use" doesn't count, so measure what's available
    return {"after": status(), "available_before": before_avail, "available_after": after_avail,
            "freed": max(0, after_avail - before_avail)}


# --------------------------------------------------------------------------- #
# Restarts caused by running out of memory (macOS)
# --------------------------------------------------------------------------- #

def recent_memory_restarts(days: int = 7) -> dict:
    """Count recent memory emergencies and watchdog restarts from the system's own reports."""
    out = {"jetsam": 0, "restarts": 0, "last": None}
    if core.OS != "mac":
        return out
    cutoff = time.time() - days * 86400
    for d in ("/Library/Logs/DiagnosticReports", "/Library/Logs/DiagnosticReports/Retired"):
        try:
            for e in os.scandir(d):
                try:
                    mt = e.stat().st_mtime
                except OSError:
                    continue
                if mt < cutoff:
                    continue
                if e.name.startswith("JetsamEvent"):
                    out["jetsam"] += 1
                    out["last"] = max(out["last"] or 0, mt)
                elif e.name.startswith(("ResetCounter", "panic-full", "Kernel")):
                    out["restarts"] += 1
                    out["last"] = max(out["last"] or 0, mt)
        except OSError:
            continue
    return out
