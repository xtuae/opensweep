"""
Menu bar icon (macOS) and system tray icon (Windows/Linux).

Runs inside the small background process that already watches disk space
(`--monitor`, started at login), so it adds no extra process.

* macOS: a template icon in the menu bar. Clicking it opens a quick view
  (disk per drive, memory, CPU, Trash, live network speed, health status and the top
  recommendation) with buttons that open OpenSweep at the right page.
  When a drive is low, the free space is shown next to the icon.
* Windows/Linux: a tray icon with the same information as a menu (needs pystray).

Stats are only sampled every 2 seconds while the quick view is open.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import core, monitor

HEALTH_EVERY = 30 * 60
UI_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "ui"
if not UI_DIR.exists():
    UI_DIR = Path(__file__).resolve().parent / "ui"


# --------------------------------------------------------------------------- #
# Live numbers
# --------------------------------------------------------------------------- #

class Sampler:
    def __init__(self):
        self._net = None   # (time, rx, tx)
        self._cpu = None   # (idle, total) for /proc/stat and Windows
        self.health = None
        self.health_at = 0.0
        self._health_lock = threading.Lock()

    # network -------------------------------------------------------------
    @staticmethod
    def net_bytes() -> tuple[int, int] | None:
        try:
            if core.OS == "mac":
                out = subprocess.run(["netstat", "-ibn"], capture_output=True, text=True, timeout=5).stdout
                rx = tx = 0
                for line in out.splitlines()[1:]:
                    cols = line.split()
                    if len(cols) < 10 or "<Link#" not in line or cols[0].startswith(("lo", "utun", "awdl", "llw", "bridge", "gif", "stf", "anpi", "ap")):
                        continue
                    rx += int(cols[-5])
                    tx += int(cols[-2])
                return rx, tx
            if core.OS == "linux":
                rx = tx = 0
                for line in Path("/proc/net/dev").read_text().splitlines()[2:]:
                    name, data = line.split(":", 1)
                    if name.strip() == "lo":
                        continue
                    f = data.split()
                    rx += int(f[0])
                    tx += int(f[8])
                return rx, tx
            import ctypes
            from ctypes import wintypes

            class MIB_IFROW(ctypes.Structure):
                _fields_ = [("wszName", ctypes.c_wchar * 256), ("dwIndex", wintypes.DWORD), ("dwType", wintypes.DWORD),
                            ("dwMtu", wintypes.DWORD), ("dwSpeed", wintypes.DWORD), ("dwPhysAddrLen", wintypes.DWORD),
                            ("bPhysAddr", ctypes.c_ubyte * 8), ("dwAdminStatus", wintypes.DWORD), ("dwOperStatus", wintypes.DWORD),
                            ("dwLastChange", wintypes.DWORD), ("dwInOctets", wintypes.DWORD), ("dwInUcastPkts", wintypes.DWORD),
                            ("dwInNUcastPkts", wintypes.DWORD), ("dwInDiscards", wintypes.DWORD), ("dwInErrors", wintypes.DWORD),
                            ("dwInUnknownProtos", wintypes.DWORD), ("dwOutOctets", wintypes.DWORD), ("dwOutUcastPkts", wintypes.DWORD),
                            ("dwOutNUcastPkts", wintypes.DWORD), ("dwOutDiscards", wintypes.DWORD), ("dwOutErrors", wintypes.DWORD),
                            ("dwOutQLen", wintypes.DWORD), ("dwDescrLen", wintypes.DWORD), ("bDescr", ctypes.c_ubyte * 256)]
            size = wintypes.ULONG(0)
            ctypes.windll.iphlpapi.GetIfTable(None, ctypes.byref(size), False)
            buf = ctypes.create_string_buffer(size.value)
            if ctypes.windll.iphlpapi.GetIfTable(buf, ctypes.byref(size), False) != 0:
                return None
            n = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0]
            rows = ctypes.cast(ctypes.addressof(buf) + 4, ctypes.POINTER(MIB_IFROW * n)).contents
            rx = sum(r.dwInOctets for r in rows if r.dwType != 24)
            tx = sum(r.dwOutOctets for r in rows if r.dwType != 24)
            return rx, tx
        except Exception:
            return None

    def net(self) -> dict:
        now, b = time.time(), self.net_bytes()
        if not b:
            return {"down": None, "up": None}
        prev, self._net = self._net, (now, *b)
        if not prev or now - prev[0] <= 0:
            return {"down": None, "up": None}
        dt = now - prev[0]
        return {"down": max(0, (b[0] - prev[1]) / dt), "up": max(0, (b[1] - prev[2]) / dt)}

    # cpu -------------------------------------------------------------------
    def cpu(self) -> float | None:
        try:
            if core.OS == "mac":
                out = subprocess.run(["ps", "-A", "-o", "%cpu="], capture_output=True, text=True, timeout=5).stdout
                total = sum(float(x) for x in out.split() if x.replace(".", "", 1).isdigit())
                return min(100.0, total / (os.cpu_count() or 1))
            if core.OS == "linux":
                f = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
                idle, tot = f[3] + (f[4] if len(f) > 4 else 0), sum(f)
            else:
                import ctypes
                from ctypes import wintypes
                i, k, u = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
                ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u))
                v = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
                idle, tot = v(i), v(k) + v(u)   # kernel time includes idle
            prev, self._cpu = self._cpu, (idle, tot)
            if not prev or tot - prev[1] <= 0:
                return None
            return max(0.0, min(100.0, 100 * (1 - (idle - prev[0]) / (tot - prev[1]))))
        except Exception:
            return None

    # health (slow: in the background) ------------------------------------------
    def refresh_health(self, force: bool = False) -> None:
        if not force and time.time() - self.health_at < HEALTH_EVERY:
            return
        if not self._health_lock.acquire(blocking=False):
            return

        def work():
            try:
                from . import health
                self.health = health.check()
                self.health_at = time.time()
            except Exception:
                pass
            finally:
                self._health_lock.release()
        threading.Thread(target=work, daemon=True).start()

    def snapshot(self, fast: bool = False) -> dict:
        s = monitor.load_settings()
        drives = monitor.drives(s["watch_all_drives"])
        for d in drives:
            d["level"] = monitor.level(d, s)
            d["free_percent"] = round(100 * d["free"] / d["total"], 1) if d["total"] else 100
        from . import memory, temperature
        mem = memory.status(light=True)
        data = {"drives": drives, "memory": {"total": mem["total"], "used": mem["used"], "pressure": mem["pressure"],
                                             "swap_used": mem["swap_used"], "swap_risk": mem["swap_risk"]},
                "temp": temperature.read(), "cpu": self.cpu(), "net": self.net(),
                "trash_limit": s["trash_limit_gb"] * monitor.GB}
        if self.health:
            data["health"] = {"verdict": self.health["verdict"], "recommendations": self.health["recommendations"][:1]}
            data["health_age"] = time.time() - self.health_at
        return data


def worst_drive(drives: list[dict]) -> dict | None:
    bad = [d for d in drives if d.get("level") in ("low", "critical")]
    return min(bad, key=lambda d: d["free"]) if bad else None


def short(b: float) -> str:
    gb = b / monitor.GB
    return f"{gb:.0f} GB" if gb >= 10 else f"{gb:.1f} GB"


# --------------------------------------------------------------------------- #
# Opening the main app at a page
# --------------------------------------------------------------------------- #

def app_info() -> dict | None:
    """The running OpenSweep window, if any ({pid, port, token})."""
    try:
        info = json.loads((monitor.config_dir() / "app.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        os.kill(int(info["pid"]), 0)
    except (OSError, ValueError, KeyError):
        return None
    return info


def _bundle() -> str | None:
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    for p in exe.parents:
        if p.suffix == ".app":
            return str(p)
    return None


def show_running(page: str = "") -> bool:
    """Bring the already open OpenSweep window to the front (at `page`). False if there isn't one."""
    running = app_info()
    if not running:
        return False
    import urllib.request

    def post(path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{running['port']}{path}", data=json.dumps(body).encode(),
                                     headers={"X-Token": running["token"], "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
    try:
        post("/api/app/show", {})
        if page:
            post("/api/nav", {"page": page})   # the window polls for this
        return True
    except Exception:
        return False


def open_command(page: str = "") -> list[str]:
    """How to start a new OpenSweep window."""
    args = ["--page", page] if page else []
    b = _bundle() if core.OS == "mac" else None
    if b:
        # -n is essential: the background watcher is the same app, so a plain `open` would
        # only "activate" the invisible watcher and nothing would appear.
        cmd = ["open", "-n"]
        try:
            import pwd
            if os.environ.get("HOME") and os.environ["HOME"] != pwd.getpwuid(os.getuid()).pw_dir:
                cmd += ["--env", "HOME=" + os.environ["HOME"]]   # keep test runs in their own folder
        except (ImportError, KeyError):
            pass
        return cmd + [b] + (["--args"] + args if args else [])
    exe = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).resolve().parents[1] / "run.py")]
    return exe + args


def open_app(page: str = "") -> None:
    if show_running(page):
        return
    subprocess.Popen(open_command(page), start_new_session=core.OS != "windows",
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --------------------------------------------------------------------------- #
# Hosting: run the monitor loop in a thread and the icon on the main thread
# --------------------------------------------------------------------------- #

def available() -> bool:
    if core.OS == "mac":
        try:
            import AppKit  # noqa: F401
            import WebKit  # noqa: F401
            return True
        except ImportError:
            return False
    try:
        import pystray  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except ImportError:
        return False


def run(monitor_loop) -> None:
    """Run monitor_loop (blocking) in a thread and the menu bar/tray icon here.
    Exits when monitor_loop returns. Falls back to running monitor_loop directly."""
    if not available():
        monitor_loop()
        return
    if core.OS == "mac":
        _run_mac(monitor_loop)
    else:
        _run_tray(monitor_loop)


def _run_mac(monitor_loop) -> None:
    import objc
    from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSImage, NSPopover,
                        NSStatusBar, NSVariableStatusItemLength, NSViewController)
    from Foundation import NSObject, NSTimer, NSMakeRect, NSMakeSize
    from PyObjCTools import AppHelper
    from WebKit import WKUserContentController, WKWebView, WKWebViewConfiguration

    sampler = Sampler()
    WKHandler = objc.protocolNamed("WKScriptMessageHandler")

    class Controller(NSObject, protocols=[WKHandler]):
        def setup(self):
            self.item = None
            self.popover = NSPopover.alloc().init()
            self.popover.setBehavior_(1)  # transient: closes when you click elsewhere
            self.popover.setAnimates_(True)
            try:  # dark popover so its edge and arrow match the dark quick view
                from AppKit import NSAppearance
                self.popover.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua"))
            except Exception:
                pass
            cfg = WKWebViewConfiguration.alloc().init()
            ucc = WKUserContentController.alloc().init()
            ucc.addScriptMessageHandler_name_(self, "opensweep")
            cfg.setUserContentController_(ucc)
            self.web = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, 330, 520), cfg)
            try:
                self.web.setValue_forKey_(False, "drawsBackground")
            except Exception:
                pass
            html = (UI_DIR / "quick.html").read_text(encoding="utf-8")
            self.web.loadHTMLString_baseURL_(html, None)
            vc = NSViewController.alloc().init()
            vc.setView_(self.web)
            self.popover.setContentViewController_(vc)
            self.popover.setContentSize_(NSMakeSize(330, 520))
            self.last_title = None
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(2.0, self, "tick:", None, True)
            self.sync()
            sampler.refresh_health(force=True)
            return self

        def sync(self):
            """Show or hide the icon to match the setting."""
            want = monitor.load_settings().get("menubar_icon", True)
            if want and self.item is None:
                self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
                img = NSImage.alloc().initWithContentsOfFile_(str(UI_DIR / "menubar.png"))
                hi = UI_DIR / "menubar@2x.png"
                if hi.exists():
                    img = NSImage.alloc().initWithContentsOfFile_(str(hi))
                    img.setSize_(NSMakeSize(18, 18))
                img.setTemplate_(True)
                btn = self.item.button()
                btn.setImage_(img)
                btn.setImagePosition_(2)  # image left of the title
                btn.setToolTip_("OpenSweep")
                btn.setTarget_(self)
                btn.setAction_("toggle:")
                self.last_title = None
                self.update_title()
            elif not want and self.item is not None:
                if self.popover.isShown():
                    self.popover.performClose_(None)
                NSStatusBar.systemStatusBar().removeStatusItem_(self.item)
                self.item = None

        def update_title(self):
            """Work out the text next to the icon off the main thread, so the menu bar
            never waits on disk or process calls when the computer is struggling."""
            if self.item is None or getattr(self, "_title_busy", False):
                return
            self._title_busy = True

            def work():
                title = self.last_title or ""
                try:
                    s = monitor.load_settings()
                    from . import memory
                    if memory.status(light=True)["pressure"] == "critical":
                        title = " Memory full"
                    else:
                        ds = monitor.drives(s["watch_all_drives"])
                        for d in ds:
                            d["level"] = monitor.level(d, s)
                        w = worst_drive(ds)
                        title = f" {short(w['free'])}" if w else ""
                except Exception:
                    pass
                finally:
                    self._title_busy = False

                def apply():
                    if self.item is not None and title != self.last_title:
                        self.item.button().setTitle_(title)
                        self.last_title = title
                AppHelper.callAfter(apply)
            threading.Thread(target=work, daemon=True).start()

        def toggle_(self, sender):
            if self.popover.isShown():
                self.popover.performClose_(sender)
                return
            sampler.refresh_health()
            self.push(fast=False)
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            self.popover.showRelativeToRect_ofView_preferredEdge_(sender.bounds(), sender, 1)

        def push(self, fast=True):
            """Sample on a background thread, then hand the numbers to the web view."""
            if getattr(self, "_push_busy", False):
                return
            self._push_busy = True

            def work():
                try:
                    js = "window.update(" + json.dumps(sampler.snapshot(fast=fast)) + ")"
                except Exception:
                    js = None
                finally:
                    self._push_busy = False
                if js:
                    AppHelper.callAfter(lambda: self.web.evaluateJavaScript_completionHandler_(js, None))
            threading.Thread(target=work, daemon=True).start()

        def tick_(self, timer):
            self._n = getattr(self, "_n", 0) + 1
            if self._n % 3 == 0:
                self.sync()
            if self.item is not None and self.popover.isShown():
                self.push(fast=self._n % 5 != 0)
            elif self._n % 30 == 0:  # once a minute when closed
                self.update_title()
                sampler.refresh_health()

        def applicationShouldHandleReopen_hasVisibleWindows_(self, sender, visible):
            """Double-clicking OpenSweep while only the watcher runs lands here: open the real app."""
            threading.Thread(target=open_app, daemon=True).start()
            return False

        def userContentController_didReceiveScriptMessage_(self, ucc, message):
            try:
                body = message.body()
                action, page = str(body["action"]), str(body["page"])
                item_id = str(body.get("id", "") or "")
            except Exception:
                return
            if action == "open":
                self.popover.performClose_(None)
                threading.Thread(target=open_app, args=(page,), daemon=True).start()
            elif action == "memsheet":
                threading.Thread(target=mem_list, daemon=True).start()
            elif action == "memquit" and item_id:
                threading.Thread(target=mem_quit, args=(item_id,), daemon=True).start()
            elif action == "purge":
                threading.Thread(target=mem_purge, daemon=True).start()
            elif action == "quit":
                # A normal exit: launchd won't restart it; it comes back at the next login
                # or the next time OpenSweep is opened.
                self.popover.performClose_(None)
                NSApplication.sharedApplication().terminate_(None)

    # Helpers for the Refresh memory sheet. Plain functions, not methods: PyObjC would
    # treat methods on the controller as Objective-C selectors.
    def js(code):
        AppHelper.callAfter(lambda: ctl.web.evaluateJavaScript_completionHandler_(code, None))

    def mem_list():
        """The panel's Refresh memory sheet: the biggest apps you can quit."""
        from . import memory
        try:
            st = memory.status(light=True)
            apps = [a for a in memory.top_apps(15) if not a["protected"]][:5]
            js("window.showMem(" + json.dumps({"pressure": st["pressure"], "used": st["used"],
                                                    "total": st["total"], "apps": apps}) + ")")
        except Exception as e:
            js("window.memResult(" + json.dumps(f"Couldn't read memory: {e}") + ")")

    def mem_quit(item_id):
        from . import memory
        try:
            r = memory.quit_apps([item_id])
            parts = []
            if r["quit"]:
                parts.append(f"Quit {', '.join(r['quit'])}, freeing {short(r['freed'])}.")
            if r["still_open"]:
                parts.append(f"{', '.join(r['still_open'])} is still open, maybe asking whether to save.")
            if r["needs_permission"]:
                parts.append(f"macOS didn't let OpenSweep quit {', '.join(r['needs_permission'])}. "
                             "Allow it in System Settings › Privacy & Security › Automation.")
            if r["refused"]:
                parts.append("That app changed or is protected; refresh and try again.")
            msg = " ".join(parts) or "Nothing changed."
        except Exception as e:
            msg = f"Couldn't quit it: {e}"
        js("window.memResult(" + json.dumps(msg) + ")")
        mem_list()

    def mem_purge():
        from . import memory
        try:
            r = memory.clear_cache()
            msg = f"Cache cleared: {short(r['freed'])} more memory available right now."
        except Exception as e:
            msg = str(e)
        js("window.memResult(" + json.dumps(msg) + ")")
        mem_list()


    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # no Dock icon
    ctl = Controller.alloc().init().setup()
    app.setDelegate_(ctl)   # for applicationShouldHandleReopen

    selftest = os.environ.get("OPENSWEEP_MENUBAR_SELFTEST")
    if selftest:  # for automated checks: open the quick view, record what it shows, quit
        def run_test():
            time.sleep(3)
            AppHelper.callAfter(lambda: ctl.toggle_(ctl.item.button()) if ctl.item else None)
            time.sleep(3)
            mem_list()   # fill the Refresh memory sheet too
            time.sleep(3)
            result = {}

            def read():
                result["icon"] = ctl.item is not None and bool(ctl.item.isVisible())
                result["shown"] = bool(ctl.popover.isShown())

                def got(value, err):
                    result["page"] = str(value) if value is not None else f"error: {err}"
                    Path(selftest).write_text(json.dumps(result), encoding="utf-8")
                    app.terminate_(None)
                ctl.web.evaluateJavaScript_completionHandler_(
                    "[document.getElementById('verdict').textContent, document.getElementById('drives').innerText,"
                    " document.getElementById('mem').textContent + document.getElementById('memp').textContent,"
                    " document.getElementById('cpu').textContent, document.getElementById('temp').textContent,"
                    " document.getElementById('down').textContent, document.getElementById('swapw').textContent,"
                    " document.getElementById('freemem').textContent, document.querySelectorAll('#mlist .mrow').length + ' rows'].join(' | ')", got)
            AppHelper.callAfter(read)
        threading.Thread(target=run_test, daemon=True).start()

    def loop():
        try:
            monitor_loop()
        finally:
            AppHelper.callAfter(app.terminate_, None)
    threading.Thread(target=loop, daemon=True).start()
    AppHelper.runEventLoop()
    del ctl


def _run_tray(monitor_loop) -> None:
    import pystray
    from PIL import Image

    sampler = Sampler()
    sampler.refresh_health(force=True)
    VERD = {"good": "Good", "attention": "Worth a look", "act": "Needs attention"}

    def lines():
        snap = sampler.snapshot(fast=True)
        out = [f"{d['name']}: {short(d['free'])} free" for d in snap["drives"]]
        m = snap["memory"]
        if m.get("total"):
            out.append(f"Memory: {round(100 * m['used'] / m['total'])}% used")
        if snap.get("health"):
            out.append("Health: " + VERD.get(snap["health"]["verdict"], "—"))
            recs = snap["health"]["recommendations"]
            if recs:
                out.append(recs[0]["title"])
        return out

    def info_item(i):
        return pystray.MenuItem(lambda item: (lines() + [""] * 8)[i], None, enabled=False,
                                visible=lambda item: len(lines()) > i)

    menu = pystray.Menu(*[info_item(i) for i in range(7)], pystray.Menu.SEPARATOR,
                        pystray.MenuItem("Smart Scan", lambda: open_app("home!run")),
                        pystray.MenuItem("Open OpenSweep", lambda: open_app(""), default=True),
                        pystray.MenuItem("Settings", lambda: open_app("care")))
    icon = pystray.Icon("OpenSweep", Image.open(UI_DIR / "tray.png"), "OpenSweep", menu)

    def loop():
        try:
            monitor_loop()
        finally:
            icon.stop()

    def setup(ic):
        ic.visible = monitor.load_settings().get("menubar_icon", True)
        threading.Thread(target=loop, daemon=True).start()

        def watch():
            while True:
                time.sleep(10)
                want = monitor.load_settings().get("menubar_icon", True)
                if ic.visible != want:
                    ic.visible = want
                if want:
                    ds = sampler.snapshot(fast=True)["drives"]
                    w = worst_drive(ds)
                    ic.title = f"OpenSweep · {w['name']} {short(w['free'])} free" if w else "OpenSweep"
                    sampler.refresh_health()
        threading.Thread(target=watch, daemon=True).start()

    icon.run(setup=setup)
