"""
Local-only web server that powers the OpenSweep interface.

* Listens on 127.0.0.1 only (never reachable from the network).
* Every API call needs a random per-launch token.
* Host header is checked to block DNS-rebinding attacks.
"""

from __future__ import annotations

import json
import re
import os
import secrets
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import core, health, memory, monitor, network, protection, temperature, updater

TOKEN = secrets.token_urlsafe(24)
UI_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "ui"
if not UI_DIR.exists():
    UI_DIR = Path(__file__).parent / "ui"

_last_ping = time.time()
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_apps_cache: dict[str, dict] = {}


# --------------------------------------------------------------------------- #
# Background jobs (scans can take a while)
# --------------------------------------------------------------------------- #

def start_job(kind: str, fn, *args, **kwargs) -> str:
    jid = uuid.uuid4().hex[:12]
    job = {"id": jid, "kind": kind, "status": "running", "progress": 0.0, "message": "Starting…",
           "result": None, "error": None, "cancel": False, "started": time.time()}
    with _jobs_lock:
        _jobs[jid] = job

    def progress(frac, msg):
        if frac is not None:
            job["progress"] = round(float(frac), 3)
        job["message"] = msg

    def target():
        try:
            job["result"] = fn(*args, progress=progress, cancel=lambda: job["cancel"], **kwargs)
            job["status"] = "done"
            job["progress"] = 1.0
        except core.Cancelled:
            job["status"] = "cancelled"
        except Exception as e:  # pragma: no cover - surfaced to the UI
            traceback.print_exc()
            job["status"] = "error"
            job["error"] = str(e)

    threading.Thread(target=target, daemon=True).start()
    return jid


def job_view(job: dict) -> dict:
    return {k: v for k, v in job.items() if k != "cancel"}


def _with_progress(fn):
    """Adapt a function that takes progress but no cancel."""
    def wrapped(*a, progress=None, cancel=None, **kw):
        return fn(*a, progress=progress, **kw)
    return wrapped


def _apps_job(progress=None, cancel=None):
    apps = core.list_apps(progress=progress, cancel=cancel)
    _apps_cache.clear()
    for a in apps:
        _apps_cache[a["id"]] = a
    return apps


# --------------------------------------------------------------------------- #
# HTTP handler
# --------------------------------------------------------------------------- #

class Handler(BaseHTTPRequestHandler):
    server_version = "OpenSweep"

    def log_message(self, fmt, *args):  # keep the console quiet
        if os.environ.get("OPENSWEEP_DEBUG"):
            super().log_message(fmt, *args)

    # ---- helpers ----
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in {"127.0.0.1", "localhost"}

    def _send(self, code: int, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(data)

    def _json_body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 10_000_000:
            raise OverflowError("Request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def _authed(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN)

    # ---- routing ----
    def do_GET(self):
        global _last_ping
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            html = (UI_DIR / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if not path.startswith("/api/"):
            return self._send(404, {"error": "not found"})
        if not self._authed():
            return self._send(401, {"error": "unauthorized"})
        _last_ping = time.time()
        try:
            if path == "/api/ping":
                return self._send(200, {"ok": True})
            if path == "/api/nav":
                page, _nav["page"] = _nav.get("page"), None
                return self._send(200, {"page": page})
            if path == "/api/system":
                return self._send(200, core.system_info())
            if path == "/api/startup":
                return self._send(200, core.list_startup())
            if path == "/api/update":
                return self._send(200, updater.status())
            if path == "/api/app":
                return self._send(200, {"window": _window is not None})
            if path == "/api/memory/status":
                return self._send(200, {**memory.status(), "temp": temperature.read(),
                                        "restarts": memory.recent_memory_restarts()})
            if path == "/api/memory/apps":
                return self._send(200, memory.top_apps(15))
            if path == "/api/locations":
                return self._send(200, core.locations())
            if path == "/api/monitor":
                return self._send(200, monitor.status())
            if path.startswith("/api/job/"):
                job = _jobs.get(path.rsplit("/", 1)[1])
                return self._send(200, job_view(job)) if job else self._send(404, {"error": "no job"})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": str(e)})

    def do_POST(self):
        global _last_ping
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        if not self._authed():
            return self._send(401, {"error": "unauthorized"})
        _last_ping = time.time()
        path = self.path.split("?")[0]
        try:
            b = self._json_body()
            if path == "/api/scan/junk":
                return self._send(200, {"job": start_job("junk", core.scan_junk)})
            if path == "/api/scan/large":
                return self._send(200, {"job": start_job("large", core.find_large_files,
                                                         b.get("root"), float(b.get("min_mb", 100)))})
            if path == "/api/scan/duplicates":
                return self._send(200, {"job": start_job("dupes", core.find_duplicates,
                                                         b.get("root"), float(b.get("min_kb", 512)))})
            if path == "/api/scan/space":
                return self._send(200, {"job": start_job("space", core.space_lens, b.get("path"))})
            if path == "/api/app/quit":
                threading.Thread(target=_quit, daemon=True).start()
                return self._send(200, {"ok": True})
            if path == "/api/app/show":
                if _window is None:
                    return self._send(409, {"error": "Not running in its own window"})
                _window.restore()
                _window.show()
                return self._send(200, {"ok": True})
            if path == "/api/app/minimize":
                if _window is None:
                    return self._send(409, {"error": "Not running in its own window"})
                _window.minimize()
                return self._send(200, {"ok": True})
            if path == "/api/memory/clear_cache":
                return self._send(200, {"job": start_job("memcache", lambda progress=None, cancel=None: memory.clear_cache())})
            if path == "/api/memory/quit":
                ids = [str(x) for x in b.get("ids", [])][:30]
                return self._send(200, {"job": start_job("memquit", lambda progress=None, cancel=None: memory.quit_apps(ids))})
            if path == "/api/scan/health":
                return self._send(200, {"job": start_job("health", health.check)})
            if path == "/api/scan/protect":
                return self._send(200, {"job": start_job("protect", protection.scan)})
            if path == "/api/protect/remove":
                try:
                    return self._send(200, protection.remove(str(b.get("id", ""))))
                except PermissionError as e:
                    return self._send(403, {"error": str(e)})
            if path == "/api/protect/defender":
                kind = "full" if b.get("type") == "full" else "quick"
                return self._send(200, {"job": start_job("defender", protection.defender_scan, kind)})
            if path == "/api/scan/apps":
                return self._send(200, {"job": start_job("apps", _apps_job)})
            if path == "/api/clean/junk":
                return self._send(200, {"job": start_job("clean", _with_progress(core.clean_junk),
                                                         b.get("selection", {}))})
            if path == "/api/trash":
                return self._send(200, {"job": start_job("trash", _with_progress(core.trash_items),
                                                         list(b.get("paths", [])))})
            if path == "/api/open_url":
                url = str(b.get("url", ""))
                # Only the project's own pages; anything else is refused.
                if not re.fullmatch(r"https://(github\.com/xtuae/opensweep|xtuae\.github\.io/opensweep)(/[\w./#?=-]*)?", url):
                    return self._send(400, {"error": "Only OpenSweep's own pages can be opened"})
                webbrowser.open(url)
                return self._send(200, {"ok": True})
            if path == "/api/nav":
                page = str(b.get("page", ""))
                if not re.fullmatch(r"[a-z]*(!run)?", page):
                    return self._send(400, {"error": "bad page"})
                _nav["page"] = page or "home"
                return self._send(200, {"ok": True})
            if path == "/api/update/check":
                threading.Thread(target=updater.check, kwargs={"force": True}, daemon=True).start()
                time.sleep(0.2)
                return self._send(200, updater.status())
            if path == "/api/update/install":
                info = updater.ready()
                if not info or not updater.install_target():
                    return self._send(409, {"error": "No update is ready to install"})
                updater.install_and_relaunch(info)
                threading.Thread(target=_quit, daemon=True).start()
                return self._send(200, {"ok": True})
            if path == "/api/job/cancel":
                job = _jobs.get(b.get("id", ""))
                if job:
                    job["cancel"] = True
                return self._send(200, {"ok": True})
            if path == "/api/reveal":
                core.reveal(b["path"])
                return self._send(200, {"ok": True})
            if path == "/api/apps/leftovers":
                app = _apps_cache.get(b.get("id", ""))
                if not app:
                    return self._send(404, {"error": "unknown app"})
                found = core.app_leftovers(app["path"]) if app["kind"] == "mac" else []
                core.app_leftovers_cache[app["path"]] = found
                return self._send(200, found)
            if path == "/api/apps/uninstall":
                app = _apps_cache.get(b.get("id", ""))
                if not app:
                    return self._send(404, {"error": "unknown app"})
                res = core.uninstall_app(app, list(b.get("leftovers", [])))
                if res.get("ok") and app["kind"] == "mac":
                    _apps_cache.pop(app["id"], None)
                return self._send(200, res)
            if path == "/api/net/info":
                return self._send(200, network.connection_info())
            if path == "/api/net/speed":
                return self._send(200, {"job": start_job("speed", network.speed_test)})
            if path == "/api/net/dns":
                return self._send(200, {"job": start_job("dns", network.dns_benchmark)})
            if path == "/api/net/flush":
                return self._send(200, network.flush_dns())
            if path == "/api/monitor/settings":
                try:
                    return self._send(200, monitor.save_settings(b.get("settings", {})))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/monitor/check":
                return self._send(200, monitor.check_once())
            if path == "/api/monitor/test":
                ok = monitor.notify("OpenSweep notifications work", "You'll see alerts like this when space runs low.")
                return self._send(200, {"ok": ok, "error": None if ok else monitor.last_error})
            if path == "/api/startup/toggle":
                core.set_startup(b["id"], bool(b["enable"]))
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not found"})
        except OverflowError as e:
            self.close_connection = True
            return self._send(413, {"error": str(e)})
        except PermissionError as e:
            return self._send(403, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": str(e)})


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #

def _watchdog(server, idle_seconds: int):
    while True:
        time.sleep(5)
        if time.time() - _last_ping > idle_seconds:
            print("Interface closed — shutting down OpenSweep.")
            server.shutdown()
            return


_server = None
_window = None
_nav = {"page": None}


def _write_app_info(port: int) -> None:
    """Let the menu bar icon find this window (config folder is private to the user)."""
    import atexit
    p = monitor.config_dir() / "app.json"
    try:
        p.write_text(json.dumps({"pid": os.getpid(), "port": port, "token": TOKEN}), encoding="utf-8")
        os.chmod(p, 0o600)
    except OSError:
        return

    def gone():
        try:
            if json.loads(p.read_text(encoding="utf-8")).get("pid") == os.getpid():
                p.unlink()
        except (OSError, ValueError):
            pass
    atexit.register(gone)


def _quit() -> None:
    """Close the app window and stop its server (Quit button, or after an update is in place)."""
    try:  # so a copy starting right now (after an update) doesn't hand over to this one
        (monitor.config_dir() / "app.json").unlink()
    except OSError:
        pass
    time.sleep(0.5)
    if _window is not None:
        try:
            _window.destroy()
            return
        except Exception:
            pass
    if _server is not None:
        _server.shutdown()


def _start_watchdog(server) -> None:
    """Browser mode only: quit once the tab has been closed for a while."""
    global _last_ping
    _last_ping = time.time() + 60  # give the browser a minute to open
    threading.Thread(target=_watchdog, args=(server, 45), daemon=True).start()


def _run_window(server, url: str) -> bool:
    """Show the interface in its own app window (pywebview: WebKit on macOS, WebView2 on
    Windows, GTK/Qt on Linux). Returns False if no native web view is available."""
    try:
        import webview  # type: ignore
    except ImportError:
        return False
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        global _window
        _window = webview.create_window(core.APP_NAME, url, width=1180, height=780, min_size=(900, 600),
                              background_color="#f4f1ea", text_select=True)
        webview.start(private_mode=False)  # blocks until the window is closed
    except Exception as e:  # e.g. no WebView2 runtime on an old Windows install
        print(f"Couldn't open the app window ({e}); using your browser instead.")
        _start_watchdog(server)
        webbrowser.open(url)
        t.join()
    server.shutdown()
    server.server_close()
    return True


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="opensweep", description="Free, open-source system cleaner.")
    ap.add_argument("--port", type=int, default=0, help="port to listen on (default: random)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the interface automatically")
    ap.add_argument("--keep-alive", action="store_true", help="don't exit when the interface is closed")
    ap.add_argument("--monitor", action="store_true", help="run low-space checks in the background, no window")
    ap.add_argument("--page", default="", help="open at this page, e.g. junk or home!run")
    args = ap.parse_args(argv)

    if args.monitor:
        print(f"{core.APP_NAME} monitor running (settings: {monitor.config_dir() / 'settings.json'})")
        try:
            from . import menubar
            menubar.run(monitor.run_forever)  # the icon lives in this background process
        except KeyboardInterrupt:
            pass
        return

    if updater.frozen() and not args.no_browser:
        from . import menubar
        if menubar.show_running(args.page if re.fullmatch(r"[a-z]+(!run)?", args.page or "") else ""):
            return  # already open: that window came to the front

    # Keep the background low-space monitor installed and running (or check from here
    # while the app is open, if the user turned background watching off).
    threading.Thread(target=monitor.app_loop, daemon=True).start()

    # A downloaded update is installed at launch, before anything opens.
    if updater.frozen() and (info := updater.ready()):
        try:
            if updater.install_and_relaunch(info):
                return
        except Exception as e:
            print(f"Update couldn't be installed: {e}")
            updater.clear()
    threading.Thread(target=updater.loop, daemon=True).start()

    global _server
    server = _server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    _write_app_info(server.server_address[1])
    if re.fullmatch(r"[a-z]+(!run)?", args.page or ""):
        url += "#" + args.page
    print(f"{core.APP_NAME} {core.VERSION} running at {url}  (press Ctrl+C to quit)")

    if not args.no_browser:
        if _run_window(server, url):
            return  # the app window was closed
        webbrowser.open(url)
    if not args.keep_alive:
        _start_watchdog(server)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()


if __name__ == "__main__":
    main()
