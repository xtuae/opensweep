"""
Demo server: serves the real OpenSweep interface with made-up sample data.

Used to take website screenshots without exposing anyone's real files,
user name, apps or network details. Nothing on disk is scanned or changed.

    python3 tools/demo_server.py --port 8770
"""

import json
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import server  # noqa: E402

GB, MB, KB = 1024 ** 3, 1024 ** 2, 1024
H = "/Users/alex"
NOW = 1795900000


def items(base, pairs):
    return [{"path": f"{base}/{n}", "name": n, "size": int(s), "mtime": NOW - 86400 * 3} for n, s in pairs]


JUNK = [
    {"id": "user_cache", "name": "App caches", "desc": "Temporary data apps rebuild automatically.", "default": True, "error": None,
     "items": items(f"{H}/Library/Caches", [("com.spotify.client", 1.31 * GB), ("Homebrew", 612 * MB), ("com.figma.Desktop", 388 * MB),
                                             ("pip", 241 * MB), ("com.tinyspeck.slackmacgap", 198 * MB), ("node-gyp", 64 * MB)])},
    {"id": "browser_cache", "name": "Browser caches", "desc": "Cached web pages and images. History, passwords and cookies are NOT touched.",
     "default": True, "error": None, "items": items(f"{H}/Library/Caches/Google", [("Chrome", 846 * MB)])},
    {"id": "logs", "name": "Log files", "desc": "Diagnostic logs written by apps.", "default": True, "error": None,
     "items": items(f"{H}/Library/Logs", [("Zoom", 92 * MB), ("JetBrains", 57 * MB), ("Adobe", 31 * MB)])},
    {"id": "temp", "name": "Temporary files", "desc": "Temp files untouched for 24 hours.", "default": True, "error": None,
     "items": items("/private/var/folders/tmp", [("TemporaryItems", 133 * MB), ("com.apple.installer.xyz", 48 * MB)])},
    {"id": "crash", "name": "Crash reports", "desc": "Old crash and diagnostic reports.", "default": True, "error": None,
     "items": items(f"{H}/Library/Logs/DiagnosticReports", [("Figma-2026-11-02.ips", 2.1 * MB)])},
    {"id": "xcode", "name": "Developer junk", "desc": "Xcode DerivedData, simulator caches, npm/yarn/gradle caches.", "default": False, "error": None,
     "items": items(f"{H}/Library/Developer/Xcode/DerivedData", [("MyApp-abcdef", 3.4 * GB), ("Widgets-ghijkl", 1.2 * GB)])},
    {"id": "ios_updates", "name": "Old device updates", "desc": "Downloaded iPhone/iPad software update files.", "default": False, "error": None,
     "items": items(f"{H}/Library/iTunes/iPhone Software Updates", [("iPhone_18.1_Restore.ipsw", 7.8 * GB)])},
    {"id": "trash", "name": "Trash", "desc": "Files already in your Trash (permanently erased).", "default": False, "error": None,
     "items": items(f"{H}/.Trash", [("old-project.zip", 920 * MB)])},
]
for c in JUNK:
    c["size"] = sum(i["size"] for i in c["items"])

SPACE = {"path": H, "parent": "/Users", "children": [
    {"path": f"{H}/{n}", "name": n, "size": int(s), "files": f, "dir": d} for n, s, f, d in [
        ("Library", 61 * GB, 412000, True), ("Movies", 48 * GB, 212, True), ("Pictures", 37 * GB, 23110, True),
        ("Developer", 22 * GB, 318000, True), ("Downloads", 14 * GB, 960, True), ("Documents", 9.2 * GB, 7400, True),
        ("Music", 6.1 * GB, 3100, True), ("Desktop", 3.4 * GB, 410, True), ("Applications", 1.8 * GB, 9000, True),
        ("Public", 12 * MB, 4, True), ("notes.txt", 24 * KB, 1, False)]]}
SPACE["total"] = sum(c["size"] for c in SPACE["children"])

LARGE = [{"path": f"{H}/{p}", "name": p.rsplit("/", 1)[-1], "size": int(s), "mtime": NOW - 86400 * d, "atime": NOW, "kind": k}
         for p, s, d, k in [("Movies/Wedding-4K-master.mov", 18.4 * GB, 410, "video"), ("Downloads/ubuntu-24.04-desktop.iso", 5.9 * GB, 220, "installer"),
                            ("Movies/Screen Recording 2025-03-11.mov", 3.2 * GB, 260, "video"), ("Documents/Archive/photos-2019.zip", 2.7 * GB, 900, "archive"),
                            ("Downloads/Xcode_17.xip", 2.4 * GB, 120, "installer"), ("Music/Logic/Session-final.logicx", 1.1 * GB, 70, "audio"),
                            ("Pictures/Export/panorama.tif", 640 * MB, 30, "image"), ("Documents/Q3-board-deck.key", 410 * MB, 12, "document")]]

DUPES = [{"hash": "a", "size": int(s), "wasted": int(s) * (len(fs) - 1),
          "files": [{"path": f"{H}/{f}", "name": f.rsplit("/", 1)[-1], "mtime": NOW - 86400 * (400 - i * 90)} for i, f in enumerate(fs)]}
         for s, fs in [(1.6 * GB, ["Movies/Holiday.mp4", "Downloads/Holiday.mp4", "Desktop/Holiday copy.mp4"]),
                       (312 * MB, ["Downloads/Brand-assets.zip", "Documents/Brand-assets.zip"]),
                       (24 * MB, ["Pictures/IMG_2210.HEIC", "Downloads/IMG_2210.HEIC"])]]

APPS = [{"id": f"/Applications/{n}.app", "name": n, "version": v, "bundle": "", "size": int(s), "path": f"/Applications/{n}.app", "kind": "mac"}
        for n, v, s in [("Xcode", "17.1", 11.8 * GB), ("Final Cut Pro", "11.0", 5.2 * GB), ("Docker", "4.36", 2.1 * GB), ("Figma", "126.4", 640 * MB),
                        ("Slack", "4.41", 512 * MB), ("Spotify", "1.2.50", 401 * MB), ("Zoom", "6.3", 288 * MB), ("VLC", "3.0.21", 190 * MB)]]

STARTUP = [{"id": f"s{i}", "name": n, "command": c, "scope": sc, "enabled": e, "editable": ed} for i, (n, c, sc, e, ed) in enumerate([
    ("com.spotify.webhelper", "/Applications/Spotify.app/Contents/MacOS/SpotifyWebHelper", "You", True, True),
    ("us.zoom.updater", "/Library/Application Support/zoom.us/ZoomUpdater", "You", True, True),
    ("com.docker.helper", "/Applications/Docker.app/Contents/MacOS/com.docker.helper", "All users", True, False),
    ("com.adobe.ccxprocess", "/Applications/Utilities/Adobe Creative Cloud/CCXProcess", "You", False, True)])]

HEALTH = {"verdict": "attention", "checked": NOW, "summary": {}, "recommendations": [
    {"id": "junk", "level": "warn", "title": "3.96 GB of junk", "text": "Caches, logs and temporary files that are safe to delete. Apps rebuild what they need.", "page": "junk", "label": "Review junk", "size": 0, "items": []},
    {"id": "installers", "level": "tip", "title": "8.3 GB of old installers in Downloads", "text": "2 installer files you probably already used, such as ubuntu-24.04-desktop.iso, Xcode_17.xip.", "page": "large", "label": "Review in Large files", "size": 0,
     "items": [{"name": "ubuntu-24.04-desktop.iso", "size": int(5.9 * GB)}, {"name": "Xcode_17.xip", "size": int(2.4 * GB)}]},
    {"id": "unused_apps", "level": "tip", "title": "3 apps not opened in 6 months", "text": "Final Cut Pro, Docker, VLC. Uninstall the ones you don't need.", "page": "apps", "label": "Review apps", "size": 0,
     "items": [{"name": "Final Cut Pro", "size": 0, "last_used": NOW - 86400 * 410}, {"name": "Docker", "size": 0, "last_used": NOW - 86400 * 260}, {"name": "VLC", "size": 0, "last_used": NOW - 86400 * 200}]}]}

def _pi(kind, name, path, prog="", flags=(), **kw):
    text = {"known": "Matches the name of a known adware family", "odd_location": "Runs from a temporary, shared or hidden folder",
            "unsigned": "The program isn't signed by its developer", "search_override": "Replaces your search engine, homepage or new-tab page",
            "not_store": "Wasn't installed from the browser's extension store"}
    return {"id": f"{kind}:{path}", "kind": kind, "name": name, "path": path, "program": prog, "flags": list(flags),
            "reasons": [text[f] for f in flags], "removable": kw.pop("removable", False), **kw}


PROTECT = {
    "status": [
        {"id": "gatekeeper", "name": "Gatekeeper", "state": "on", "detail": "Checks apps before they open", "advice": ""},
        {"id": "sip", "name": "System Integrity Protection", "state": "on", "detail": "System files can't be changed, even by admin apps", "advice": ""},
        {"id": "firewall", "name": "Firewall", "state": "off", "detail": "Incoming connections aren't filtered", "advice": "System Settings › Network › Firewall"},
        {"id": "filevault", "name": "FileVault disk encryption", "state": "on", "detail": "Your disk is encrypted", "advice": ""},
        {"id": "xprotect", "name": "XProtect malware list", "state": "on", "detail": "Version 5377, updated 6 days ago", "advice": ""},
        {"id": "secupdates", "name": "Automatic security responses", "state": "on", "detail": "Apple's malware definitions install by themselves", "advice": ""}],
    "startup": [
        _pi("launch", "com.searchhelper.agent", f"{H}/Library/LaunchAgents/com.searchhelper.agent.plist",
            f"{H}/Library/Application Support/.sh/searchmine", ["known", "odd_location", "unsigned"], scope="You", signed="unsigned", signer="", removable=True),
        _pi("launch", "com.spotify.webhelper", f"{H}/Library/LaunchAgents/com.spotify.webhelper.plist",
            "/Applications/Spotify.app/Contents/MacOS/SpotifyWebHelper", scope="You", signed="signed", signer="Developer ID Application: Spotify (2FNC3A47ZF)", removable=True),
        _pi("launch", "com.docker.helper", "/Library/LaunchDaemons/com.docker.helper.plist",
            "/Applications/Docker.app/Contents/MacOS/com.docker.helper", scope="System", signed="signed", signer="Developer ID Application: Docker Inc (9BNSXJN65R)"),
        _pi("launch", "us.zoom.updater", f"{H}/Library/LaunchAgents/us.zoom.updater.plist",
            "/Library/Application Support/zoom.us/ZoomUpdater.app/Contents/MacOS/ZoomUpdater", scope="You", signed="signed", signer="Developer ID Application: Zoom Video Communications, Inc.", removable=True)],
    "extensions": [
        _pi("extension", "Search Plus", f"{H}/Library/Application Support/Google/Chrome/Default/Extensions/abc", "Chrome · Default",
            ["search_override", "not_store"], browser="Chrome"),
        _pi("extension", "uBlock Origin", f"{H}/Library/Application Support/Google/Chrome/Default/Extensions/cjp", "Chrome · Default", browser="Chrome"),
        _pi("extension", "1Password", f"{H}/Library/Application Support/Google/Chrome/Default/Extensions/aeb", "Chrome · Default", browser="Chrome")],
    "settings": [_pi("hosts", "Hosts file", "/etc/hosts", "2 custom entries, 2 blocking")],
    "errors": {}, "flagged": 2}

RESULTS = {
    "health": HEALTH, "protect": PROTECT, "junk": JUNK, "space": SPACE, "large": LARGE, "dupes": DUPES, "apps": APPS,
    "speed": {"download": 487.3, "upload": 92.6, "ping": 11.4, "jitter": 1.8, "verdict": "Great for 4K streaming, gaming and video calls", "server": "speed.cloudflare.com"},
    "dns": {"results": [{"name": "Cloudflare", "ip": "1.1.1.1", "ms": 9.8, "ok": 6, "current": False},
                        {"name": "Google", "ip": "8.8.8.8", "ms": 14.2, "ok": 6, "current": False},
                        {"name": "Quad9", "ip": "9.9.9.9", "ms": 18.9, "ok": 6, "current": False},
                        {"name": "Your current DNS (192.168.1.1)", "ip": "192.168.1.1", "ms": 41.5, "ok": 6, "current": True},
                        {"name": "OpenDNS", "ip": "208.67.222.222", "ms": 46.0, "ok": 6, "current": False}]},
}
SYSTEM = {"os": "mac", "os_pretty": "macOS 26.1", "hostname": "MacBook-Pro", "cpu_count": 10, "arch": "arm64",
          "disk": {"total": 494 * GB, "used": 371 * GB, "free": 123 * GB}, "memory": {"total": 16 * GB, "used": 9.4 * GB},
          "load": 2.1, "home": H, "version": "1.3.2"}
LOCATIONS = [{"id": "home", "name": "Home folder", "path": H, "kind": "home", "total": 494 * GB, "free": 123 * GB},
             {"id": "/system/volumes/data", "name": "Macintosh HD", "path": "/System/Volumes/Data", "kind": "system", "total": 494 * GB, "free": 123 * GB},
             {"id": "/volumes/archive", "name": "Archive SSD", "path": "/Volumes/Archive SSD", "kind": "drive", "total": 2000 * GB, "free": 1310 * GB},
             {"id": "/volumes/camera", "name": "CAMERA", "path": "/Volumes/CAMERA", "kind": "drive", "total": 256 * GB, "free": 9 * GB}]
NETINFO = {"local_ip": "192.168.1.24", "hostname": "MacBook-Pro",
           "wifi": {"ssid": "Home Wi-Fi", "signal": -52, "noise": -94, "rate": 1200, "band": "5GHz", "channel": 44, "interface": "en0"}, "tips": []}


class Demo(server.Handler):
    def _json(self, obj):
        return self._send(200, obj)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            html = (server.UI_DIR / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", server.TOKEN)
            # Screenshots: no animations, so gauges show their final state instantly.
            html = html.replace("</style>", "*,*::before,*::after{transition:none!important;animation-duration:0s!important}</style>", 1)
            q = self.path.split("?", 1)[1] if "?" in self.path else ""
            m = __import__("re").search(r"scroll=([a-z]+)", q)
            if m:
                html = html.replace("</body>", f"<script>setTimeout(()=>{{const t=document.getElementById('{m.group(1)}');if(t)document.getElementById('main').scrollTop=t.offsetTop-24;}},1800)</script></body>", 1)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if p.startswith("/api/") and self._authed():
            if p == "/api/system":
                return self._json(SYSTEM)
            if p == "/api/locations":
                return self._json(LOCATIONS)
            if p == "/api/startup":
                return self._json(STARTUP)
            if p == "/api/ping":
                return self._json({"ok": True})
            if p.startswith("/api/job/"):
                kind = p.rsplit("/", 1)[1]
                return self._json({"id": kind, "kind": kind, "status": "done", "progress": 1, "message": "Done",
                                   "result": RESULTS.get(kind), "error": None})
        return super().do_GET()

    def do_POST(self):
        p = self.path.split("?")[0]
        if not self._authed():
            return self._send(401, {"error": "unauthorized"})
        self._json_body()
        jobs = {"/api/scan/junk": "junk", "/api/scan/space": "space", "/api/scan/large": "large", "/api/scan/duplicates": "dupes",
                "/api/scan/apps": "apps", "/api/net/speed": "speed", "/api/net/dns": "dns", "/api/scan/health": "health", "/api/scan/protect": "protect"}
        if p in jobs:
            return self._json({"job": jobs[p]})
        if p == "/api/net/info":
            return self._json(NETINFO)
        return self._json({"ok": True})  # every action is a no-op in demo mode


if __name__ == "__main__":
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8770
    print(f"OpenSweep demo at http://127.0.0.1:{port}/")
    ThreadingHTTPServer(("127.0.0.1", port), Demo).serve_forever()
