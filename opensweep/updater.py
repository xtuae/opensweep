"""
Automatic updates from the project's GitHub Releases page.

* Checks once a day (and at launch) which release is the latest, using the public
  github.com/xtuae/opensweep/releases/latest redirect. No account, no API key, no
  data about you is sent; it's an ordinary web request to GitHub.
* If a newer version exists, downloads this system's file, checks it against the
  release's SHA256SUMS.txt, unpacks it and keeps it ready.
* The update is installed on the next launch, or right away with "Restart now".
  The old copy is kept until the new one is in place, so a failed update rolls back.
* Only the packaged apps update themselves. Running from source just reports it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import core

REPO = "xtuae/opensweep"
BASE = f"https://github.com/{REPO}/releases"
CHECK_EVERY = 24 * 3600
ASSET = {"mac": "OpenSweep-macos.zip", "windows": "OpenSweep-windows.zip", "linux": "OpenSweep-linux.tar.gz"}
_state = {"status": "idle", "latest": None, "error": None, "ready": None, "checked": None}
_lock = threading.Lock()


def parse_version(v: str) -> tuple[int, ...]:
    m = re.search(r"(\d+(?:\.\d+)*)", v or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def newer(a: str, b: str) -> bool:
    """True if version a is newer than version b."""
    return parse_version(a) > parse_version(b)


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_target() -> Path | None:
    """The thing to replace: the .app bundle on macOS, the program folder elsewhere."""
    if not frozen():
        return None
    exe = Path(sys.executable).resolve()
    if core.OS == "mac":
        for p in exe.parents:
            if p.suffix == ".app":
                return p
        return None
    return exe.parent


def _dir() -> Path:
    from . import monitor
    d = monitor.config_dir() / "update"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get(url: str, timeout: float = 30):
    req = urllib.request.Request(url, headers={"User-Agent": f"OpenSweep/{core.VERSION}"})
    return urllib.request.urlopen(req, timeout=timeout)


def latest_version() -> str:
    """Tag of the latest release, read from where /releases/latest redirects to."""
    with _get(f"{BASE}/latest", 20) as r:
        final = r.geturl()
    m = re.search(r"/releases/tag/(v?[\d.]+)$", final)
    if not m:
        raise RuntimeError("Couldn't read the latest version from GitHub")
    return m.group(1)


def _download(url: str, dest: Path, cancel=None) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    with _get(url, 60) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    os.replace(tmp, dest)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def expected_hash(sums: str, name: str) -> str | None:
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == name and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    return None


def _safe_extract(archive: Path, dest: Path) -> None:
    """Unpack, refusing any entry that would land outside dest."""
    root = dest.resolve()

    def ok(name: str) -> bool:
        target = (dest / name).resolve()
        return target == root or root in target.parents

    if archive.suffix == ".zip":
        if core.OS == "mac":  # ditto keeps the app bundle's symlinks, permissions and signature intact
            r = subprocess.run(["ditto", "-x", "-k", str(archive), str(dest)], capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(r.stderr.strip() or "Couldn't unpack the update")
            return
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                if not ok(n):
                    raise RuntimeError(f"Unsafe path in update: {n}")
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                if not ok(m.name) or m.issym() and not ok(os.path.join(os.path.dirname(m.name), m.linkname)):
                    raise RuntimeError(f"Unsafe path in update: {m.name}")
            t.extractall(dest)


def _unpacked_root(dest: Path) -> Path:
    want = "OpenSweep.app" if core.OS == "mac" else "OpenSweep"
    p = dest / want
    if not p.exists():
        raise RuntimeError(f"The update doesn't contain {want}")
    return p


def prepare(version: str, get=None) -> Path:
    """Download, verify and unpack a release. Returns the unpacked app/folder."""
    get = get or _download
    name = ASSET[core.OS]
    d = _dir()
    work = d / version
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    get(f"{BASE}/download/{version}/SHA256SUMS.txt", work / "SHA256SUMS.txt")
    want = expected_hash((work / "SHA256SUMS.txt").read_text(encoding="utf-8", errors="replace"), name)
    if not want:
        raise RuntimeError(f"{name} isn't in this release yet")
    get(f"{BASE}/download/{version}/{name}", work / name)
    got = sha256(work / name)
    if got != want:
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError("The download didn't match its checksum, so it was thrown away")
    _safe_extract(work / name, work / "new")
    (work / name).unlink()
    root = _unpacked_root(work / "new")
    (d / "ready.json").write_text(json.dumps({"version": version, "path": str(root)}), encoding="utf-8")
    return root


def ready() -> dict | None:
    try:
        info = json.loads((_dir() / "ready.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not newer(info.get("version", ""), core.VERSION) or not Path(info.get("path", "")).exists():
        clear()
        return None
    return info


def clear() -> None:
    shutil.rmtree(_dir(), ignore_errors=True)


def check(force: bool = False, settings: dict | None = None, latest=None, prep=None) -> dict:
    """Check GitHub and, for the packaged apps, download the update in the background."""
    from . import monitor
    s = settings or monitor.load_settings()
    latest = latest or latest_version
    prep = prep or prepare
    with _lock:
        if _state["status"] == "downloading":
            return status()
        _state.update(status="checking", error=None)
    try:
        v = latest()
        _state.update(latest=v, checked=time.time())
        if not newer(v, core.VERSION):
            _state["status"] = "current"
        elif (r := ready()) and r["version"] == v:
            _state.update(status="ready", ready=v)
        elif not frozen():
            _state["status"] = "available"  # running from source: `git pull` instead
        elif not s.get("auto_update", True) and not force:
            _state["status"] = "available"
        else:
            _state["status"] = "downloading"
            prep(v)
            _state.update(status="ready", ready=v)
    except Exception as e:
        _state.update(status="error", error=str(e))
    return status()


def status() -> dict:
    return {**_state, "current": core.VERSION, "can_install": frozen() and install_target() is not None}


def loop(stop: threading.Event | None = None) -> None:
    """Runs inside the app: check shortly after launch, then once a day."""
    from . import monitor
    stop = stop or threading.Event()
    if stop.wait(20):
        return
    while not stop.is_set():
        if monitor.load_settings().get("auto_update", True):
            check()
        stop.wait(CHECK_EVERY)


# --------------------------------------------------------------------------- #
# Installing
# --------------------------------------------------------------------------- #

def _swap(new: Path, target: Path) -> None:
    """Replace target with new, keeping the old copy until the new one is in place."""
    old = target.with_name("." + target.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    os.rename(target, old)
    try:
        shutil.move(str(new), str(target))
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        os.rename(old, target)
        raise
    shutil.rmtree(old, ignore_errors=True)


def install_and_relaunch(info: dict | None = None) -> bool:
    """Put the downloaded version in place and start it. The caller then quits.
    Returns False if there is nothing to install."""
    info = info or ready()
    target = install_target()
    if not info or not target:
        return False
    new = Path(info["path"])
    if core.OS == "mac":
        _swap(new, target)  # macOS lets a running app's bundle be replaced
        clear()
        subprocess.Popen(["/bin/sh", "-c", 'sleep 1; open -n "$0"', str(target)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    # Windows/Linux: the running program's files are in use, so a small helper waits
    # for this process to exit, swaps the folders, then starts the new version.
    exe = target / Path(sys.executable).name
    pid = os.getpid()
    if core.OS == "windows":
        script = Path(tempfile.gettempdir()) / "opensweep-update.ps1"
        script.write_text(
            "param($pid_, $new, $target, $exe)\n"
            "while (Get-Process -Id $pid_ -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 300 }\n"
            "$old = \"$target.old\"\n"
            "if (Test-Path $old) { Remove-Item $old -Recurse -Force }\n"
            "Rename-Item $target $old\n"
            "try { Move-Item $new $target -ErrorAction Stop; Remove-Item $old -Recurse -Force }\n"
            "catch { if (Test-Path $target) { Remove-Item $target -Recurse -Force }; Rename-Item $old $target }\n"
            "Start-Process $exe\n", encoding="utf-8")
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                          "-File", str(script), str(pid), str(new), str(target), str(exe)],
                         creationflags=0x00000008 | 0x00000200, close_fds=True)
    else:
        sh = ('while kill -0 "$0" 2>/dev/null; do sleep 0.3; done; '
              'rm -rf "$2.old"; mv "$2" "$2.old" && { mv "$1" "$2" && rm -rf "$2.old" || { rm -rf "$2"; mv "$2.old" "$2"; }; }; '
              'exec "$3"')
        subprocess.Popen(["/bin/sh", "-c", sh, str(pid), str(new), str(target), str(exe)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True
