"""Menu bar / tray helpers that don't need a screen."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import core, menubar, monitor  # noqa: E402

GB = 1024 ** 3
NETSTAT = """Name       Mtu   Network       Address            Ipkts Ierrs     Ibytes    Opkts Oerrs     Obytes  Coll
lo0        16384 <Link#1>                        564262     0  788920577   564262     0  788920577     0
en0        1500  <Link#11>   aa:bb:cc:dd:ee:ff  1000     0     5000000      900     0     700000     0
en0        1500  192.168.1     192.168.1.24      1000     -     5000000      900     -     700000     -
utun3      1380  <Link#20>                          10     0        999         10     0        999     0
"""


class TestMenubar(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opensweep-mb-"))
        self.p = [mock.patch.object(core, "HOME", self.tmp),
                  mock.patch.dict(os.environ, {"APPDATA": str(self.tmp / "AppData"), "XDG_CONFIG_HOME": str(self.tmp / ".config")})]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_worst_drive_and_short(self):
        ds = [{"name": "A", "free": 50 * GB, "level": "ok"}, {"name": "B", "free": 9 * GB, "level": "low"},
              {"name": "C", "free": 3 * GB, "level": "critical"}]
        self.assertEqual(menubar.worst_drive(ds)["name"], "C")
        self.assertIsNone(menubar.worst_drive(ds[:1]))
        self.assertEqual(menubar.short(3.46 * GB), "3.5 GB")
        self.assertEqual(menubar.short(123 * GB), "123 GB")

    @unittest.skipUnless(core.OS == "mac", "netstat format")
    def test_mac_network_counts_only_real_interfaces(self):
        with mock.patch.object(menubar.subprocess, "run", return_value=mock.Mock(stdout=NETSTAT)):
            self.assertEqual(menubar.Sampler.net_bytes(), (5000000, 700000))

    def test_network_rate(self):
        s = menubar.Sampler()
        seq = iter([(1000, 100), (3000, 600)])
        with mock.patch.object(menubar.Sampler, "net_bytes", side_effect=lambda: next(seq)), \
                mock.patch.object(menubar.time, "time", side_effect=[10.0, 12.0]):
            self.assertEqual(s.net(), {"down": None, "up": None})  # first sample
            self.assertEqual(s.net(), {"down": 1000.0, "up": 250.0})

    def test_app_info_only_when_running(self):
        p = monitor.config_dir() / "app.json"
        p.write_text(json.dumps({"pid": os.getpid(), "port": 1234, "token": "t"}))
        self.assertEqual(menubar.app_info()["port"], 1234)
        p.write_text(json.dumps({"pid": 999999, "port": 1, "token": "t"}))
        self.assertIsNone(menubar.app_info())

    def test_icon_on_by_default_and_files_exist(self):
        self.assertTrue(monitor.load_settings()["menubar_icon"])
        for f in ("quick.html", "menubar.png", "menubar@2x.png", "tray.png"):
            self.assertTrue((menubar.UI_DIR / f).exists(), f)

    def test_controller_methods_follow_pyobjc_rules(self):
        """Methods on the Objective-C controller become selectors. One that doesn't end in "_"
        must take no arguments, or the whole background watcher crashes at start-up."""
        import ast
        tree = ast.parse((Path(menubar.__file__)).read_text())
        ctl = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "Controller")
        for fn in [n for n in ctl.body if isinstance(n, ast.FunctionDef)]:
            args = len(fn.args.args) - 1 - len(fn.args.defaults)  # required arguments, minus self
            if fn.name.endswith("_"):
                self.assertEqual(args, fn.name.count("_"), fn.name)
            else:
                self.assertEqual(args, 0, f"{fn.name} takes arguments but isn't a selector name")

    def test_mac_always_opens_a_real_window_not_the_watcher(self):
        with mock.patch.object(core, "OS", "mac"), mock.patch.object(menubar, "_bundle", return_value="/A/OpenSweep.app"):
            cmd = menubar.open_command("junk!run")
        self.assertEqual(cmd[:2], ["open", "-n"])
        self.assertEqual(cmd[-4:], ["/A/OpenSweep.app", "--args", "--page", "junk!run"])

    def test_open_uses_the_existing_window_or_starts_one(self):
        with mock.patch.object(menubar, "show_running", return_value=True), mock.patch.object(menubar.subprocess, "Popen") as po:
            menubar.open_app("memory")
            po.assert_not_called()   # never a second copy
        with mock.patch.object(menubar, "show_running", return_value=False), mock.patch.object(menubar.subprocess, "Popen") as po:
            menubar.open_app("memory")
            po.assert_called_once()

    def test_stale_app_file_does_not_block_opening(self):
        (monitor.config_dir() / "app.json").write_text(json.dumps({"pid": os.getpid(), "port": 1, "token": "t"}))
        self.assertFalse(menubar.show_running())   # process exists but nothing answers

    def test_falls_back_without_gui_libraries(self):
        ran = []
        with mock.patch.object(menubar, "available", return_value=False):
            menubar.run(lambda: ran.append(1))
        self.assertEqual(ran, [1])


if __name__ == "__main__":
    unittest.main()
