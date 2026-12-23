"""
Health summary: a handful of fast checks turned into plain recommendations.

Each recommendation says what was found, why it matters and which tool fixes it.
There's no made-up score: the overall status is simply the most serious finding.
Everything here is read-only and finishes in a few seconds.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from . import core, monitor

GB = 1024 ** 3
DAY = 86400
INSTALLER_EXT = {".dmg", ".pkg", ".mpkg", ".iso", ".exe", ".msi", ".msix", ".deb", ".rpm", ".appimage", ".xip", ".ipsw"}
UNUSED_DAYS = 180
RANK = {"good": 0, "tip": 1, "warn": 2, "bad": 3}


def _rec(id_, level, title, text, page=None, label=None, size=0, items=None):
    return {"id": id_, "level": level, "title": title, "text": text, "page": page, "label": label,
            "size": size, "items": items or []}


def downloads_installers(min_age_days: int = 7) -> list[dict]:
    """Installer files in Downloads that have sat there for a while (already used, most likely)."""
    d = core.HOME / "Downloads"
    out, now = [], time.time()
    try:
        entries = list(os.scandir(d))
    except OSError:
        return out
    for e in entries:
        try:
            name = e.name
            ext = os.path.splitext(name)[1].lower()
            is_app_bundle_dir = e.is_dir(follow_symlinks=False) and ext in (".pkg", ".mpkg")
            if ext not in INSTALLER_EXT or not (e.is_file(follow_symlinks=False) or is_app_bundle_dir):
                continue
            st = e.stat(follow_symlinks=False)
            if now - st.st_mtime < min_age_days * DAY:
                continue
            size = st.st_size if not is_app_bundle_dir else core.tree_size(e.path)[0]
            out.append({"path": e.path, "name": name, "size": size, "mtime": st.st_mtime})
        except OSError:
            continue
    out.sort(key=lambda x: -x["size"])
    return out


def unused_apps(apps: list[dict] | None = None, days: int = UNUSED_DAYS) -> list[dict]:
    if core.OS != "mac":
        return []
    apps = apps if apps is not None else core.list_apps_quick()
    cutoff = time.time() - days * DAY
    out = [a for a in apps if a.get("last_used") and a["last_used"] < cutoff]
    for a in out:
        if not a.get("size") and a.get("path"):
            a["size"] = core.tree_size(a["path"])[0]
    out.sort(key=lambda a: a["last_used"])
    return out


def check(progress=None, cancel=None, junk=None, drives=None, trash=None, installers=None, apps=None,
          protection_status=None, settings=None, update=None, mem=None, restarts=None) -> dict:
    """Run the checks. Every input can be injected for testing."""
    def step(f, msg):
        if progress:
            progress(f, msg)

    s = settings or monitor.load_settings()
    recs = []

    # Disk space, every drive
    step(0.05, "Checking free space")
    ds = drives if drives is not None else monitor.drives(True)
    for d in ds:
        lvl = monitor.level(d, s)
        pct = 100 * d["free"] / d["total"] if d["total"] else 100
        name = d.get("name") or "Your disk"
        if lvl == "critical":
            recs.append(_rec(f"disk:{d.get('path')}", "bad", f"{name} is nearly full",
                             f"Only {core_fmt(d['free'])} free ({pct:.0f}%). Apps and updates start failing when a disk is this full.",
                             "space", "Open Space Lens", d["free"]))
        elif lvl == "low":
            recs.append(_rec(f"disk:{d.get('path')}", "warn", f"{name} is running low",
                             f"{core_fmt(d['free'])} free ({pct:.0f}%). A Smart Scan and Large files are the quickest ways to free space.",
                             "large", "Find large files", d["free"]))

    # Memory: overflowing onto a nearly full disk is what freezes and restarts computers
    try:
        from . import memory
        m = mem if mem is not None else memory.status()
        r = restarts if restarts is not None else memory.recent_memory_restarts()
    except Exception:
        m, r = {}, {}
    if m.get("pressure") == "critical":
        recs.append(_rec("memory", "bad", "Memory is almost full",
                         "Apps are being squeezed into swap. Quit what you don't need to avoid a freeze.", "memory", "Free up memory"))
    elif m.get("pressure") == "warning":
        recs.append(_rec("memory", "warn", "Memory is running low",
                         "Quit apps you're not using to keep things smooth.", "memory", "Free up memory"))
    if m.get("swap_risk"):
        recs.append(_rec("swap", "bad", "Not enough free disk for memory",
                         f"{core_fmt(m.get('swap_used', 0))} of memory is already on a disk with only {core_fmt(m.get('disk_free') or 0)} free. "
                         "When memory runs out your computer needs disk space for it, or it freezes and restarts. "
                         f"Aim for at least {core_fmt(memory.swap_reserve(m))} free.",
                         "space", "Open Space Lens"))
    if r.get("jetsam") or r.get("restarts", 0) >= 3:
        n = r.get("restarts", 0)
        recs.append(_rec("restarts", "warn",
                         f"Your Mac restarted {n} time{'s' if n != 1 else ''} this week" if n else "Your Mac ran out of memory this week",
                         ("macOS recorded running out of memory. " if r.get("jetsam") else "")
                         + "More free disk space and fewer open apps make this less likely.", "memory", "Open Memory"))

    # Junk
    step(0.2, "Measuring junk")
    cats = junk if junk is not None else core.scan_junk_within(45, lambda c: c.default)
    jsize = sum(c["size"] for c in cats if c.get("default"))
    if jsize >= 2 * GB:
        recs.append(_rec("junk", "warn", f"{core_fmt(jsize)} of junk",
                         "Caches, logs and temporary files that are safe to delete. Apps rebuild what they need.",
                         "junk", "Review junk", jsize))
    elif jsize >= 300 * 1024 ** 2:
        recs.append(_rec("junk", "tip", f"{core_fmt(jsize)} of junk", "Caches, logs and temporary files that are safe to delete.",
                         "junk", "Review junk", jsize))

    # Trash
    t = trash if trash is not None else monitor.trash_size(limit=20)
    if t and t >= s["trash_limit_gb"] * GB:
        recs.append(_rec("trash", "warn", f"The Trash holds {core_fmt(t)}",
                         "Files in the Trash still take up space until it's emptied.", "junk", "Empty it in System junk", t))
    elif t and t >= GB:
        recs.append(_rec("trash", "tip", f"The Trash holds {core_fmt(t)}", "Empty it to get that space back.",
                         "junk", "Empty it in System junk", t))

    # Old installers in Downloads
    step(0.6, "Looking at Downloads")
    inst = installers if installers is not None else downloads_installers()
    isize = sum(i["size"] for i in inst)
    if isize >= 500 * 1024 ** 2:
        recs.append(_rec("installers", "tip", f"{core_fmt(isize)} of old installers in Downloads",
                         f"{len(inst)} installer file{'s' if len(inst) != 1 else ''} you probably already used, such as "
                         + ", ".join(i["name"] for i in inst[:2]) + ".", "large", "Review in Large files", isize,
                         [{"name": i["name"], "size": i["size"], "path": i["path"]} for i in inst[:5]]))

    # Unused apps
    step(0.7, "Checking which apps you use")
    un = unused_apps(apps) if apps is not None or core.OS == "mac" else []
    if un:
        usize = sum(a.get("size", 0) for a in un)
        recs.append(_rec("unused_apps", "tip", f"{len(un)} app{'s' if len(un) != 1 else ''} not opened in 6 months",
                         ", ".join(a["name"] for a in un[:3]) + (" and more" if len(un) > 3 else "") + ". Uninstall the ones you don't need.",
                         "apps", "Review apps", usize,
                         [{"name": a["name"], "size": a.get("size", 0), "last_used": a["last_used"]} for a in un[:6]]))

    # Protection settings
    step(0.85, "Checking protection")
    if protection_status is None:
        try:
            from . import protection
            protection_status = protection.status()
        except Exception:
            protection_status = []
    off = [c for c in protection_status if c["state"] in ("off", "warn")]
    if off:
        bad = any(c["state"] == "off" for c in off)
        recs.append(_rec("protection", "bad" if bad else "warn",
                         ("Protection is off: " if bad else "Protection needs a look: ") + ", ".join(c["name"] for c in off),
                         off[0].get("advice") or "Open Protection for details.", "protect", "Open Protection"))

    # Auto care
    if not s.get("monitor_enabled"):
        recs.append(_rec("care", "tip", "Low-space alerts are off",
                         "Turn on Auto care to get a notification before your disk fills up.", "care", "Open Auto care"))

    # Updates
    if update is None:
        try:
            from . import updater
            update = updater.status()
        except Exception:
            update = {}
    if update.get("status") in ("ready", "available") and update.get("latest"):
        recs.append(_rec("update", "tip", f"OpenSweep {update['latest'].lstrip('v')} is available",
                         "It installs the next time you open OpenSweep." if update["status"] == "ready" else "Get it from the Releases page.",
                         "care", "Update settings"))

    step(1, "Done")
    worst = max((RANK[r["level"]] for r in recs), default=0)
    recs.sort(key=lambda r: (-RANK[r["level"]], -r["size"]))
    verdict = ["good", "good", "attention", "act"][worst]
    return {"verdict": verdict, "recommendations": recs, "checked": time.time(),
            "summary": {"junk": jsize, "trash": t, "installers": isize, "unused_apps": len(un)}}


def core_fmt(b: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or unit == "TB":
            return f"{b:.0f} {unit}" if unit in ("B", "KB") else f"{b:.1f} {unit}"
        b /= 1024
    return f"{b} B"
