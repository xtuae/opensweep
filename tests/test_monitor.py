"""Tests for low-space alerts and automatic cleaning (simulated disk; nothing real is touched)."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import core, monitor  # noqa: E402

GB = 1024 ** 3


class MonitorBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opensweep-mon-"))
        self.p = [mock.patch.object(core, "HOME", self.tmp),
                  mock.patch.dict(os.environ, {"APPDATA": str(self.tmp / "AppData"), "XDG_CONFIG_HOME": str(self.tmp / ".config")})]
        for x in self.p:
            x.start()
        self.sent = []
        self.cleaned = []

    def tearDown(self):
        for x in self.p:
            x.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def settings(self, **kw):
        s = dict(monitor.DEFAULTS, monitor_enabled=True)
        s.update(kw)
        return s

    def run_check(self, free_gb, total_gb=500, trash_gb=0, now=1_000_000.0, settings=None, freed_by=None):
        state = {"free": free_gb * GB}

        def disk():
            return {"total": total_gb * GB, "free": state["free"], "used": total_gb * GB - state["free"]}

        def cleaner(include_trash):
            self.cleaned.append(include_trash)
            add = (freed_by or {}).get(include_trash, 0) * GB
            state["free"] += add
            return add

        return monitor.check_once(now=now, measure_disk=disk, measure_trash=lambda: trash_gb * GB if trash_gb is not None else None,
                                  notifier=lambda t, b: self.sent.append((t, b)), cleaner=cleaner,
                                  settings=settings or self.settings())


class TestLevels(MonitorBase):
    def test_plenty_of_space_is_quiet(self):
        r = self.run_check(free_gb=200)
        self.assertEqual(r["level"], "ok")
        self.assertEqual(self.sent, [])

    def test_low_space_notifies(self):
        r = self.run_check(free_gb=30)  # 6% of 500 GB
        self.assertEqual(r["level"], "low")
        self.assertEqual(len(self.sent), 1)
        self.assertIn("running low", self.sent[0][0])

    def test_low_by_gb_on_big_disk(self):
        r = self.run_check(free_gb=8, total_gb=4000)  # 0.2%... critical by percent
        self.assertEqual(r["level"], "critical")
        r = self.run_check(free_gb=9, total_gb=60, now=2e9)  # 15% but under 10 GB
        self.assertEqual(r["level"], "low")

    def test_rate_limited(self):
        self.run_check(free_gb=30, now=1_000_000)
        self.run_check(free_gb=30, now=1_000_000 + 3600)       # 1 h later: silent
        self.assertEqual(len(self.sent), 1)
        self.run_check(free_gb=30, now=1_000_000 + 7 * 3600)   # 7 h later: again
        self.assertEqual(len(self.sent), 2)

    def test_trash_alert(self):
        self.run_check(free_gb=200, trash_gb=8)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Trash", self.sent[0][0])

    def test_unreadable_trash_ignored(self):
        self.run_check(free_gb=200, trash_gb=None)
        self.assertEqual(self.sent, [])


class TestAutoClean(MonitorBase):
    def test_critical_without_auto_clean_only_notifies(self):
        self.run_check(free_gb=10)  # 2%
        self.assertEqual(self.cleaned, [])
        self.assertIn("nearly full", self.sent[0][0])

    def test_auto_clean_junk_but_not_trash_by_default(self):
        self.run_check(free_gb=10, settings=self.settings(auto_clean_junk=True), freed_by={False: 1})
        self.assertEqual(self.cleaned, [False])
        self.assertIn("freed space", self.sent[0][0])

    def test_trash_emptied_only_when_opted_in_and_still_full(self):
        s = self.settings(auto_clean_junk=True, auto_empty_trash=True)
        self.run_check(free_gb=10, settings=s, freed_by={False: 1, True: 5})
        self.assertEqual(self.cleaned, [False, True])
        self.cleaned.clear()
        self.run_check(free_gb=10, settings=s, freed_by={False: 30}, now=5e9)  # junk was enough
        self.assertEqual(self.cleaned, [False])

    def test_auto_clean_selection_skips_opt_in_categories(self):
        scan = lambda: [
            {"id": "user_cache", "default": True, "items": [{"path": "/c/a"}]},
            {"id": "xcode", "default": False, "items": [{"path": "/x/b"}]},
            {"id": "trash", "default": False, "items": [{"path": "/t/c"}]},
        ]
        got = {}
        monitor.auto_clean(False, scan=scan, clean=lambda sel: got.update(sel) or {"freed": 1})
        self.assertEqual(got, {"user_cache": ["/c/a"]})
        got.clear()
        monitor.auto_clean(True, scan=scan, clean=lambda sel: got.update(sel) or {"freed": 1})
        self.assertEqual(set(got), {"user_cache", "trash"})


class TestSettings(MonitorBase):
    def test_defaults_are_safe(self):
        s = monitor.load_settings()
        self.assertFalse(s["monitor_enabled"])
        self.assertFalse(s["auto_clean_junk"])
        self.assertFalse(s["auto_empty_trash"])

    def test_validation(self):
        for bad in [{"nope": 1}, {"low_disk_percent": "10"}, {"low_disk_percent": 99}, {"monitor_enabled": 1},
                    {"critical_percent": 20, "low_disk_percent": 10}, {"auto_empty_trash": True}]:
            with self.assertRaises(ValueError, msg=str(bad)):
                monitor.validate(bad)

    def test_save_and_reload(self):
        with mock.patch.object(monitor, "set_login_item"):
            monitor.save_settings({"monitor_enabled": True, "trash_limit_gb": 12})
        s = monitor.load_settings()
        self.assertTrue(s["monitor_enabled"])
        self.assertEqual(s["trash_limit_gb"], 12)

    def test_corrupt_settings_fall_back_to_defaults(self):
        (monitor.config_dir() / "settings.json").write_text("{not json")
        self.assertEqual(monitor.load_settings(), monitor.DEFAULTS)

    def test_events_are_capped(self):
        for i in range(50):
            monitor.add_event("low", f"e{i}")
        self.assertEqual(len(monitor.load_state()["events"]), 30)

    @unittest.skipIf(core.OS == "windows", "uses files, not the registry")
    def test_login_item_round_trip(self):
        with mock.patch.object(core, "run"):
            monitor.set_login_item(True)
            self.assertTrue(monitor.login_item_installed())
            monitor.set_login_item(False)
            self.assertFalse(monitor.login_item_installed())

    def test_command_runs_monitor_mode(self):
        self.assertEqual(monitor._command()[-1], "--monitor")


if __name__ == "__main__":
    unittest.main()
