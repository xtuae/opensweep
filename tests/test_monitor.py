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
                  mock.patch.dict(os.environ, {"APPDATA": str(self.tmp / "AppData"), "XDG_CONFIG_HOME": str(self.tmp / ".config")}),
                  # never start a real background process from a test
                  mock.patch.object(monitor.subprocess, "Popen", side_effect=AssertionError("would start a process"))]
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

    def run_check(self, free_gb, total_gb=500, trash_gb=0, now=1_000_000.0, settings=None, freed_by=None, others=()):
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
                                  settings=settings or self.settings(), measure_others=lambda: list(others))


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
        self.run_check(free_gb=30, now=1_000_000 + 7 * 3600)   # 7 h later: still the same problem
        self.assertEqual(len(self.sent), 1)
        self.run_check(free_gb=30, now=1_000_000 + 25 * 3600)  # next day: one reminder
        self.assertEqual(len(self.sent), 2)

    def test_alerts_again_when_it_gets_worse(self):
        self.run_check(free_gb=30, now=1_000_000)
        self.run_check(free_gb=20, now=1_000_000 + 60)         # low -> critical
        self.assertIn("nearly full", self.sent[-1][0])
        self.run_check(free_gb=9, now=1_000_000 + 120)         # less than half of what was left
        self.assertEqual(len(self.sent), 3)

    def test_hovering_around_a_limit_alerts_once(self):
        for i, free in enumerate([24, 26, 24, 49, 51, 48, 24]):
            self.run_check(free_gb=free, now=1_000_000 + i * 1800)
        self.assertEqual(len(self.sent), 1)

    def test_recovered_then_low_again_alerts(self):
        self.run_check(free_gb=30, now=1_000_000)
        self.run_check(free_gb=200, now=1_000_000 + 3600)
        self.run_check(free_gb=30, now=1_000_000 + 7200)
        self.assertEqual(len(self.sent), 2)

    def test_big_drives_are_not_nearly_full_with_plenty_left(self):
        s = self.settings()
        lv = lambda free, total: monitor.level({"free": free * GB, "total": total * GB}, s)
        self.assertEqual(lv(43, 931), "low")        # was "critical": 4.6% of a 1 TB drive
        self.assertEqual(lv(190, 4000), "ok")
        self.assertEqual(lv(20, 4000), "critical")
        self.assertEqual(lv(8.5, 228), "critical")  # small system disk: unchanged
        self.assertEqual(monitor.level({"free": 0, "total": 0}, s), "ok")

    def test_trash_alert(self):
        self.run_check(free_gb=200, trash_gb=8)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Trash", self.sent[0][0])

    def test_unreadable_trash_ignored(self):
        self.run_check(free_gb=200, trash_gb=None)
        self.assertEqual(self.sent, [])


class TestOtherDrives(MonitorBase):
    def drive(self, name, free_gb, total_gb=1000):
        return {"path": f"/Volumes/{name}", "name": name, "total": total_gb * GB, "free": free_gb * GB, "used": 0}

    def test_other_drive_low_notifies_by_name(self):
        r = self.run_check(free_gb=200, others=[self.drive("Backup", 40)])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], "Backup is running low")
        self.assertEqual(r["others"][0]["level"], "low")

    def test_other_drive_never_auto_cleaned(self):
        self.run_check(free_gb=200, others=[self.drive("Backup", 5)], settings=self.settings(auto_clean_junk=True))
        self.assertEqual(self.cleaned, [])
        self.assertIn("nearly full", self.sent[0][0])

    def test_each_drive_rate_limited_separately(self):
        others = [self.drive("A", 40), self.drive("B", 40)]
        self.run_check(free_gb=200, others=others)
        self.run_check(free_gb=200, others=others, now=1_000_000 + 60)
        self.assertEqual(sorted(t for t, _ in self.sent), ["A is running low", "B is running low"])

    def test_broken_drive_listing_is_ignored(self):
        def boom():
            raise OSError("gone")
        r = monitor.check_once(now=1.0, measure_disk=lambda: {"total": 100 * GB, "free": 50 * GB, "used": 50 * GB},
                               measure_trash=lambda: 0, notifier=lambda t, b: None, settings=self.settings(),
                               measure_others=boom)
        self.assertEqual(r["level"], "ok")

    def test_real_drive_list_starts_with_system_drive(self):
        ds = monitor.drives(True)
        self.assertTrue(ds[0]["system"])
        self.assertTrue(all(d["total"] >= 8 * GB for d in ds[1:]))


class TestSingleInstance(MonitorBase):
    def test_only_one_monitor_holds_the_lock(self):
        self.assertFalse(monitor.is_running())
        self.assertTrue(monitor._acquire())
        self.assertTrue(monitor.is_running())
        monitor._release()
        self.assertFalse(monitor.is_running())

    def test_background_exits_when_turned_off(self):
        with mock.patch.object(monitor, "load_settings", return_value=dict(monitor.DEFAULTS, start_at_login=False)), \
                mock.patch.object(monitor, "check_once") as chk:
            monitor.run_forever()
            chk.assert_not_called()
        self.assertFalse(monitor.is_running())

    def test_memory_is_checked_before_slow_disk_scans(self):
        order, stop = [], mock.Mock()
        stop.is_set.side_effect = [False, True]
        with mock.patch.object(monitor, "memory_guard", side_effect=lambda **k: order.append("memory")), \
                mock.patch.object(monitor, "check_once", side_effect=lambda **k: order.append("disk")), \
                mock.patch.object(monitor, "check_updates"):
            monitor.run_forever(stop)
        self.assertEqual(order, ["memory", "disk"])

    def test_background_scan_skips_opt_in_folders_and_stops_on_time(self):
        cat = lambda i, d: core.Category(id=i, name=i, desc="", default=d)
        seen = []
        def scan(cancel=None, only=None):
            seen.append(only)
            if only == "slow":
                raise core.Cancelled()
            return [{"id": only}]
        with mock.patch.object(core, "junk_categories", return_value=[cat("a", True), cat("xcode", False), cat("slow", True), cat("b", True)]), \
                mock.patch.object(core, "scan_junk", side_effect=scan):
            out = core.scan_junk_within(5, lambda c: c.default)
        self.assertEqual(seen, ["a", "slow"])       # never the opt-in one, nothing after time ran out
        self.assertEqual(out, [{"id": "a"}])        # what was finished is still used

    def test_slow_trash_gives_up(self):
        (self.tmp / ".Trash").mkdir()
        with mock.patch.object(core, "OS", "mac"), mock.patch.object(core, "tree_size", side_effect=core.Cancelled()):
            self.assertIsNone(monitor.trash_size(limit=1))

    @unittest.skipIf(core.OS != "mac", "launchd")
    def test_login_item_is_not_low_priority(self):
        import plistlib
        monitor.set_login_item(True)
        pl = plistlib.loads(monitor._login_path().read_bytes())
        self.assertEqual(pl["ProcessType"], "Interactive")
        self.assertNotIn("LowPriorityIO", pl)

    def test_watcher_exits_after_update(self):
        ids = iter([(1, 1.0), (2, 2.0)])
        with mock.patch.object(monitor, "_exe_id", side_effect=lambda: next(ids)), \
                mock.patch.object(monitor, "check_once") as chk:
            monitor.run_forever()  # first loop sees a different program file and exits
        chk.assert_not_called()
        self.assertFalse(monitor.is_running())

    def test_ensure_running_skips_when_already_running(self):
        self.assertTrue(monitor._acquire())
        try:
            self.assertFalse(monitor.ensure_running())  # Popen would raise if called
        finally:
            monitor._release()

    def test_ensure_running_starts_monitor_command(self):
        with mock.patch.object(monitor.subprocess, "Popen") as po:
            self.assertTrue(monitor.ensure_running())
        self.assertEqual(po.call_args[0][0][-1], "--monitor")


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

    def test_emptying_the_trash_is_always_announced(self):
        s = self.settings(auto_clean_junk=True, auto_empty_trash=True)
        for i in range(3):  # irreversible, so never silent, even minutes apart
            self.run_check(free_gb=10, settings=s, freed_by={False: 0, True: 0.1}, now=1_000_000 + i * 600)
        self.assertEqual(len(self.sent), 3)
        self.assertIn("permanently emptied the Trash", self.sent[0][1])

    def test_repeated_cleanups_are_logged_not_announced(self):
        s = self.settings(auto_clean_junk=True)
        for i in range(4):
            self.run_check(free_gb=20, settings=s, freed_by={False: 1}, now=1_000_000 + i * 1800)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(sum(e["kind"] == "freed" for e in monitor.load_state()["events"]), 4)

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


class TestUpdateNotice(MonitorBase):
    def run_upd(self, latest="v99.0.0", now=1_000_000.0, frozen=True, prepared=None, **settings):
        sent, prep = [], prepared if prepared is not None else []
        r = monitor.check_updates(now=now, settings=self.settings(**settings), latest=lambda: latest,
                                  prepare=lambda v: prep.append(v), notifier=lambda t, b, p="": sent.append((t, b, p)),
                                  frozen=frozen)
        return r, sent, prep

    def test_new_version_is_prepared_and_notified_once(self):
        r, sent, prep = self.run_upd()
        self.assertEqual(r, "v99.0.0")
        self.assertEqual(prep, ["v99.0.0"])
        self.assertEqual(sent[0][0], "OpenSweep 99.0.0 is ready")
        self.assertEqual(sent[0][2], "about")  # clicking opens OpenSweep
        r, sent, _ = self.run_upd(now=1_000_000 + 2 * 86400)
        self.assertIsNone(r)  # same version: no second notification
        self.assertEqual(sent, [])

    def test_only_once_a_day(self):
        self.run_upd(latest="v" + monitor.core.VERSION)
        r, sent, _ = self.run_upd(now=1_000_000 + 3600)  # a newer one appeared, but it's been an hour
        self.assertIsNone(r)
        r, sent, _ = self.run_upd(now=1_000_000 + 86400 + 1)
        self.assertEqual(r, "v99.0.0")

    def test_up_to_date_is_quiet(self):
        r, sent, prep = self.run_upd(latest="v" + monitor.core.VERSION)
        self.assertIsNone(r)
        self.assertEqual((sent, prep), ([], []))

    def test_auto_update_off_still_tells_you(self):
        r, sent, prep = self.run_upd(auto_update=False)
        self.assertEqual(prep, [])
        self.assertEqual(sent[0][0], "OpenSweep 99.0.0 is available")

    def test_turned_off(self):
        r, sent, _ = self.run_upd(update_notify=False)
        self.assertIsNone(r)
        self.assertEqual(sent, [])

    def test_download_failure_still_notifies(self):
        sent = []
        def bad(v):
            raise OSError("offline")
        monitor.check_updates(now=5.0e6, settings=self.settings(), latest=lambda: "v99.0.0", prepare=bad,
                              notifier=lambda t, b, p="": sent.append(t), frozen=True)
        self.assertEqual(sent, ["OpenSweep 99.0.0 is available"])


class TestSettings(MonitorBase):
    def test_defaults_notify_but_never_delete(self):
        s = monitor.load_settings()
        self.assertTrue(s["monitor_enabled"])      # low-space alerts are on out of the box
        self.assertTrue(s["start_at_login"])       # ...and keep working with the app closed
        self.assertTrue(s["watch_all_drives"])
        self.assertFalse(s["auto_clean_junk"])     # but nothing is ever deleted unless the user opts in
        self.assertFalse(s["auto_empty_trash"])

    def test_validation(self):
        for bad in [{"nope": 1}, {"low_disk_percent": "10"}, {"low_disk_percent": 99}, {"monitor_enabled": 1},
                    {"critical_percent": 20, "low_disk_percent": 10}, {"auto_empty_trash": True}]:
            with self.assertRaises(ValueError, msg=str(bad)):
                monitor.validate(bad)

    def test_save_and_reload(self):
        with mock.patch.object(monitor, "set_login_item"), mock.patch.object(monitor, "ensure_running") as er:
            monitor.save_settings({"monitor_enabled": True, "trash_limit_gb": 12})
        er.assert_called_once()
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
