"""Memory guard, app grouping, safe quitting and temperature (all with made-up data)."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import core, memory, monitor, temperature  # noqa: E402

GB = 1024 ** 3
ME = os.getuid() if hasattr(os, "getuid") else 0
PROCS = [
    {"pid": 101, "uid": ME, "start": "Tue Dec  8 10:00:00 2026", "path": "/Applications/Example Browser.app/Contents/MacOS/Example Browser", "mem": 900 * 1024 ** 2, "mine": True},
    {"pid": 102, "uid": ME, "start": "Tue Dec  8 10:00:01 2026", "path": "/Applications/Example Browser.app/Contents/Frameworks/Helper.app/Contents/MacOS/Helper (Renderer)", "mem": 700 * 1024 ** 2, "mine": True},
    {"pid": 200, "uid": ME, "start": "Tue Dec  8 11:00:00 2026", "path": "/usr/local/bin/python3.11", "mem": 2 * GB, "mine": True},
    {"pid": 300, "uid": 88, "start": "Tue Dec  8 09:00:00 2026", "path": "/System/Library/PrivateFrameworks/SkyLight.framework/Resources/WindowServer", "mem": 300 * 1024 ** 2, "mine": False},
    {"pid": 400, "uid": ME, "start": "Tue Dec  8 09:00:00 2026", "path": "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder", "mem": 100 * 1024 ** 2, "mine": True},
]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opensweep-mem-"))
        self.p = [mock.patch.object(core, "HOME", self.tmp), mock.patch.object(core, "OS", "mac"),
                  mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.tmp / ".config")})]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestApps(Base):
    def apps(self):
        with mock.patch.object(memory, "_mac_processes", return_value=[dict(p) for p in PROCS]):
            return {a["name"]: a for a in memory.top_apps(10)}

    def test_helpers_grouped_under_their_app(self):
        a = self.apps()
        self.assertEqual(a["Example Browser"]["processes"], 2)
        self.assertEqual(a["Example Browser"]["mem"], 1600 * 1024 ** 2)
        self.assertEqual(list(a)[0], "python3.11")  # biggest first

    def test_system_and_other_users_protected(self):
        a = self.apps()
        self.assertTrue(a["WindowServer"]["protected"])
        self.assertTrue(a["Finder"]["protected"])
        self.assertFalse(a["python3.11"]["protected"])

    def test_quit_refuses_protected_and_unknown(self):
        self.apps()
        with mock.patch.object(memory, "status", return_value={"used": 5 * GB, "pressure": "normal"}), \
                mock.patch.object(memory.os, "kill") as kill, mock.patch.object(memory.subprocess, "run") as run:
            r = memory.quit_apps(["/System/Library/CoreServices/Finder.app", "nope"], wait=0)
        self.assertEqual(sorted(r["refused"]), sorted(["/System/Library/CoreServices/Finder.app", "nope"]))
        kill.assert_not_called()
        run.assert_not_called()

    def test_quit_checks_pid_still_same_program(self):
        self.apps()
        with mock.patch.object(memory, "status", return_value={"used": 5 * GB, "pressure": "normal"}), \
                mock.patch.object(memory, "_alive", return_value=False), mock.patch.object(memory.os, "kill") as kill:
            memory.quit_apps(["proc:200"], wait=0)
        kill.assert_not_called()  # pid was reused by something else: leave it alone
        with mock.patch.object(memory, "status", return_value={"used": 5 * GB, "pressure": "normal"}), \
                mock.patch.object(memory, "_alive", side_effect=[True, False, False]), mock.patch.object(memory.os, "kill") as kill:
            r = memory.quit_apps(["proc:200"], wait=0)
        kill.assert_called_once()
        self.assertEqual(r["quit"], ["python3.11"])

    def test_app_that_stays_open_is_reported(self):
        self.apps()
        with mock.patch.object(memory, "status", return_value={"used": 5 * GB, "pressure": "normal"}), \
                mock.patch.object(memory, "_alive", return_value=True), mock.patch.object(memory.os, "kill"):
            r = memory.quit_apps(["proc:200"], wait=0)
        self.assertEqual(r["quit"], [])
        self.assertEqual(r["still_open"], ["python3.11"])

    def test_save_dialog_timeout_does_not_fail_the_job(self):
        self.apps()
        app_id = "/Applications/Example Browser.app"
        with mock.patch.object(memory, "status", return_value={"used": 5 * GB, "pressure": "normal"}), \
                mock.patch.object(memory, "_alive", return_value=True), \
                mock.patch("plistlib.load", return_value={"CFBundleIdentifier": "com.example.browser"}), \
                mock.patch("builtins.open", mock.mock_open(read_data=b"")), \
                mock.patch.object(memory.subprocess, "run", side_effect=memory.subprocess.TimeoutExpired("osascript", 20)):
            r = memory.quit_apps([app_id], wait=0)
        self.assertEqual(r["still_open"], ["Example Browser"])

    def test_mem_values(self):
        self.assertEqual(memory._mem_value("862M"), 862 * 1024 ** 2)
        self.assertEqual(memory._mem_value("1.5G"), int(1.5 * GB))
        self.assertEqual(memory._mem_value("12K"), 12 * 1024)

    def test_swap_risk(self):
        self.assertTrue(memory.swap_risk({"disk_free": 3 * GB, "swap_used": 2 * GB, "pressure": "normal"}))
        self.assertFalse(memory.swap_risk({"disk_free": 50 * GB, "swap_used": 2 * GB, "pressure": "critical"}))
        self.assertFalse(memory.swap_risk({"disk_free": 3 * GB, "swap_used": 0, "pressure": "normal"}))
        # heavy swap needs more room than the 6 GB minimum (a real case that was missed)
        self.assertTrue(memory.swap_risk({"disk_free": 8.5 * GB, "swap_used": 9 * GB, "pressure": "warning"}))
        self.assertEqual(memory.swap_reserve({"swap_used": 100 * GB}), 20 * GB)


class TestClearCache(Base):
    def test_only_on_mac(self):
        with mock.patch.object(core, "OS", "windows"):
            with self.assertRaises(RuntimeError):
                memory.clear_cache()

    def test_uses_macos_password_prompt_and_reports_freed(self):
        av = iter([1 * GB, 2 * GB])
        with mock.patch.object(memory, "available", side_effect=lambda: next(av)), \
                mock.patch.object(memory, "status", return_value={"used": 5 * GB, "pressure": "normal"}), \
                mock.patch.object(memory.subprocess, "run", return_value=mock.Mock(returncode=0, stderr="")) as run:
            r = memory.clear_cache()
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[0], "osascript")
        self.assertIn("with administrator privileges", cmd[-1])  # macOS asks; OpenSweep never sees the password
        self.assertEqual(r["freed"], GB)

    def test_cancel_is_friendly(self):
        with mock.patch.object(memory, "available", return_value=GB), \
                mock.patch.object(memory.subprocess, "run", return_value=mock.Mock(returncode=1, stderr="User canceled. (-128)")):
            with self.assertRaisesRegex(RuntimeError, "Cancelled"):
                memory.clear_cache()


class TestGuard(Base):
    def guard(self, pressure="normal", swap_risk=False, now=1_000_000.0, **settings):
        sent = []
        r = monitor.memory_guard(now=now, settings=dict(monitor.DEFAULTS, **settings),
                                 read=lambda: {"pressure": pressure, "swap_risk": swap_risk, "swap_used": 2 * GB, "disk_free": 3 * GB},
                                 top=lambda n: [{"name": "Example Editor", "mem": 3 * GB, "protected": False}],
                                 notifier=lambda t, b, p="": sent.append((t, b, p)))
        return r, sent

    def test_quiet_when_normal(self):
        self.assertEqual(self.guard(), (None, []))

    def test_critical_names_the_biggest_app_and_opens_memory(self):
        r, sent = self.guard("critical")
        self.assertEqual(r, "mem_critical")
        self.assertEqual(sent[0][0], "Memory is almost full")
        self.assertIn("Example Editor is using 3.0 GB", sent[0][1])
        self.assertEqual(sent[0][2], "memory")

    def test_rate_limited(self):
        self.guard("critical")
        self.assertEqual(self.guard("critical", now=1_000_000 + 60)[1], [])       # a minute later: quiet
        self.assertEqual(len(self.guard("critical", now=1_000_000 + 31 * 60)[1]), 1)

    def test_swap_risk_alert(self):
        r, sent = self.guard(swap_risk=True)
        self.assertEqual(r, "swap")
        self.assertEqual(sent[0][0], "Not enough free disk for memory")
        self.assertEqual(sent[0][2], "space")

    def test_low_memory_does_not_hide_the_swap_alert(self):
        kinds = [self.guard("warning", swap_risk=True, now=1_000_000 + i * 60)[0] for i in range(3)]
        self.assertEqual(kinds, ["swap", "mem_warning", None])

    def test_turned_off(self):
        self.assertEqual(self.guard("critical", memory_guard=False), (None, []))

    def test_never_quits_anything(self):
        with mock.patch.object(memory, "quit_apps") as q:
            self.guard("critical")
        q.assert_not_called()


class TestAutoCleanNotice(Base):
    def test_tiny_cleanup_is_not_announced_every_time(self):
        sent = []
        def disk():
            return {"total": 500 * GB, "free": 5 * GB, "used": 495 * GB}
        for i in range(3):
            monitor.check_once(now=1_000_000 + i * 1200, measure_disk=disk, measure_trash=lambda: 0,
                               notifier=lambda t, b, p="": sent.append(t), cleaner=lambda inc: 50 * 1024 ** 2,
                               settings=dict(monitor.DEFAULTS, auto_clean_junk=True), measure_others=lambda: [])
        self.assertEqual(sent, ["Your disk is nearly full"])  # once, then rate-limited; no "freed 0.0 GB" spam


class TestTemperature(unittest.TestCase):
    def test_unavailable_returns_none(self):
        with mock.patch.object(core, "OS", "windows"):
            self.assertIsNone(temperature.read())
        with mock.patch.object(core, "OS", "mac"), mock.patch.object(temperature.platform, "machine", return_value="x86_64"):
            self.assertIsNone(temperature.read())

    def test_levels(self):
        self.assertEqual(temperature.level(None), "unknown")
        self.assertEqual(temperature.level(45), "ok")
        self.assertEqual(temperature.level(85), "warm")
        self.assertEqual(temperature.level(99), "hot")

    @unittest.skipUnless(core.OS == "mac" and temperature.platform.machine() == "arm64", "Apple Silicon only")
    def test_real_sensor_is_sane(self):
        t = temperature.read()
        self.assertIsNotNone(t)
        self.assertTrue(10 < t["cpu"] < 120)


if __name__ == "__main__":
    unittest.main()
