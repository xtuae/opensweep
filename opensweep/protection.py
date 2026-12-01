"""
Protection: how well the system protects itself, and a check for adware, spyware and
browser hijackers.

Nearly all adware has to do one of two things to work: start again by itself after a
restart, or take over the browser. So instead of guessing at file contents, we list
everything that starts by itself or changes browser/network settings, and flag items
with concrete, explainable warning signs:

* the program isn't signed, or its signature is broken
* the program runs from a temporary, shared or hidden folder
* the program it points to no longer exists
* the name matches a known adware family
* a browser extension replaces your search engine or homepage, controls the proxy,
  or wasn't installed from the browser's store
* the browser or network is configured by a policy, proxy or hosts-file redirect

Nothing is flagged without a reason the user can read. Nothing is removed automatically:
only per-user startup files can be moved to the Trash (restorable); everything else is
shown in Finder/Explorer with advice. Everything works offline.
"""

from __future__ import annotations

import glob
import json
import os
import plistlib
import re
import subprocess
from pathlib import Path

from . import core

# Name fragments of well-known macOS/Windows adware and potentially unwanted programs.
KNOWN_ADWARE = [
    "adload", "advancedmaccleaner", "bundlore", "conduit", "crossrider", "genieo", "installcore",
    "mackeeper", "mughthesec", "pirrit", "safefinder", "searchbaron", "searchmine", "searchpulse",
    "searchdaemon", "shlayer", "spigot", "vsearch", "weknow", "mplayerx", "mykotlerino",
    "operatorsearch", "searchmarquis", "chumsearch", "akamaihd-search", "browsing-secure",
]

FLAG_TEXT = {
    "unsigned": "The program isn't signed by its developer",
    "bad_signature": "The program's signature is broken or was changed",
    "odd_location": "Runs from a temporary, shared or hidden folder",
    "missing": "Points to a program that no longer exists",
    "known": "Matches the name of a known adware family",
    "search_override": "Replaces your search engine, homepage or new-tab page",
    "proxy": "Can route your web traffic through a proxy",
    "not_store": "Wasn't installed from the browser's extension store",
    "policy": "Browser settings are forced by a policy",
    "hosts_redirect": "Redirects a well-known website to another address",
    "proxy_set": "Your web traffic goes through a proxy",
    "profile": "A configuration profile can change system and browser settings",
    "unsigned_ext": "The extension isn't signed by the browser maker",
}

ODD_DIRS = ("/tmp/", "/private/tmp/", "/private/var/folders/", "/var/folders/", "/users/shared/",
            "\\appdata\\local\\temp\\", "\\windows\\temp\\", "\\users\\public\\", "\\programdata\\temp")
INTERPRETERS = {"sh", "bash", "zsh", "python", "python3", "perl", "ruby", "osascript", "node",
                "powershell.exe", "pwsh.exe", "wscript.exe", "cscript.exe", "cmd.exe", "mshta.exe", "rundll32.exe"}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _run(cmd: list[str], timeout: float = 20) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return -1, str(e)


def _ps_json(script: str, timeout: float = 60):
    code, out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                      script + " | ConvertTo-Json -Depth 4 -Compress"], timeout)
    try:
        return json.loads(out) if out.strip() else None
    except ValueError:
        return None


def known_adware(*texts: str) -> bool:
    t = " ".join(x for x in texts if x).lower().replace(" ", "")
    return any(k in t for k in KNOWN_ADWARE)


def odd_location(path: str) -> bool:
    if not path:
        return False
    p = path.replace("/", os.sep).lower() if core.OS == "windows" else path.lower()
    if any(d in p.replace("\\", "/") or d in p for d in ODD_DIRS):
        return True
    # hidden folder anywhere in the path (but not the program's own name)
    parts = Path(path).parts[:-1]
    return any(x.startswith(".") and x not in (".", "..") for x in parts)


def signature(path: str) -> dict:
    """{"state": signed|unsigned|invalid|unknown, "by": signer} for a program file."""
    if not path or not os.path.exists(path):
        return {"state": "unknown", "by": ""}
    if core.OS == "mac":
        target = path
        # check the app bundle when the program lives inside one
        m = re.match(r"(.+?\.app)/Contents/", path)
        if m:
            target = m.group(1)
        code, out = _run(["codesign", "-dv", "--verbose=2", target], 15)
        if "not signed at all" in out:
            return {"state": "unsigned", "by": ""}
        by = ""
        for line in out.splitlines():
            if line.startswith("Authority="):
                by = line.split("=", 1)[1]
                break
        vcode, vout = _run(["codesign", "--verify", "--strict", target], 30)
        if vcode != 0:
            return {"state": "invalid", "by": by}
        if not by and "Signature=adhoc" in out:
            # Homebrew tools and self-built apps are signed this way; not a warning sign by itself
            return {"state": "adhoc", "by": "ad-hoc (no developer identity)"}
        return {"state": "signed", "by": by}
    return {"state": "unknown", "by": ""}


def _win_signatures(paths: list[str]) -> dict:
    """Batch Authenticode check on Windows: {path: {state, by}}."""
    paths = [p for p in dict.fromkeys(paths) if p and os.path.exists(p)]
    if not paths:
        return {}
    lst = ",".join("'" + p.replace("'", "''") + "'" for p in paths)
    data = _ps_json(f"@({lst}) | ForEach-Object {{ $s = Get-AuthenticodeSignature -LiteralPath $_; "
                    f"[pscustomobject]@{{p=$_; s=[string]$s.Status; by=[string]$s.SignerCertificate.Subject}} }}", 120)
    if isinstance(data, dict):
        data = [data]
    out = {}
    for d in data or []:
        st = d.get("s", "")
        state = "signed" if st == "Valid" else "unsigned" if st == "NotSigned" else "invalid" if st in ("HashMismatch", "NotTrusted", "Incompatible") else "unknown"
        by = re.sub(r"^CN=([^,]+).*", r"\1", d.get("by") or "")
        out[d.get("p")] = {"state": state, "by": by}
    return out


def _program_of(args: list[str]) -> tuple[str, str]:
    """(program, script) — if the program is an interpreter, also the script it runs."""
    if not args:
        return "", ""
    prog = args[0]
    script = ""
    if os.path.basename(prog).lower() in INTERPRETERS:
        for a in args[1:]:
            if not a.startswith("-") and ("/" in a or "\\" in a):
                script = a
                break
    return prog, script


def _flags_for(name: str, prog: str, script: str, sig: dict, extra: str = "") -> list[str]:
    flags = []
    if known_adware(name, prog, script, extra):
        flags.append("known")
    target = script or prog
    if target and not os.path.exists(target):
        flags.append("missing")
    if odd_location(prog) or odd_location(script):
        flags.append("odd_location")
    if sig["state"] == "unsigned" and not script:
        flags.append("unsigned")
    if sig["state"] == "invalid":
        flags.append("bad_signature")
    return flags


def _item(kind: str, name: str, path: str, prog: str = "", flags=None, **kw) -> dict:
    flags = list(dict.fromkeys(flags or []))
    return {"id": f"{kind}:{path or name}", "kind": kind, "name": name, "path": path, "program": prog,
            "flags": flags, "reasons": [FLAG_TEXT[f] for f in flags], "removable": False, **kw}


# --------------------------------------------------------------------------- #
# 1. Protection status
# --------------------------------------------------------------------------- #

def _check(id_, name, state, detail, advice=""):
    return {"id": id_, "name": name, "state": state, "detail": detail, "advice": advice}


def status() -> list[dict]:
    if core.OS == "mac":
        return _status_mac()
    if core.OS == "windows":
        return _status_windows()
    return _status_linux()


def _status_mac() -> list[dict]:
    out = []
    _, s = _run(["spctl", "--status"])
    on = "enabled" in s
    out.append(_check("gatekeeper", "Gatekeeper", "on" if on else "off" if "disabled" in s else "unknown",
                      "Checks apps before they open" if on else "Apps aren't checked before they open",
                      "" if on else "Turn it back on in Terminal: sudo spctl --master-enable"))
    _, s = _run(["csrutil", "status"])
    on = "enabled" in s
    out.append(_check("sip", "System Integrity Protection", "on" if on else "off" if "disabled" in s else "unknown",
                      "System files can't be changed, even by admin apps" if on else "System files can be changed",
                      "" if on else "Re-enable it from Recovery: csrutil enable"))
    _, s = _run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"])
    on = "enabled" in s.lower()
    out.append(_check("firewall", "Firewall", "on" if on else "off" if "disabled" in s.lower() else "unknown",
                      "Blocks unwanted incoming connections" if on else "Incoming connections aren't filtered",
                      "" if on else "System Settings › Network › Firewall"))
    _, s = _run(["fdesetup", "status"])
    on = "On" in s and "Off" not in s
    out.append(_check("filevault", "FileVault disk encryption", "on" if on else "off" if "Off" in s else "unknown",
                      "Your disk is encrypted" if on else "Anyone with your Mac can read the disk",
                      "" if on else "System Settings › Privacy & Security › FileVault"))
    xp = "/Library/Apple/System/Library/CoreServices/XProtect.bundle/Contents/Info.plist"
    try:
        with open(xp, "rb") as f:
            ver = plistlib.load(f).get("CFBundleShortVersionString", "?")
        age = (__import__("time").time() - os.path.getmtime(xp)) / 86400
        st = "on" if age < 45 else "warn"
        out.append(_check("xprotect", "XProtect malware list", st,
                          f"Version {ver}, updated {int(age)} days ago",
                          "" if st == "on" else "Turn on “Install Security Responses and system files” in Software Update"))
    except OSError:
        out.append(_check("xprotect", "XProtect malware list", "unknown", "Couldn't read its version"))
    try:
        with open("/Library/Preferences/com.apple.SoftwareUpdate.plist", "rb") as f:
            su = plistlib.load(f)
        on = su.get("CriticalUpdateInstall", True) and su.get("ConfigDataInstall", True)
        out.append(_check("secupdates", "Automatic security responses", "on" if on else "off",
                          "Apple's malware definitions install by themselves" if on else "Malware definitions don't update by themselves",
                          "" if on else "System Settings › General › Software Update › Automatic Updates"))
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    return out


def _status_windows() -> list[dict]:
    out = []
    mp = _ps_json("Get-MpComputerStatus | Select-Object AMServiceEnabled,AntivirusEnabled,RealTimeProtectionEnabled,"
                  "AntivirusSignatureAge,QuickScanAge,FullScanAge,AntivirusSignatureVersion")
    if isinstance(mp, dict):
        on = mp.get("AntivirusEnabled") and mp.get("RealTimeProtectionEnabled")
        out.append(_check("defender", "Microsoft Defender", "on" if on else "off",
                          "Real-time protection is on" if on else "Real-time protection is off",
                          "" if on else "Windows Security › Virus & threat protection"))
        age = mp.get("AntivirusSignatureAge")
        if age is not None:
            out.append(_check("definitions", "Virus definitions", "on" if age <= 3 else "warn",
                              f"Version {mp.get('AntivirusSignatureVersion', '?')}, {age} day(s) old",
                              "" if age <= 3 else "Windows Security › Virus & threat protection › Check for updates"))
        q = mp.get("QuickScanAge")
        if q is not None:
            out.append(_check("lastscan", "Last Defender scan", "on" if q <= 14 else "warn",
                              f"{q} day(s) ago" if q < 10000 else "Never", "" if q <= 14 else "Run a quick scan below"))
    else:
        out.append(_check("defender", "Microsoft Defender", "unknown",
                          "Couldn't read Defender's status (another antivirus may be in charge)"))
    fw = _ps_json("Get-NetFirewallProfile | Select-Object Name,Enabled")
    if isinstance(fw, dict):
        fw = [fw]
    if fw:
        off = [p["Name"] for p in fw if not p.get("Enabled")]
        out.append(_check("firewall", "Windows Firewall", "off" if off else "on",
                          "On for all networks" if not off else "Off for: " + ", ".join(off),
                          "" if not off else "Windows Security › Firewall & network protection"))
    return out


def _status_linux() -> list[dict]:
    out = []
    import shutil
    if shutil.which("ufw"):
        code, s = _run(["ufw", "status"])
        state = "on" if "active" in s and "inactive" not in s else "off" if "inactive" in s else "unknown"
        out.append(_check("firewall", "Firewall (ufw)", state, s.splitlines()[0] if s else "Needs admin rights to check"))
    else:
        out.append(_check("firewall", "Firewall", "unknown", "ufw isn't installed; check your distribution's firewall"))
    if shutil.which("clamscan"):
        out.append(_check("clamav", "ClamAV", "on", "Installed"))
    return out


# --------------------------------------------------------------------------- #
# 2. Things that start by themselves
# --------------------------------------------------------------------------- #

def _launchd_dirs() -> list[tuple[Path, str, bool]]:
    return [(core.HOME / "Library" / "LaunchAgents", "You", True),
            (Path("/Library/LaunchAgents"), "All users", False),
            (Path("/Library/LaunchDaemons"), "System", False)]


def _startup_mac(sig=signature) -> list[dict]:
    items = []
    for d, scope, user in _launchd_dirs():
        try:
            files = sorted(p for p in d.iterdir() if p.suffix == ".plist")
        except OSError:
            continue
        for p in files:
            try:
                with open(p, "rb") as f:
                    pl = plistlib.load(f)
            except Exception:
                items.append(_item("launch", p.stem, str(p), "", [], scope=scope, note="Unreadable file"))
                continue
            label = str(pl.get("Label", p.stem))
            if label.startswith("com.apple."):
                continue
            args = pl.get("ProgramArguments") or ([pl["Program"]] if pl.get("Program") else [])
            args = [str(a) for a in args]
            if pl.get("Program") and args and args[0] != pl["Program"]:
                args = [str(pl["Program"])] + args[1:]
            prog, script = _program_of(args)
            s = sig(prog) if prog and not script else {"state": "unknown", "by": ""}
            flags = _flags_for(label, prog, script, s)
            it = _item("launch", label, str(p), " ".join(args)[:400], flags, scope=scope,
                       signed=s["state"], signer=s["by"], removable=user)
            items.append(it)
    return items


def _startup_windows() -> list[dict]:
    import winreg
    items, progs = [], []
    keys = [(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "You"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\RunOnce", "You"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "All users"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "All users")]
    raw = []
    for hive, key, scope in keys:
        try:
            with winreg.OpenKey(hive, key) as k:
                i = 0
                while True:
                    try:
                        name, val, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    raw.append(("run", name, f"{key}\\{name}", str(val), scope))
        except OSError:
            pass
    tasks = _ps_json("Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\\Microsoft\\*' -and $_.State -ne 'Disabled' } | "
                     "ForEach-Object { [pscustomobject]@{n=$_.TaskName; p=$_.TaskPath; e=($_.Actions | Select-Object -First 1).Execute; a=($_.Actions | Select-Object -First 1).Arguments} }", 90)
    if isinstance(tasks, dict):
        tasks = [tasks]
    for t in tasks or []:
        raw.append(("task", t.get("n", ""), (t.get("p") or "") + (t.get("n") or ""), f'"{t.get("e") or ""}" {t.get("a") or ""}', "Scheduled task"))
    for kind, name, path, cmd, scope in raw:
        args = _split_cmd(os.path.expandvars(cmd))
        prog, script = _program_of(args)
        progs.append(prog)
        raw_item = (kind, name, path, cmd, scope, prog, script)
        items.append(raw_item)
    sigs = _win_signatures([x[5] for x in items])
    out = []
    for kind, name, path, cmd, scope, prog, script in items:
        s = sigs.get(prog, {"state": "unknown", "by": ""})
        out.append(_item(kind, name, path, cmd[:400], _flags_for(name, prog, script, s), scope=scope,
                         signed=s["state"], signer=s["by"]))
    return out


def _split_cmd(cmd: str) -> list[str]:
    cmd = cmd.strip()
    if cmd.startswith('"'):
        end = cmd.find('"', 1)
        first, rest = cmd[1:end], cmd[end + 1:]
    else:
        m = re.match(r"(.+?\.(?:exe|bat|cmd|vbs|js|ps1|com))(\s|$)(.*)", cmd, re.I)
        first, rest = (m.group(1), m.group(3)) if m else (cmd.split(" ")[0], " ".join(cmd.split(" ")[1:]))
    return [first] + [a.strip('"') for a in re.findall(r'"[^"]*"|\S+', rest)]


def _startup_linux() -> list[dict]:
    items = []
    d = core.env_path("XDG_CONFIG_HOME", core.HOME / ".config") / "autostart"
    for p in sorted(d.glob("*.desktop")) if d.exists() else []:
        try:
            txt = p.read_text(errors="replace")
        except OSError:
            continue
        m = re.search(r"^Exec=(.*)$", txt, re.M)
        cmd = m.group(1) if m else ""
        args = cmd.split()
        prog, script = _program_of(args)
        if prog and not os.path.isabs(prog):
            import shutil
            prog = shutil.which(prog) or prog
        items.append(_item("autostart", p.stem, str(p), cmd, _flags_for(p.stem, prog, script, {"state": "unknown", "by": ""}),
                           scope="You", removable=True))
    code, out = _run(["crontab", "-l"])
    if code == 0:
        for line in out.splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                cmd = " ".join(line.split()[5:]) if not line.startswith("@") else " ".join(line.split()[1:])
                prog, script = _program_of(cmd.split())
                items.append(_item("cron", cmd[:60], "crontab", cmd, _flags_for(cmd, prog, script, {"state": "unknown", "by": ""}), scope="You"))
    return items


# --------------------------------------------------------------------------- #
# 3. Browser extensions and settings
# --------------------------------------------------------------------------- #

def _chromium_roots() -> list[tuple[str, Path]]:
    H = core.HOME
    if core.OS == "mac":
        base = H / "Library" / "Application Support"
        rel = {"Chrome": "Google/Chrome", "Brave": "BraveSoftware/Brave-Browser", "Edge": "Microsoft Edge",
               "Vivaldi": "Vivaldi", "Opera": "com.operasoftware.Opera", "Arc": "Arc/User Data", "Chromium": "Chromium"}
    elif core.OS == "windows":
        base = core.env_path("LOCALAPPDATA", H / "AppData" / "Local")
        rel = {"Chrome": "Google/Chrome/User Data", "Brave": "BraveSoftware/Brave-Browser/User Data",
               "Edge": "Microsoft/Edge/User Data", "Vivaldi": "Vivaldi/User Data", "Chromium": "Chromium/User Data"}
    else:
        base = core.env_path("XDG_CONFIG_HOME", H / ".config")
        rel = {"Chrome": "google-chrome", "Brave": "BraveSoftware/Brave-Browser", "Edge": "microsoft-edge",
               "Vivaldi": "vivaldi", "Chromium": "chromium"}
    return [(b, base / r) for b, r in rel.items() if (base / r).exists()]


def _msg(ext_dir: Path, value: str) -> str:
    m = re.match(r"__MSG_(.+)__", value or "")
    if not m:
        return value
    key = m.group(1).lower()
    for loc in ["en", "en_US", "en_GB"] + [p.name for p in (ext_dir / "_locales").glob("*")] if (ext_dir / "_locales").exists() else []:
        try:
            msgs = json.loads((ext_dir / "_locales" / loc / "messages.json").read_text(encoding="utf-8-sig"))
            for k, v in msgs.items():
                if k.lower() == key:
                    return v.get("message", value)
        except (OSError, ValueError):
            continue
    return value


_unreadable: list[str] = []


def _extensions_chromium() -> list[dict]:
    items = []
    for browser, root in _chromium_roots():
        try:
            items += _chromium_browser(browser, root)
        except OSError:
            _unreadable.append(browser)
    return items


def _chromium_browser(browser: str, root: Path) -> list[dict]:
    items = []
    if True:
        profiles = [p for p in root.iterdir() if p.is_dir() and (p / "Extensions").is_dir()] if root.is_dir() else []
        for prof in profiles:
            settings = {}
            for pref in ("Secure Preferences", "Preferences"):
                try:
                    settings.update(json.loads((prof / pref).read_text(encoding="utf-8", errors="replace"))
                                    .get("extensions", {}).get("settings", {}))
                except (OSError, ValueError):
                    pass
            for ext in (prof / "Extensions").iterdir():
                if not ext.is_dir() or ext.name == "Temp":
                    continue
                versions = sorted(v for v in ext.iterdir() if v.is_dir())
                if not versions:
                    continue
                vdir = versions[-1]
                try:
                    man = json.loads((vdir / "manifest.json").read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    continue
                name = _msg(vdir, man.get("name", ext.name))
                st = settings.get(ext.name, {})
                if st.get("location") in (5, 10):  # built into the browser
                    continue
                perms = [p for p in man.get("permissions", []) + man.get("optional_permissions", []) if isinstance(p, str)]
                flags = []
                if known_adware(name, ext.name):
                    flags.append("known")
                if man.get("chrome_settings_overrides") or (man.get("chrome_url_overrides") or {}).get("newtab"):
                    flags.append("search_override")
                if "proxy" in perms:
                    flags.append("proxy")
                if st and st.get("from_webstore") is False and st.get("location") not in (4,):
                    flags.append("not_store")
                items.append(_item("extension", name, str(ext), f"{browser} · {prof.name}", flags,
                                   browser=browser, ext_id=ext.name, version=man.get("version", ""),
                                   enabled=st.get("state", 1) == 1 if st else True))
    return items


def _extensions_firefox() -> list[dict]:
    H = core.HOME
    if core.OS == "mac":
        base = H / "Library" / "Application Support" / "Firefox" / "Profiles"
    elif core.OS == "windows":
        base = core.env_path("APPDATA", H / "AppData" / "Roaming") / "Mozilla" / "Firefox" / "Profiles"
    else:
        base = H / ".mozilla" / "firefox"
    items = []
    for f in glob.glob(str(base / "*" / "extensions.json")):
        try:
            addons = json.loads(Path(f).read_text(encoding="utf-8")).get("addons", [])
        except PermissionError:
            _unreadable.append("Firefox")
            continue
        except (OSError, ValueError):
            continue
        for a in addons:
            if a.get("location") in ("app-builtin", "app-system-defaults", "app-global") or a.get("type") not in ("extension",):
                continue
            name = (a.get("defaultLocale") or {}).get("name") or a.get("id", "")
            flags = ["known"] if known_adware(name, a.get("id", "")) else []
            if a.get("signedState", 2) is not None and a.get("signedState", 2) <= 0:
                flags.append("unsigned_ext")
            items.append(_item("extension", name, a.get("path") or f, f"Firefox · {Path(f).parent.name}", flags,
                               browser="Firefox", ext_id=a.get("id", ""), version=a.get("version", ""), enabled=a.get("active", True)))
    return items


POPULAR = ["google.", "bing.com", "yahoo.", "duckduckgo.com", "apple.com", "microsoft.com", "windowsupdate",
           "facebook.com", "youtube.com", "amazon.", "paypal.com", "github.com", "malwarebytes", "norton",
           "kaspersky", "avast", "eset.com", "bitdefender", "mcafee", "virustotal", "clamav"]


def hosts_entries(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        ip, names = parts[0], parts[1:]
        for n in names:
            if n in ("localhost", "broadcasthost", "localhost.localdomain", "ip6-localhost", "ip6-loopback") or n.endswith(".local"):
                continue
            blocked = ip in ("0.0.0.0", "127.0.0.1", "::1", "::")
            redirect = not blocked and any(n.lower().endswith(p.rstrip(".")) or p in n.lower() for p in POPULAR)
            out.append({"ip": ip, "name": n, "blocked": blocked, "redirect": redirect})
    return out


def _hosts_path() -> str:
    if core.OS == "windows":
        return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "drivers", "etc", "hosts")
    return "/etc/hosts"


def _settings_items() -> list[dict]:
    items = []
    # hosts file
    try:
        with open(_hosts_path(), encoding="utf-8", errors="replace") as f:
            entries = hosts_entries(f.read())
    except OSError:
        entries = []
    redirects = [e for e in entries if e["redirect"]]
    if entries:
        blocked = sum(e["blocked"] for e in entries)
        desc = f"{len(entries)} custom entr{'y' if len(entries) == 1 else 'ies'}" + (f", {blocked} blocking" if blocked else "")
        if redirects:
            desc += " · redirects: " + ", ".join(f"{e['name']} → {e['ip']}" for e in redirects[:4])
        items.append(_item("hosts", "Hosts file", _hosts_path(), desc, ["hosts_redirect"] if redirects else []))
    # proxy
    proxy = ""
    if core.OS == "mac":
        _, s = _run(["scutil", "--proxy"])
        for k in ("HTTPProxy", "HTTPSProxy", "SOCKSProxy", "ProxyAutoConfigURLString"):
            m = re.search(rf"{k}\s*:\s*(\S+)", s)
            en = re.search(rf"{k.replace('Proxy', 'Enable').replace('URLString', 'Enable')}\s*:\s*1", s)
            if m and (en or k == "ProxyAutoConfigURLString"):
                proxy = m.group(1)
                break
    elif core.OS == "windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
                try:
                    if winreg.QueryValueEx(k, "ProxyEnable")[0]:
                        proxy = winreg.QueryValueEx(k, "ProxyServer")[0]
                except OSError:
                    pass
                try:
                    proxy = proxy or winreg.QueryValueEx(k, "AutoConfigURL")[0]
                except OSError:
                    pass
        except OSError:
            pass
    else:
        proxy = os.environ.get("https_proxy") or os.environ.get("http_proxy") or ""
    if proxy:
        items.append(_item("proxy", "Web proxy", "", proxy, ["proxy_set"]))
    # browser policies
    pol = []
    if core.OS == "mac":
        for f in glob.glob("/Library/Managed Preferences/*.plist") + glob.glob("/Library/Managed Preferences/*/*.plist"):
            if any(b in f for b in ("com.google.Chrome", "com.microsoft.Edge", "com.brave.Browser", "org.mozilla.firefox")):
                pol.append(f)
    elif core.OS == "windows":
        try:
            import winreg
            for key in (r"Software\Policies\Google\Chrome", r"Software\Policies\Microsoft\Edge", r"Software\Policies\BraveSoftware\Brave"):
                for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    try:
                        winreg.OpenKey(hive, key).Close()
                        pol.append(("HKLM\\" if hive == winreg.HKEY_LOCAL_MACHINE else "HKCU\\") + key)
                    except OSError:
                        pass
        except ImportError:
            pass
    else:
        pol = glob.glob("/etc/opt/chrome/policies/managed/*.json") + glob.glob("/etc/chromium/policies/managed/*.json")
    for p in pol:
        items.append(_item("policy", "Browser policy", p, "Forces settings such as the search engine or extensions",
                           ["policy"], note="Fine if your workplace or school manages this computer"))
    # configuration profiles (macOS)
    if core.OS == "mac":
        _, s = _run(["profiles", "list"])
        for m in re.finditer(r"profileIdentifier:\s*(\S+)", s):
            pid = m.group(1)
            if pid.startswith("com.apple."):
                continue
            items.append(_item("profile", pid, "", "Configuration profile", ["profile"] + (["known"] if known_adware(pid) else []),
                               note="Fine if your workplace or school manages this Mac. Remove others in System Settings › General › Device Management"))
    return items


# --------------------------------------------------------------------------- #
# Scan and actions
# --------------------------------------------------------------------------- #

def scan(progress=None, cancel=None) -> dict:
    def step(f, msg, fn):
        if progress:
            progress(f, msg)
        try:
            return fn()
        except Exception as e:
            return {"error": str(e)}

    _unreadable.clear()
    st = step(0.05, "Checking your system's protection", status)
    startup = step(0.25, "Checking what starts by itself",
                   _startup_mac if core.OS == "mac" else _startup_windows if core.OS == "windows" else _startup_linux)
    exts = step(0.7, "Checking browser extensions", lambda: _extensions_chromium() + _extensions_firefox())
    sett = step(0.9, "Checking browser and network settings", _settings_items)
    groups = {"startup": startup, "extensions": exts, "settings": sett}
    errors = {k: v["error"] for k, v in groups.items() if isinstance(v, dict)}
    groups = {k: (v if isinstance(v, list) else []) for k, v in groups.items()}
    for v in groups.values():
        v.sort(key=lambda x: (not x["flags"], x["name"].lower()))
    _cache.clear()
    for v in groups.values():
        for it in v:
            _cache[it["id"]] = it
    if _unreadable:
        errors["extensions"] = ("Couldn't read " + ", ".join(dict.fromkeys(_unreadable)) +
                                (". Give OpenSweep Full Disk Access in System Settings › Privacy & Security to include them."
                                 if core.OS == "mac" else "."))
    return {"status": st if isinstance(st, list) else [], **groups, "errors": errors,
            "flagged": sum(1 for v in groups.values() for it in v if it["flags"])}


_cache: dict[str, dict] = {}


def remove(item_id: str) -> dict:
    """Move a per-user startup file to the Trash after stopping it. Only items from the
    last scan that are marked removable, and only inside the user's own folders."""
    it = _cache.get(item_id)
    if not it or not it.get("removable"):
        raise PermissionError("Only your own startup items can be removed here")
    p = it["path"]
    allowed = [core.HOME / "Library" / "LaunchAgents",
               core.env_path("XDG_CONFIG_HOME", core.HOME / ".config") / "autostart"]
    if not any(core.is_within(p, a) for a in allowed):
        raise PermissionError("Refused: not one of your own startup files")
    if core.OS == "mac":
        _run(["launchctl", "bootout", f"gui/{os.getuid()}", p], 15)
    core.move_to_trash(p)
    _cache.pop(item_id, None)
    return {"ok": True, "trashed": p}


def defender_scan(kind: str = "quick", progress=None, cancel=None) -> dict:
    """Run a Microsoft Defender scan (Windows only)."""
    if core.OS != "windows":
        raise RuntimeError("Defender scans are only available on Windows")
    exe = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe")
    if not os.path.exists(exe):
        raise RuntimeError("Microsoft Defender isn't installed or another antivirus replaced it")
    if progress:
        progress(None, "Defender is scanning… a quick scan takes a few minutes" if kind == "quick" else "Defender is running a full scan… this can take an hour or more")
    code, out = _run([exe, "-Scan", "-ScanType", "1" if kind == "quick" else "2"], 6 * 3600)
    found = "found no threats" not in out.lower() and code == 2
    return {"ok": code in (0, 2), "threats": found, "output": out.strip()[-2000:]}
