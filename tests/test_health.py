"""Health summary: recommendations from injected measurements (nothing real is read)."""

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import core, health, monitor  # noqa: E402

GB = 1024 ** 3


class TestHealth(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opensweep-health-"))
        self.p = mock.patch.object(core, "HOME", self.tmp)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_check(self, free=200, junk=0.1, trash=0, installers=(), apps=(), prot=(), settings=None, update=None,
                  mem=None, restarts=None):
        return health.check(
            drives=[{"path": "/", "name": "Macintosh HD", "total": 500 * GB, "free": free * GB, "used": 0}],
            junk=[{"id": "user_cache", "default": True, "size": int(junk * GB)}, {"id": "xcode", "default": False, "size": 50 * GB}],
            trash=int(trash * GB), installers=list(installers), apps=list(apps), protection_status=list(prot),
            settings=settings or dict(monitor.DEFAULTS), update=update or {},
            mem=mem or {"pressure": "normal", "swap_risk": False}, restarts=restarts or {})

    def ids(self, r):
        return [x["id"].split(":")[0] for x in r["recommendations"]]

    def test_healthy_computer(self):
        r = self.run_check()
        self.assertEqual(r["verdict"], "good")
        self.assertEqual(r["recommendations"], [])

    def test_nearly_full_disk_is_urgent_and_first(self):
        r = self.run_check(free=8, junk=3, trash=6)
        self.assertEqual(r["verdict"], "act")
        self.assertEqual(self.ids(r)[0], "disk")
        self.assertIn("junk", self.ids(r))
        self.assertIn("trash", self.ids(r))

    def test_opt_in_junk_is_not_counted(self):
        r = self.run_check(junk=0.1)
        self.assertNotIn("junk", self.ids(r))  # the 50 GB Xcode category is opt-in

    def test_installers_and_unused_apps(self):
        old = time.time() - 400 * 86400
        r = self.run_check(installers=[{"name": "Xcode.xip", "size": 3 * GB, "path": "/x"}],
                           apps=[{"name": "Old Editor", "path": "", "size": GB, "last_used": old},
                                 {"name": "Daily App", "path": "", "size": GB, "last_used": time.time()}])
        self.assertIn("installers", self.ids(r))
        unused = next(x for x in r["recommendations"] if x["id"] == "unused_apps")
        self.assertEqual([i["name"] for i in unused["items"]], ["Old Editor"])
        self.assertEqual(r["verdict"], "good")  # tips alone don't make the computer unhealthy

    def test_protection_off_is_urgent(self):
        r = self.run_check(prot=[{"id": "firewall", "name": "Firewall", "state": "off", "advice": "Turn it on"}])
        self.assertEqual(r["verdict"], "act")
        self.assertIn("protection", self.ids(r))

    def test_alerts_off_and_update(self):
        r = self.run_check(settings=dict(monitor.DEFAULTS, monitor_enabled=False),
                           update={"status": "ready", "latest": "v9.0.0"})
        self.assertIn("care", self.ids(r))
        self.assertIn("update", self.ids(r))

    def test_memory_cards(self):
        r = self.run_check(mem={"pressure": "critical", "swap_risk": True, "swap_used": 2 * GB, "disk_free": 3 * GB},
                           restarts={"jetsam": 1, "restarts": 4})
        self.assertEqual(r["verdict"], "act")
        self.assertEqual(self.ids(r)[:2], ["memory", "swap"])
        self.assertIn("restarts", self.ids(r))
        r = self.run_check(mem={"pressure": "normal", "swap_risk": False}, restarts={"jetsam": 0, "restarts": 1})
        self.assertNotIn("restarts", self.ids(r))  # one restart a week is normal

    def test_downloads_installers_only_old_ones(self):
        d = self.tmp / "Downloads"
        d.mkdir()
        for name in ("old.dmg", "new.dmg", "photo.jpg"):
            (d / name).write_bytes(b"x" * 100)
        past = time.time() - 30 * 86400
        os.utime(d / "old.dmg", (past, past))
        os.utime(d / "photo.jpg", (past, past))
        self.assertEqual([i["name"] for i in health.downloads_installers()], ["old.dmg"])


if __name__ == "__main__":
    unittest.main()
