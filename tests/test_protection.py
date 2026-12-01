"""Adware / persistence checks, run against fake files in a temp folder."""

import json
import os
import plistlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import core, protection as P  # noqa: E402

SIGNED = lambda p: {"state": "signed", "by": "Developer ID Application: Example"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opensweep-prot-"))
        self.p = mock.patch.object(core, "HOME", self.tmp)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestRules(Base):
    def test_known_adware_names(self):
        self.assertTrue(P.known_adware("com.pcv.hlpramc", "/Library/Application Support/Pirrit/helper"))
        self.assertTrue(P.known_adware("com.SearchDaemon.agent"))
        self.assertFalse(P.known_adware("com.google.GoogleUpdater.wake", "us.zoom.updater"))

    def test_odd_locations(self):
        self.assertTrue(P.odd_location("/private/var/folders/xy/T/agent"))
        self.assertTrue(P.odd_location("/Users/Shared/.hidden/run"))
        self.assertTrue(P.odd_location(str(Path.home() / ".config" / "x" / "bin")))
        self.assertFalse(P.odd_location("/Applications/Zoom.app/Contents/MacOS/zoom"))
        self.assertFalse(P.odd_location(""))

    def test_interpreter_script_is_what_gets_checked(self):
        self.assertEqual(P._program_of(["/bin/bash", "-c", "/tmp/.x/run.sh"]), ("/bin/bash", "/tmp/.x/run.sh"))
        self.assertEqual(P._program_of(["/usr/local/bin/tool", "--flag"]), ("/usr/local/bin/tool", ""))

    def test_windows_command_split(self):
        self.assertEqual(P._split_cmd('"C:\\Program Files\\A\\a.exe" /min'), ["C:\\Program Files\\A\\a.exe", "/min"])
        self.assertEqual(P._split_cmd("C:\\Tools\\b.exe -x"), ["C:\\Tools\\b.exe", "-x"])

    def test_hosts(self):
        e = P.hosts_entries("127.0.0.1 localhost\n0.0.0.0 ads.example.com\n10.9.8.7 www.google.com # bad\n# 1.2.3.4 paypal.com\n")
        names = {x["name"]: x for x in e}
        self.assertNotIn("localhost", names)
        self.assertTrue(names["ads.example.com"]["blocked"])
        self.assertFalse(names["ads.example.com"]["redirect"])
        self.assertTrue(names["www.google.com"]["redirect"])
        self.assertNotIn("paypal.com", names)  # commented out


@unittest.skipUnless(core.OS == "mac", "launchd")
class TestLaunchAgents(Base):
    def setUp(self):
        super().setUp()
        # The test folder itself lives in the system temp folder, which the real rule flags.
        self.odd = mock.patch.object(P, "ODD_DIRS", ("/users/shared/",))
        self.odd.start()

    def tearDown(self):
        self.odd.stop()
        super().tearDown()

    def agent(self, label, args):
        d = self.tmp / "Library" / "LaunchAgents"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"{label}.plist", "wb") as f:
            plistlib.dump({"Label": label, "ProgramArguments": args}, f)

    def scan(self):
        with mock.patch.object(P, "_launchd_dirs", return_value=[(self.tmp / "Library" / "LaunchAgents", "You", True)]):
            return {i["name"]: i for i in P._startup_mac(sig=SIGNED)}

    def test_flags(self):
        good = self.tmp / "App.app" / "Contents" / "MacOS" / "app"
        good.parent.mkdir(parents=True)
        good.write_text("x")
        self.agent("com.example.good", [str(good)])
        self.agent("com.apple.ignored", ["/usr/bin/true"])
        self.agent("com.example.gone", [str(self.tmp / "nothing")])
        self.agent("com.searchmine.agent", [str(good)])
        hidden = self.tmp / ".cache" / "x" / "run.sh"
        hidden.parent.mkdir(parents=True)
        hidden.write_text("x")
        self.agent("com.example.script", ["/bin/sh", str(hidden)])
        r = self.scan()
        self.assertNotIn("com.apple.ignored", r)
        self.assertEqual(r["com.example.good"]["flags"], [])
        self.assertTrue(r["com.example.good"]["removable"])
        self.assertIn("missing", r["com.example.gone"]["flags"])
        self.assertIn("known", r["com.searchmine.agent"]["flags"])
        self.assertIn("odd_location", r["com.example.script"]["flags"])

    def test_unsigned_and_broken(self):
        exe = self.tmp / "bin" / "tool"
        exe.parent.mkdir()
        exe.write_text("x")
        self.agent("com.example.unsigned", [str(exe)])
        with mock.patch.object(P, "_launchd_dirs", return_value=[(self.tmp / "Library" / "LaunchAgents", "You", True)]):
            r = P._startup_mac(sig=lambda p: {"state": "unsigned", "by": ""})
            self.assertIn("unsigned", r[0]["flags"])
            r = P._startup_mac(sig=lambda p: {"state": "invalid", "by": ""})
            self.assertIn("bad_signature", r[0]["flags"])
            r = P._startup_mac(sig=lambda p: {"state": "adhoc", "by": ""})
            self.assertEqual(r[0]["flags"], [])  # Homebrew-style signing isn't a warning by itself

    def test_remove_only_own_items(self):
        exe = self.tmp / "bin" / "tool"
        exe.parent.mkdir()
        exe.write_text("x")
        self.agent("com.example.mine", [str(exe)])
        r = self.scan()
        P._cache.clear()
        P._cache.update({i["id"]: i for i in r.values()})
        fake = dict(r["com.example.mine"], id="launch:/Library/LaunchDaemons/x.plist", path="/Library/LaunchDaemons/x.plist")
        P._cache[fake["id"]] = fake
        with self.assertRaises(PermissionError):
            P.remove(fake["id"])  # system folder, even if marked removable
        with self.assertRaises(PermissionError):
            P.remove("launch:/nope")
        with mock.patch.object(core, "move_to_trash") as mv, mock.patch.object(P, "_run"):
            P.remove(r["com.example.mine"]["id"])
        mv.assert_called_once()


class TestExtensions(Base):
    def ext(self, root, ext_id, manifest, settings=None):
        d = root / "Default" / "Extensions" / ext_id / "1.0_0"
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps(manifest))
        prefs = root / "Default" / "Secure Preferences"
        cur = json.loads(prefs.read_text()) if prefs.exists() else {"extensions": {"settings": {}}}
        cur["extensions"]["settings"][ext_id] = settings or {"from_webstore": True, "location": 1, "state": 1}
        prefs.write_text(json.dumps(cur))

    def test_chromium_flags(self):
        root = self.tmp / "Chrome"
        self.ext(root, "a" * 32, {"name": "Good Tool", "version": "1", "permissions": ["storage"]})
        self.ext(root, "b" * 32, {"name": "Search Plus", "version": "1", "chrome_settings_overrides": {"search_provider": {}}})
        self.ext(root, "c" * 32, {"name": "Free VPN", "version": "1", "permissions": ["proxy"]},
                 {"from_webstore": False, "location": 3, "state": 1})
        self.ext(root, "d" * 32, {"name": "Built in", "version": "1"}, {"location": 5})
        with mock.patch.object(P, "_chromium_roots", return_value=[("Chrome", root)]):
            r = {i["name"]: i for i in P._extensions_chromium()}
        self.assertNotIn("Built in", r)
        self.assertEqual(r["Good Tool"]["flags"], [])
        self.assertIn("search_override", r["Search Plus"]["flags"])
        self.assertEqual(set(r["Free VPN"]["flags"]), {"proxy", "not_store"})

    def test_localised_name(self):
        root = self.tmp / "Chrome"
        self.ext(root, "e" * 32, {"name": "__MSG_appName__", "version": "1"})
        loc = root / "Default" / "Extensions" / ("e" * 32) / "1.0_0" / "_locales" / "en"
        loc.mkdir(parents=True)
        (loc / "messages.json").write_text(json.dumps({"appName": {"message": "Nice Notes"}}))
        with mock.patch.object(P, "_chromium_roots", return_value=[("Chrome", root)]):
            self.assertEqual(P._extensions_chromium()[0]["name"], "Nice Notes")


class TestScan(Base):
    def test_scan_shape_and_no_crash(self):
        with mock.patch.object(P, "status", return_value=[]), \
                mock.patch.object(P, "_startup_mac", return_value=[]), mock.patch.object(P, "_startup_windows", return_value=[]), \
                mock.patch.object(P, "_startup_linux", return_value=[]), mock.patch.object(P, "_settings_items", side_effect=OSError("x")):
            r = P.scan()
        self.assertEqual(r["flagged"], 0)
        self.assertIn("settings", r["errors"])
        self.assertEqual(r["settings"], [])


if __name__ == "__main__":
    unittest.main()
