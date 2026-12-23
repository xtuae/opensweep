"""
OpenSweep cleaning engine.

Pure Python standard library, works on macOS, Windows and Linux.

Safety rules followed everywhere in this file:
  * Nothing is ever deleted without the user first scanning and selecting it.
  * Junk cleaning only removes *direct children* of known cache/log/temp folders,
    re-validated on the server side at delete time (the UI can't send arbitrary paths).
  * Personal files (large files, duplicates, folders) are moved to the Trash /
    Recycle Bin, never permanently deleted, and only from inside your home folder.
  * Symlinks are never followed; only the link itself is removed.
  * No network access, no telemetry, no ads.
"""

from __future__ import annotations

import fnmatch
import glob
import hashlib
import os
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

APP_NAME = "OpenSweep"
PUBLISHER = "Xtreme Technologies"
VERSION = "1.4.2"

if sys.platform == "darwin":
    OS = "mac"
elif sys.platform.startswith("win"):
    OS = "windows"
else:
    OS = "linux"

HOME = Path.home()
DAY = 86400


class Cancelled(Exception):
    pass


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def env_path(name: str, default: Path | None = None) -> Path | None:
    v = os.environ.get(name)
    return Path(v) if v else default


def norm(p) -> str:
    """Absolute, normalised path string without resolving symlinks."""
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(p))))


def is_within(child, parent) -> bool:
    c, p = norm(child), norm(parent)
    return c != p and c.startswith(p.rstrip(os.sep) + os.sep)


def tree_size(path: str, cancel=None) -> tuple[int, int]:
    """Return (bytes, file_count) for a file or folder, never following symlinks."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0, 0
    if not stat.S_ISDIR(st.st_mode):
        return st.st_size, 1
    total = count = 0
    stack = [path]
    n = 0
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    n += 1
                    if cancel and n % 200 == 0 and cancel():
                        raise Cancelled()
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                            count += 1
                    except OSError:
                        pass
        except OSError:
            pass
    return total, count


def remove_path(path: str) -> None:
    """Permanently remove a file, symlink or folder (used for regenerable junk only)."""
    st = os.lstat(path)
    if stat.S_ISDIR(st.st_mode):
        def onerr(func, p, exc):
            # Try to clear read-only flags (common on Windows), then give up quietly.
            try:
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
                func(p)
            except Exception:
                pass
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=onerr)
        else:
            shutil.rmtree(path, onerror=onerr)
    else:
        try:
            os.unlink(path)
        except PermissionError:
            os.chmod(path, stat.S_IWRITE)
            os.unlink(path)


def run(cmd: list[str], timeout=20) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ""


def reveal(path: str) -> None:
    """Show a file in Finder / Explorer / the Linux file manager."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    if OS == "mac":
        subprocess.Popen(["open", "-R", path])
    elif OS == "windows":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    else:
        target = path if os.path.isdir(path) else os.path.dirname(path)
        subprocess.Popen(["xdg-open", target])


# --------------------------------------------------------------------------- #
# Trash / Recycle Bin
# --------------------------------------------------------------------------- #

def _unique(dest_dir: Path, name: str) -> Path:
    dest = dest_dir / name
    if not dest.exists() and not dest.is_symlink():
        return dest
    stem, ext = os.path.splitext(name)
    i = 2
    while True:
        cand = dest_dir / f"{stem} {i}{ext}"
        if not cand.exists() and not cand.is_symlink():
            return cand
        i += 1


def _same_device(a: str, b) -> bool:
    try:
        return os.lstat(a).st_dev == os.lstat(str(b)).st_dev
    except OSError:
        return False


def _trash_mac(path: str) -> None:
    # Only rename into ~/.Trash on the same disk. For other drives Finder uses that
    # drive's own Trash, so nothing is ever copied onto the (maybe full) system disk.
    if _same_device(path, HOME):
        try:
            trash = HOME / ".Trash"
            os.rename(path, str(_unique(trash, os.path.basename(path))))
            return
        except (PermissionError, OSError):
            pass
    # Fallback: ask Finder (supports "Put Back"; may prompt once for permission).
    escaped = path.replace("\\", "\\\\").replace('"', '\\"')
    r = subprocess.run(
        ["osascript", "-e", f'tell application "Finder" to delete (POSIX file "{escaped}")'],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0:
        raise OSError(r.stderr.strip() or "Finder could not move the item to the Trash")


def _linux_trash_dir() -> Path:
    return env_path("XDG_DATA_HOME", HOME / ".local" / "share") / "Trash"


def _mount_point(path: str) -> str:
    p = os.path.abspath(path)
    dev = os.lstat(p).st_dev
    while True:
        parent = os.path.dirname(p)
        if parent == p or os.lstat(parent).st_dev != dev:
            return p
        p = parent


def _trash_linux(path: str) -> None:
    base = _linux_trash_dir()
    if not _same_device(path, HOME):  # freedesktop spec: $topdir/.Trash-$uid on other drives
        base = Path(_mount_point(path)) / f".Trash-{os.getuid()}"
    files, info = base / "files", base / "info"
    files.mkdir(parents=True, exist_ok=True)
    info.mkdir(parents=True, exist_ok=True)
    dest = _unique(files, os.path.basename(path))
    info_file = info / (dest.name + ".trashinfo")
    info_file.write_text(
        "[Trash Info]\nPath={}\nDeletionDate={}\n".format(
            quote(os.path.abspath(path)), time.strftime("%Y-%m-%dT%H:%M:%S")
        )
    )
    try:
        os.rename(path, str(dest))  # same drive by construction: never a copy
    except Exception:
        info_file.unlink(missing_ok=True)
        raise


def _trash_windows(path: str) -> None:
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = os.path.abspath(path) + "\0"
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res != 0 or op.fAnyOperationsAborted:
        raise OSError(f"Recycle Bin operation failed (code {res})")


def move_to_trash(path: str) -> None:
    if OS == "mac":
        _trash_mac(path)
    elif OS == "windows":
        _trash_windows(path)
    else:
        _trash_linux(path)


def _win_recycle_bin_info() -> tuple[int, int]:
    import ctypes
    from ctypes import wintypes

    class SHQUERYRBINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong),
                    ("i64NumItems", ctypes.c_longlong)]

    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(info)
    ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    return int(info.i64Size), int(info.i64NumItems)


def _win_empty_recycle_bin() -> None:
    import ctypes
    # SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
    ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)


# --------------------------------------------------------------------------- #
# System junk categories
# --------------------------------------------------------------------------- #

@dataclass
class Category:
    id: str
    name: str
    desc: str
    roots: list = field(default_factory=list)   # folders whose *children* are junk (globs allowed)
    exclude: list = field(default_factory=list)  # child names / globs to never touch
    min_age_hours: float = 0                      # only items not modified for this long
    default: bool = True                          # pre-selected in the UI
    special: str | None = None                    # e.g. "win_recycle"

    def resolved_roots(self) -> list[str]:
        out = []
        for r in self.roots:
            for p in glob.glob(os.path.expanduser(str(r))) if any(c in str(r) for c in "*?[") else [str(r)]:
                if os.path.isdir(p) and not os.path.islink(p):
                    out.append(os.path.abspath(p))
        # De-duplicate while keeping order
        seen, res = set(), []
        for p in out:
            k = norm(p)
            if k not in seen:
                seen.add(k)
                res.append(p)
        return res

    def excluded(self, child_path: str) -> bool:
        name = os.path.basename(child_path)
        for pat in self.exclude:
            if os.sep in pat or "/" in pat:
                if norm(child_path) == norm(os.path.expanduser(pat)):
                    return True
            elif fnmatch.fnmatch(name.lower(), pat.lower()):
                return True
        return False


def _browser_cache_roots() -> list[str]:
    if OS == "mac":
        c = HOME / "Library" / "Caches"
        return [str(c / "Google" / "Chrome"), str(c / "BraveSoftware"), str(c / "Microsoft Edge"),
                str(c / "Firefox" / "Profiles" / "*"), str(c / "com.operasoftware.Opera"),
                str(c / "Vivaldi")]
    if OS == "windows":
        la = env_path("LOCALAPPDATA", HOME / "AppData" / "Local")
        out = []
        for vendor in [("Google", "Chrome"), ("Microsoft", "Edge"), ("BraveSoftware", "Brave-Browser"),
                       ("Vivaldi",)]:
            ud = la.joinpath(*vendor, "User Data", "*")
            out += [str(ud / "Cache"), str(ud / "Code Cache"), str(ud / "GPUCache")]
        out.append(str(la / "Mozilla" / "Firefox" / "Profiles" / "*" / "cache2"))
        return out
    cache = env_path("XDG_CACHE_HOME", HOME / ".cache")
    return [str(cache / "google-chrome"), str(cache / "chromium"), str(cache / "BraveSoftware"),
            str(cache / "microsoft-edge"), str(cache / "mozilla" / "firefox" / "*" / "cache2"),
            str(cache / "vivaldi")]


def junk_categories() -> list[Category]:
    cats: list[Category] = []
    tmp = tempfile.gettempdir()
    browser = _browser_cache_roots()

    if OS == "mac":
        lib = HOME / "Library"
        cats += [
            Category("user_cache", "App caches", "Temporary data apps rebuild automatically.",
                     [lib / "Caches"],
                     # Never touch Apple system caches or the browser caches handled separately.
                     exclude=["com.apple.*", "CloudKit", "Google", "BraveSoftware", "Microsoft Edge",
                              "Firefox", "com.operasoftware.Opera", "Vivaldi", "opensweep*"]),
            Category("browser_cache", "Browser caches", "Cached web pages and images. History, passwords and cookies are NOT touched.", browser),
            Category("logs", "Log files", "Diagnostic logs written by apps.", [lib / "Logs"],
                     exclude=["DiagnosticReports"]),
            Category("crash", "Crash reports", "Old crash and diagnostic reports.",
                     [lib / "Logs" / "DiagnosticReports"], min_age_hours=24),
            Category("temp", "Temporary files", "Temp files untouched for 24 hours.", [tmp], min_age_hours=24),
            Category("xcode", "Developer junk", "Xcode DerivedData, simulator caches, npm/yarn/gradle caches.",
                     [lib / "Developer" / "Xcode" / "DerivedData",
                      lib / "Developer" / "CoreSimulator" / "Caches",
                      HOME / ".npm" / "_cacache", HOME / ".gradle" / "caches",
                      lib / "Caches" / "Yarn"], default=False),
            Category("ios_updates", "Old device updates", "Downloaded iPhone/iPad software update files.",
                     [lib / "iTunes" / "iPhone Software Updates", lib / "iTunes" / "iPad Software Updates"],
                     default=False),
            Category("trash", "Trash", "Files already in your Trash (permanently erased).", [HOME / ".Trash"],
                     default=False),
        ]
    elif OS == "windows":
        la = env_path("LOCALAPPDATA", HOME / "AppData" / "Local")
        windir = env_path("WINDIR", Path("C:/Windows"))
        cats += [
            Category("temp", "Temporary files", "Temp files untouched for 24 hours.",
                     [tmp, la / "Temp"], min_age_hours=24),
            Category("browser_cache", "Browser caches", "Cached web pages and images. History, passwords and cookies are NOT touched.", browser),
            Category("inet_cache", "Windows web cache", "Internet cache used by Windows components.",
                     [la / "Microsoft" / "Windows" / "INetCache"]),
            Category("crash", "Crash dumps & error reports", "Memory dumps and Windows Error Reporting files.",
                     [la / "CrashDumps", la / "Microsoft" / "Windows" / "WER" / "ReportArchive",
                      la / "Microsoft" / "Windows" / "WER" / "ReportQueue"]),
            Category("dev", "Developer junk", "npm, yarn, pip and gradle download caches.",
                     [la / "npm-cache" / "_cacache", la / "Yarn" / "Cache", la / "pip" / "Cache",
                      HOME / ".gradle" / "caches"], default=False),
            Category("win_update", "Windows Update downloads", "Already-installed update packages (needs Administrator).",
                     [windir / "SoftwareDistribution" / "Download"], min_age_hours=72, default=False),
            Category("trash", "Recycle Bin", "Files already in your Recycle Bin (permanently erased).",
                     default=False, special="win_recycle"),
        ]
    else:
        cache = env_path("XDG_CACHE_HOME", HOME / ".cache")
        cats += [
            Category("user_cache", "App caches", "Temporary data apps rebuild automatically (~/.cache).",
                     [cache], exclude=["google-chrome", "chromium", "BraveSoftware", "microsoft-edge",
                                       "mozilla", "vivaldi", "opensweep*"]),
            Category("browser_cache", "Browser caches", "Cached web pages and images. History, passwords and cookies are NOT touched.", browser),
            Category("thumbs", "Thumbnails", "Image previews generated by your file manager.",
                     [cache / "thumbnails"]),
            Category("temp", "Temporary files", "Your temp files untouched for 24 hours.", [tmp], min_age_hours=24),
            Category("dev", "Developer junk", "npm, yarn and gradle download caches.",
                     [HOME / ".npm" / "_cacache", HOME / ".gradle" / "caches"], default=False),
            Category("trash", "Trash", "Files already in your Trash (permanently erased).",
                     [_linux_trash_dir() / "files", _linux_trash_dir() / "info"], default=False),
        ]
    # Thumbnails live inside ~/.cache on Linux: avoid double counting.
    for c in cats:
        if c.id == "user_cache" and OS == "linux":
            c.exclude.append("thumbnails")
    return cats


def _owned_by_me(st) -> bool:
    return not hasattr(os, "getuid") or st.st_uid == os.getuid()


def scan_junk_within(seconds: float, want) -> list[dict]:
    """Background use: scan only the categories `want(category)` accepts and stop when the
    time is up, returning what was finished. A slow disk must never stall the watcher."""
    end = time.time() + seconds
    out = []
    for cid in [c.id for c in junk_categories() if want(c)]:
        try:
            out += scan_junk(cancel=lambda: time.time() > end, only=cid)
        except Cancelled:
            break
    return out


def scan_junk(progress=None, cancel=None, only: str | None = None) -> list[dict]:
    """Scan every junk category (or just one). Returns a JSON-friendly list."""
    now = time.time()
    result = []
    cats = [c for c in junk_categories() if only in (None, c.id)]
    for i, cat in enumerate(cats):
        if progress:
            progress(i / len(cats), f"Scanning {cat.name}…")
        entry = {"id": cat.id, "name": cat.name, "desc": cat.desc, "default": cat.default,
                 "items": [], "size": 0, "error": None}
        if cat.special == "win_recycle":
            try:
                size, n = _win_recycle_bin_info()
                if n:
                    entry["items"].append({"path": "::recycle-bin::", "name": f"{n} item(s) in Recycle Bin",
                                           "size": size, "mtime": now})
                    entry["size"] = size
            except Exception as e:
                entry["error"] = str(e)
            result.append(entry)
            continue
        denied = False
        for root in cat.resolved_roots():
            try:
                children = list(os.scandir(root))
            except PermissionError:
                denied = True
                continue
            except OSError:
                continue
            for e in children:
                if cancel and cancel():
                    raise Cancelled()
                if cat.excluded(e.path):
                    continue
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if cat.id == "temp" and not _owned_by_me(st):
                    continue
                if cat.min_age_hours and now - st.st_mtime < cat.min_age_hours * 3600:
                    continue
                size, _ = tree_size(e.path, cancel)
                if size == 0 and not stat.S_ISDIR(st.st_mode) and st.st_size == 0:
                    pass  # empty files are still junk; keep them
                entry["items"].append({"path": e.path, "name": e.name, "size": size, "mtime": st.st_mtime})
                entry["size"] += size
        if denied and not entry["items"]:
            entry["error"] = ("Permission denied. On macOS grant OpenSweep (or your terminal) "
                              "Full Disk Access in System Settings › Privacy & Security."
                              if OS == "mac" else "Permission denied (may need Administrator).")
        entry["items"].sort(key=lambda x: -x["size"])
        result.append(entry)
    if progress:
        progress(1, "Done")
    return result


def clean_junk(selection: dict[str, list[str]], progress=None) -> dict:
    """selection = {category_id: [paths]} — every path is re-validated before deletion."""
    cats = {c.id: c for c in junk_categories()}
    freed = removed = 0
    errors: list[str] = []
    todo = [(cid, p) for cid, paths in selection.items() for p in paths]
    for i, (cid, path) in enumerate(todo):
        if progress:
            progress(i / max(1, len(todo)), f"Cleaning {os.path.basename(path)}")
        cat = cats.get(cid)
        if not cat:
            continue
        if cat.special == "win_recycle":
            if path == "::recycle-bin::":
                size, _ = _win_recycle_bin_info()
                _win_empty_recycle_bin()
                after, _ = _win_recycle_bin_info()
                freed += max(0, size - after)
                removed += 1
            continue
        roots = {norm(r) for r in cat.resolved_roots()}
        # SAFETY: must be a direct child of one of this category's roots and not excluded.
        if norm(os.path.dirname(os.path.abspath(path))) not in roots or cat.excluded(path):
            errors.append(f"Refused (outside allowed folders): {path}")
            continue
        if not os.path.lexists(path):
            continue
        before, _ = tree_size(path)
        try:
            remove_path(path)
        except Exception as e:
            errors.append(f"{os.path.basename(path)}: {e}")
        after, _ = tree_size(path) if os.path.lexists(path) else (0, 0)
        freed += max(0, before - after)
        if after == 0:
            removed += 1
    if progress:
        progress(1, "Done")
    return {"freed": freed, "removed": removed, "errors": errors[:50]}


# --------------------------------------------------------------------------- #
# File finders (large files, duplicates, space lens)
# --------------------------------------------------------------------------- #

SYSTEM_DIR_NAMES = {"$RECYCLE.BIN", "System Volume Information", "Backups.backupdb", ".Trashes", ".Spotlight-V100",
                    ".fseventsd", ".DocumentRevisions-V100", ".TemporaryItems", "lost+found"}


def _skip_dirs() -> set[str]:
    # App data / system folders: users shouldn't hand-delete files in here.
    s = {norm(HOME / ".Trash"), norm(_linux_trash_dir()), norm(HOME / "Library"), norm(HOME / "AppData")}
    if OS == "mac":
        s |= {norm(d) for d in ["/System", "/Library", "/private", "/usr", "/bin", "/sbin", "/opt", "/cores", "/dev", "/Volumes"]}
        # the same folders as seen through the data volume (/System/Volumes/Data/Users/...)
        s |= {norm("/System/Volumes/Data" + d) for d in list(s) if d.startswith("/")}
    elif OS == "windows":
        sd = os.environ.get("SystemDrive", "C:") + "\\"
        for d in ["Windows", "Program Files", "Program Files (x86)", "ProgramData", "Recovery", "PerfLogs"]:
            s.add(norm(sd + d))
    else:
        for d in ["/proc", "/sys", "/dev", "/run", "/boot", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/var", "/snap", "/tmp"]:
            s.add(norm(d))
    return s


def walk_files(root: str, cancel=None, skip_hidden=True):
    """Yield (path, stat) for regular files below root, skipping system/app-data folders."""
    skip = _skip_dirs()
    stack = [root]
    n = 0
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    n += 1
                    if cancel and n % 1000 == 0 and cancel():
                        raise Cancelled()
                    if skip_hidden and e.name.startswith("."):
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if norm(e.path) not in skip and e.name not in SYSTEM_DIR_NAMES \
                                    and not e.name.endswith((".app", ".photoslibrary")):
                                stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            yield e.path, e.stat(follow_symlinks=False)
                    except OSError:
                        pass
        except OSError:
            pass


KINDS = {
    "video": {".mp4", ".mov", ".mkv", ".avi", ".wmv", ".m4v", ".webm"},
    "image": {".jpg", ".jpeg", ".png", ".heic", ".gif", ".tif", ".tiff", ".raw", ".psd", ".cr2", ".nef"},
    "audio": {".mp3", ".wav", ".flac", ".aac", ".m4a", ".aiff"},
    "archive": {".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".bz2", ".tgz"},
    "installer": {".dmg", ".pkg", ".iso", ".exe", ".msi", ".deb", ".rpm", ".appimage", ".ipsw"},
    "document": {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".key", ".pages"},
}


def kind_of(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    for k, exts in KINDS.items():
        if ext in exts:
            return k
    return "other"


def find_large_files(root: str | None = None, min_mb: float = 100, limit: int = 300,
                     progress=None, cancel=None) -> list[dict]:
    root = root or str(HOME)
    min_bytes = int(min_mb * 1024 * 1024)
    out = []
    count = 0
    for path, st in walk_files(root, cancel):
        count += 1
        if progress and count % 500 == 0:
            progress(None, f"Checked {count:,} files…")
        if st.st_size >= min_bytes:
            out.append({"path": canon(path), "name": os.path.basename(path), "size": st.st_size,
                        "mtime": st.st_mtime, "atime": st.st_atime, "kind": kind_of(path)})
    out.sort(key=lambda x: -x["size"])
    return out[:limit]


def _hash(path: str, partial: bool, cancel=None) -> str | None:
    h = hashlib.blake2b(digest_size=20)
    try:
        with open(path, "rb") as f:
            if partial:
                h.update(f.read(65536))
                try:
                    f.seek(-65536, os.SEEK_END)
                except OSError:
                    pass
                h.update(f.read(65536))
            else:
                while chunk := f.read(1 << 20):
                    if cancel and cancel():
                        raise Cancelled()
                    h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def find_duplicates(root: str | None = None, min_kb: float = 512, progress=None, cancel=None) -> list[dict]:
    root = root or str(HOME)
    min_bytes = int(min_kb * 1024)
    by_size: dict[int, list] = {}
    seen_inodes = set()
    count = 0
    for path, st in walk_files(root, cancel):
        count += 1
        if progress and count % 500 == 0:
            progress(None, f"Indexed {count:,} files…")
        if st.st_size < min_bytes:
            continue
        key = (st.st_dev, st.st_ino)
        if st.st_ino and key in seen_inodes:  # hard links are not real duplicates
            continue
        seen_inodes.add(key)
        by_size.setdefault(st.st_size, []).append((path, st.st_mtime))

    candidates = [v for v in by_size.values() if len(v) > 1]
    groups = []
    total = sum(len(v) for v in candidates)
    done = 0
    for files in candidates:
        partial: dict[str, list] = {}
        for path, mt in files:
            done += 1
            if progress and done % 50 == 0:
                progress(done / max(1, total), f"Comparing files… {done:,}/{total:,}")
            hv = _hash(path, True, cancel)
            if hv:
                partial.setdefault(hv, []).append((path, mt))
        for same in partial.values():
            if len(same) < 2:
                continue
            full: dict[str, list] = {}
            for path, mt in same:
                hv = _hash(path, False, cancel)
                if hv:
                    full.setdefault(hv, []).append((path, mt))
            for hv, dup in full.items():
                if len(dup) > 1:
                    dup.sort(key=lambda x: x[1])  # oldest first = the "original" we keep
                    size = os.path.getsize(dup[0][0])
                    groups.append({
                        "hash": hv, "size": size, "wasted": size * (len(dup) - 1),
                        "files": [{"path": canon(p), "name": os.path.basename(p), "mtime": m} for p, m in dup],
                    })
    groups.sort(key=lambda g: -g["wasted"])
    return groups


def space_lens(path: str | None = None, progress=None, cancel=None) -> dict:
    path = os.path.abspath(path or str(HOME))
    children = []
    try:
        entries = list(os.scandir(path))
    except OSError as e:
        return {"path": path, "parent": os.path.dirname(path), "children": [], "error": str(e)}
    for i, e in enumerate(entries):
        if progress:
            progress(i / max(1, len(entries)), f"Measuring {e.name}")
        try:
            is_dir = e.is_dir(follow_symlinks=False)
        except OSError:
            continue
        size, files = tree_size(e.path, cancel)
        children.append({"path": e.path, "name": e.name, "size": size, "files": files, "dir": is_dir})
    children.sort(key=lambda x: -x["size"])
    parent = os.path.dirname(path)
    return {"path": path, "parent": parent if parent != path else None, "children": children,
            "total": sum(c["size"] for c in children)}


def locations() -> list[dict]:
    """Places the finders can scan: the home folder, the system disk and other drives."""
    from . import monitor  # local import: monitor imports core
    out = [{"id": "home", "name": "Home folder", "path": str(HOME), "kind": "home"}]
    try:
        h = shutil.disk_usage(str(HOME))
        out[0].update(total=h.total, free=h.free)
    except OSError:
        pass
    try:
        for d in monitor.drives(True):
            name = d["name"]
            if d["system"]:
                name = "Macintosh HD" if OS == "mac" else name if OS == "windows" else "System disk"
            out.append({"id": norm(d["path"]), "name": name, "path": d["path"], "total": d["total"], "free": d["free"],
                        "kind": "system" if d["system"] else "drive"})
    except Exception:
        pass
    return out


def canon(path: str) -> str:
    """On macOS the user data volume is also reachable as /System/Volumes/Data/...; use the short path."""
    p = os.path.abspath(path)
    if OS == "mac" and p.startswith("/System/Volumes/Data/"):
        short = p[len("/System/Volumes/Data"):]
        if os.path.lexists(short):
            return short
    return p


def _external_roots() -> list[str]:
    return [l["path"] for l in locations() if l["kind"] == "drive"]


def _protected_personal() -> set[str]:
    names = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Movies", "Videos",
             "Library", "AppData", "Applications", "Public", "OneDrive", "iCloud Drive"]
    return {norm(HOME)} | {norm(HOME / n) for n in names}


def _may_trash(p: str, protected: set[str], drives: list[str]) -> bool:
    """Inside the home folder (not its top-level personal folders), or inside another
    drive (not the drive itself, and nothing inside its system/backup folders)."""
    if any(part in SYSTEM_DIR_NAMES for part in Path(p).parts):
        return False
    if is_within(p, HOME):
        return norm(p) not in protected
    for root in drives:
        if is_within(p, root) and norm(p) != norm(root):
            return True
    return False


def trash_items(paths: list[str], progress=None) -> dict:
    """Move personal files/folders to the Trash: inside the home folder, or on another drive
    (that drive's own Trash, so nothing is copied to the system disk)."""
    freed = moved = 0
    errors = []
    protected = _protected_personal()
    drives = _external_roots()
    for i, p in enumerate(paths):
        if progress:
            progress(i / max(1, len(paths)), f"Moving {os.path.basename(p)} to Trash")
        p = canon(p)
        if not _may_trash(p, protected, drives):
            errors.append(f"Refused (protected location): {p}")
            continue
        if not os.path.lexists(p):
            continue
        size, _ = tree_size(p)
        try:
            move_to_trash(p)
            freed += size
            moved += 1
        except Exception as e:
            errors.append(f"{os.path.basename(p)}: {e}")
    return {"freed": freed, "moved": moved, "errors": errors[:50]}


# --------------------------------------------------------------------------- #
# Apps / uninstaller
# --------------------------------------------------------------------------- #

MAC_LEFTOVER_DIRS = ["Application Support", "Caches", "Preferences", "Containers", "Saved Application State",
                     "Logs", "HTTPStorages", "WebKit", "Application Scripts", "LaunchAgents", "Cookies"]


def _mac_app_info(app_path: str) -> dict:
    info = {}
    try:
        with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except Exception:
        pass
    return info


def list_apps(progress=None, cancel=None) -> list[dict]:
    apps = []
    if OS == "mac":
        paths = _mac_app_paths()
        used = _mac_last_used(paths)
        for i, p in enumerate(paths):
            if progress:
                progress(i / max(1, len(paths)), f"Measuring {os.path.basename(p)}")
            info = _mac_app_info(p)
            bid = info.get("CFBundleIdentifier", "")
            if bid.startswith("com.apple."):
                continue
            size, _ = tree_size(p, cancel)
            apps.append({"id": p, "name": info.get("CFBundleName") or os.path.basename(p)[:-4],
                         "version": info.get("CFBundleShortVersionString", ""), "bundle": bid,
                         "size": size, "path": p, "kind": "mac", "last_used": used.get(p)})
    elif OS == "windows":
        import winreg
        keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")]
        seen = set()
        for hive, sub in keys:
            try:
                k = winreg.OpenKey(hive, sub)
            except OSError:
                continue
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    name = winreg.EnumKey(k, i)
                    sk = winreg.OpenKey(k, name)

                    def val(n, d=""):
                        try:
                            return winreg.QueryValueEx(sk, n)[0]
                        except OSError:
                            return d
                    disp = val("DisplayName")
                    unin = val("UninstallString")
                    if not disp or not unin or val("SystemComponent", 0) == 1 or val("ParentKeyName"):
                        continue
                    if disp in seen:
                        continue
                    seen.add(disp)
                    apps.append({"id": f"{hive}|{sub}\\{name}", "name": disp, "version": val("DisplayVersion"),
                                 "publisher": val("Publisher"), "size": int(val("EstimatedSize", 0) or 0) * 1024,
                                 "path": val("InstallLocation"), "kind": "win", "uninstall": unin})
                except OSError:
                    continue
    else:
        out = run(["flatpak", "list", "--app", "--columns=application,name,version,size"])
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                apps.append({"id": "flatpak:" + parts[0], "name": parts[1], "version": parts[2] if len(parts) > 2 else "",
                             "size": _parse_human(parts[3]) if len(parts) > 3 else 0, "path": "", "kind": "flatpak",
                             "command": f"flatpak uninstall {parts[0]}"})
        out = run(["snap", "list"])
        for line in out.splitlines()[1:]:
            parts = line.split()
            if parts and parts[0] not in {"core", "core18", "core20", "core22", "core24", "snapd", "bare"} \
                    and not parts[0].startswith(("gnome-", "gtk-common")):
                apps.append({"id": "snap:" + parts[0], "name": parts[0], "version": parts[1] if len(parts) > 1 else "",
                             "size": 0, "path": "", "kind": "snap", "command": f"sudo snap remove {parts[0]}"})
    apps.sort(key=lambda a: -a["size"])
    return apps


def _mac_app_paths() -> list[str]:
    """Apps in /Applications and ~/Applications, including one folder deep (e.g. Adobe apps)."""
    paths = []
    for d in ["/Applications", str(HOME / "Applications")]:
        try:
            for e in os.scandir(d):
                if e.name.endswith(".app"):
                    paths.append(e.path)
                elif e.is_dir(follow_symlinks=False) and not e.name.startswith("."):
                    try:
                        paths += [x.path for x in os.scandir(e.path) if x.name.endswith(".app")]
                    except OSError:
                        pass
        except OSError:
            pass
    return paths


def _mac_last_used(paths: list[str]) -> dict:
    """When each app was last opened, from Spotlight's metadata ({path: timestamp})."""
    from datetime import datetime
    res = {}
    for i in range(0, len(paths), 100):
        chunk = paths[i:i + 100]
        try:
            out = subprocess.run(["mdls", "-name", "kMDItemLastUsedDate", "-raw", *chunk],
                                 capture_output=True, text=True, timeout=60).stdout
        except Exception:
            continue
        vals = out.split("\0")
        if len(vals) < len(chunk):
            continue
        for p, v in zip(chunk, vals):
            v = v.strip()
            if v and v != "(null)":
                try:
                    res[p] = datetime.strptime(v, "%Y-%m-%d %H:%M:%S %z").timestamp()
                except ValueError:
                    pass
    return res


def list_apps_quick() -> list[dict]:
    """Mac apps with when they were last opened, without measuring sizes (fast)."""
    if OS != "mac":
        return []
    paths = _mac_app_paths()
    used = _mac_last_used(paths)
    out = []
    for p in paths:
        info = _mac_app_info(p)
        if info.get("CFBundleIdentifier", "").startswith("com.apple."):
            continue
        out.append({"id": p, "name": info.get("CFBundleName") or os.path.basename(p)[:-4], "path": p,
                    "last_used": used.get(p), "size": 0})
    return out


def _parse_human(s: str) -> int:
    m = re.match(r"([\d.,]+)\s*([kKMGT]?)B?", s.strip())
    if not m:
        return 0
    n = float(m.group(1).replace(",", "."))
    return int(n * {"": 1, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}[m.group(2)])


def app_leftovers(app_path: str) -> list[dict]:
    """Find support files an app leaves behind (macOS only)."""
    if OS != "mac":
        return []
    info = _mac_app_info(app_path)
    bid = (info.get("CFBundleIdentifier") or "").lower()
    names = {n.lower() for n in [info.get("CFBundleName"), os.path.basename(app_path)[:-4]] if n and len(n) >= 4}
    found = []
    for sub in MAC_LEFTOVER_DIRS:
        d = HOME / "Library" / sub
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            n = e.name.lower()
            stem = n[:-6] if n.endswith(".plist") else n
            match = (bid and (stem == bid or stem.startswith(bid + ".") or n == bid + ".savedstate")) or stem in names
            if match:
                size, _ = tree_size(e.path)
                found.append({"path": e.path, "name": f"{sub}/{e.name}", "size": size})
    return found


def uninstall_app(app: dict, leftovers: list[str]) -> dict:
    if OS == "mac":
        p = app["path"]
        if not p.endswith(".app") or norm(os.path.dirname(p)) not in {norm("/Applications"), norm(HOME / "Applications")}:
            return {"ok": False, "error": "Refused: not an application bundle"}
        freed, _ = tree_size(p)
        try:
            move_to_trash(p)
        except Exception as e:
            return {"ok": False, "error": f"Could not move app to Trash: {e}"}
        allowed = {x["path"] for x in app_leftovers_cache.get(p, [])}
        res = trash_items([l for l in leftovers if l in allowed])
        return {"ok": True, "freed": freed + res["freed"], "errors": res["errors"]}
    if OS == "windows":
        # Launch the vendor's own uninstaller, exactly like Control Panel does.
        subprocess.Popen(app["uninstall"], shell=True)
        return {"ok": True, "launched": True}
    if app["kind"] == "flatpak":
        r = subprocess.run(["flatpak", "uninstall", "-y", "--noninteractive", app["id"].split(":", 1)[1]],
                           capture_output=True, text=True)
        return {"ok": r.returncode == 0, "error": r.stderr.strip()}
    if app["kind"] == "snap" and shutil.which("pkexec"):
        r = subprocess.run(["pkexec", "snap", "remove", app["id"].split(":", 1)[1]], capture_output=True, text=True)
        return {"ok": r.returncode == 0, "error": r.stderr.strip()}
    return {"ok": False, "error": f"Run this in a terminal: {app.get('command')}"}


app_leftovers_cache: dict[str, list] = {}


# --------------------------------------------------------------------------- #
# Startup items
# --------------------------------------------------------------------------- #

def _disabled_dir() -> Path:
    if OS == "windows":
        base = env_path("APPDATA", HOME / "AppData" / "Roaming")
    elif OS == "mac":
        base = HOME / "Library" / "Application Support"
    else:
        base = env_path("XDG_CONFIG_HOME", HOME / ".config")
    d = base / APP_NAME / "disabled-startup"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_startup() -> list[dict]:
    items = []
    if OS == "mac":
        for d, editable, scope in [(HOME / "Library" / "LaunchAgents", True, "You"),
                                   (Path("/Library/LaunchAgents"), False, "All users"),
                                   (Path("/Library/LaunchDaemons"), False, "System")]:
            try:
                for e in os.scandir(d):
                    if e.name.endswith(".plist"):
                        prog = ""
                        try:
                            with open(e.path, "rb") as f:
                                pl = plistlib.load(f)
                            prog = pl.get("Program") or " ".join(pl.get("ProgramArguments", [])[:2])
                        except Exception:
                            pass
                        items.append({"id": e.path, "name": e.name[:-6], "command": prog, "scope": scope,
                                      "enabled": True, "editable": editable})
            except OSError:
                pass
        for e in _safe_scandir(_disabled_dir()):
            if e.name.endswith(".plist"):
                items.append({"id": e.path, "name": e.name[:-6], "command": "", "scope": "You",
                              "enabled": False, "editable": True})
    elif OS == "windows":
        import winreg
        for hive, scope, editable in [(winreg.HKEY_CURRENT_USER, "You", True),
                                      (winreg.HKEY_LOCAL_MACHINE, "All users", False)]:
            for sub, enabled in [(r"Software\Microsoft\Windows\CurrentVersion\Run", True),
                                 (rf"Software\{APP_NAME}\DisabledRun", False)]:
                if hive == winreg.HKEY_LOCAL_MACHINE and not enabled:
                    continue
                try:
                    k = winreg.OpenKey(hive, sub)
                except OSError:
                    continue
                i = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    items.append({"id": f"reg|{scope}|{name}", "name": name, "command": str(value),
                                  "scope": scope, "enabled": enabled, "editable": editable})
                    i += 1
        startup = env_path("APPDATA", HOME / "AppData" / "Roaming") / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        for d, enabled in [(startup, True), (_disabled_dir(), False)]:
            for e in _safe_scandir(d):
                if e.name.lower() != "desktop.ini":
                    items.append({"id": e.path, "name": os.path.splitext(e.name)[0], "command": e.path,
                                  "scope": "You", "enabled": enabled, "editable": True})
    else:
        user = env_path("XDG_CONFIG_HOME", HOME / ".config") / "autostart"
        seen = {}
        for d, editable in [(Path("/etc/xdg/autostart"), True), (user, True)]:
            for e in _safe_scandir(d):
                if not e.name.endswith(".desktop"):
                    continue
                kv = _read_desktop(e.path)
                hidden = kv.get("Hidden", "").lower() == "true" or kv.get("X-GNOME-Autostart-enabled", "").lower() == "false"
                if "OnlyShowIn" in kv and "GNOME" not in kv["OnlyShowIn"] and "KDE" not in kv["OnlyShowIn"]:
                    pass
                seen[e.name] = {"id": e.name, "name": kv.get("Name", e.name[:-8]), "command": kv.get("Exec", ""),
                                "scope": "You" if d == user else "System", "enabled": not hidden, "editable": True}
        items = list(seen.values())
    items.sort(key=lambda x: (not x["enabled"], x["name"].lower()))
    return items


def _safe_scandir(d):
    try:
        return list(os.scandir(d))
    except OSError:
        return []


def _read_desktop(path) -> dict:
    kv = {}
    try:
        in_entry = False
        for line in open(path, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if line.startswith("["):
                in_entry = line == "[Desktop Entry]"
            elif in_entry and "=" in line:
                k, v = line.split("=", 1)
                kv.setdefault(k.strip(), v.strip())
    except OSError:
        pass
    return kv


def set_startup(item_id: str, enable: bool) -> None:
    if OS == "mac":
        name = os.path.basename(item_id)
        agents = HOME / "Library" / "LaunchAgents"
        dis = _disabled_dir()
        if enable:
            if norm(os.path.dirname(item_id)) != norm(dis):
                raise PermissionError("Not a disabled item")
            dest = agents / name
            shutil.move(item_id, dest)
            run(["launchctl", "load", "-w", str(dest)])
        else:
            if norm(os.path.dirname(item_id)) != norm(agents):
                raise PermissionError("Only your own launch agents can be changed")
            run(["launchctl", "unload", item_id])
            shutil.move(item_id, dis / name)
    elif OS == "windows":
        import winreg
        if item_id.startswith("reg|"):
            _, scope, name = item_id.split("|", 2)
            if scope != "You":
                raise PermissionError("System-wide entries need Administrator; use Task Manager › Startup")
            run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
            dis_key = rf"Software\{APP_NAME}\DisabledRun"
            src, dst = (dis_key, run_key) if enable else (run_key, dis_key)
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, src, 0, winreg.KEY_ALL_ACCESS) as s:
                value, typ = winreg.QueryValueEx(s, name)
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, dst) as d:
                    winreg.SetValueEx(d, name, 0, typ, value)
                winreg.DeleteValue(s, name)
        else:
            startup = env_path("APPDATA", HOME / "AppData" / "Roaming") / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
            dis = _disabled_dir()
            src_dir, dst_dir = (dis, startup) if enable else (startup, dis)
            if norm(os.path.dirname(item_id)) != norm(src_dir):
                raise PermissionError("Unexpected location")
            shutil.move(item_id, dst_dir / os.path.basename(item_id))
    else:
        if "/" in item_id or "\\" in item_id or not item_id.endswith(".desktop"):
            raise PermissionError("Bad item")
        user = env_path("XDG_CONFIG_HOME", HOME / ".config") / "autostart"
        user.mkdir(parents=True, exist_ok=True)
        target = user / item_id
        if not target.exists():
            sys_file = Path("/etc/xdg/autostart") / item_id
            shutil.copy(sys_file, target)  # user override per the XDG autostart spec
        lines = [l for l in target.read_text(encoding="utf-8", errors="ignore").splitlines()
                 if not l.startswith(("Hidden=", "X-GNOME-Autostart-enabled="))]
        out, inserted = [], False
        for l in lines:
            out.append(l)
            if l.strip() == "[Desktop Entry]" and not inserted:
                out.append(f"Hidden={'false' if enable else 'true'}")
                out.append(f"X-GNOME-Autostart-enabled={'true' if enable else 'false'}")
                inserted = True
        target.write_text("\n".join(out) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# System overview
# --------------------------------------------------------------------------- #

def memory_info() -> dict:
    try:
        if OS == "mac":
            total = int(run(["sysctl", "-n", "hw.memsize"]).strip() or 0)
            vm = run(["vm_stat"])
            page = int(re.search(r"page size of (\d+)", vm).group(1)) if "page size" in vm else 4096

            def pages(label):
                m = re.search(label + r":\s+(\d+)", vm)
                return int(m.group(1)) if m else 0
            used = (pages("Pages active") + pages("Pages wired down") +
                    pages("Pages occupied by compressor")) * page
            return {"total": total, "used": min(used, total)}
        if OS == "linux":
            kv = {}
            for line in open("/proc/meminfo"):
                k, v = line.split(":", 1)
                kv[k] = int(v.split()[0]) * 1024
            return {"total": kv["MemTotal"], "used": kv["MemTotal"] - kv.get("MemAvailable", kv["MemFree"])}
        import ctypes

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEMSTAT()
        m.dwLength = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return {"total": m.ullTotalPhys, "used": m.ullTotalPhys - m.ullAvailPhys}
    except Exception:
        return {"total": 0, "used": 0}


def system_info() -> dict:
    disk_root = os.environ.get("SystemDrive", "C:") + "\\" if OS == "windows" else "/"
    if OS == "mac" and os.path.isdir("/System/Volumes/Data"):
        disk_root = "/System/Volumes/Data"
    du = shutil.disk_usage(disk_root)
    load = None
    if hasattr(os, "getloadavg"):
        try:
            load = round(os.getloadavg()[0], 2)
        except OSError:
            pass
    pretty = {"mac": f"macOS {platform.mac_ver()[0]}", "windows": f"Windows {platform.release()}",
              "linux": _linux_pretty()}[OS]
    return {"os": OS, "os_pretty": pretty, "hostname": platform.node(), "cpu_count": os.cpu_count(),
            "arch": platform.machine(), "disk": {"total": du.total, "used": du.used, "free": du.free},
            "memory": memory_info(), "load": load, "home": str(HOME), "version": VERSION}


def _linux_pretty() -> str:
    try:
        for line in open("/etc/os-release"):
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "Linux"
