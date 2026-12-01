"""Scanning and trashing on other drives (simulated with temp folders)."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import core  # noqa: E402


class TestDriveRules(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opensweep-drv-"))
        self.home = self.tmp / "home"
        self.drive = self.tmp / "Volumes" / "Backup"
        for d in [self.home / "Documents", self.drive / "Photos", self.drive / "Backups.backupdb" / "mac",
                  self.drive / "$RECYCLE.BIN"]:
            d.mkdir(parents=True)
        self.p = mock.patch.object(core, "HOME", self.home)
        self.p.start()
        self.drives = [str(self.drive)]

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def may(self, p):
        return core._may_trash(str(p), core._protected_personal(), self.drives)

    def test_files_on_other_drive_allowed(self):
        self.assertTrue(self.may(self.drive / "Photos"))
        self.assertTrue(self.may(self.drive / "Photos" / "a.jpg"))

    def test_drive_root_and_system_folders_refused(self):
        self.assertFalse(self.may(self.drive))
        self.assertFalse(self.may(self.drive / "Backups.backupdb" / "mac"))   # Time Machine
        self.assertFalse(self.may(self.drive / "$RECYCLE.BIN" / "x"))
        self.assertFalse(self.may(self.tmp / "Volumes" / "Other" / "x"))     # not a known drive

    def test_home_rules_unchanged(self):
        self.assertTrue(self.may(self.home / "Documents" / "a.txt"))
        self.assertFalse(self.may(self.home / "Documents"))
        self.assertFalse(self.may("/etc/hosts"))

    def test_trash_items_uses_drive_rules(self):
        f = self.drive / "Photos" / "big.mov"
        f.write_bytes(b"x" * 10)
        with mock.patch.object(core, "_external_roots", return_value=self.drives), \
                mock.patch.object(core, "move_to_trash") as mv:
            r = core.trash_items([str(f), str(self.drive), str(self.drive / "Backups.backupdb" / "mac")])
        mv.assert_called_once_with(str(f))
        self.assertEqual(r["moved"], 1)
        self.assertEqual(len(r["errors"]), 2)

    def test_scan_on_drive_skips_system_folders(self):
        (self.drive / "Photos" / "a.bin").write_bytes(b"1" * 2048)
        (self.drive / "Backups.backupdb" / "mac" / "a.bin").write_bytes(b"1" * 2048)
        found = [p for p, _ in core.walk_files(str(self.drive))]
        self.assertEqual([os.path.basename(os.path.dirname(p)) for p in found], ["Photos"])
        groups = core.find_duplicates(str(self.drive), min_kb=1)
        self.assertEqual(groups, [])  # the backup copy is never offered as a duplicate

    @unittest.skipUnless(core.OS == "mac", "macOS trash")
    def test_mac_other_drive_never_copied_to_home_trash(self):
        f = self.drive / "Photos" / "x.txt"
        f.write_text("x")
        with mock.patch.object(core, "_same_device", return_value=False), \
                mock.patch.object(core.os, "rename") as rn, mock.patch.object(core.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0)
            core._trash_mac(str(f))
        rn.assert_not_called()
        self.assertIn("Finder", run.call_args[0][0][-1])

    def test_locations_start_with_home_and_system(self):
        locs = core.locations()
        self.assertEqual(locs[0]["kind"], "home")
        self.assertEqual(locs[1]["kind"], "system")


if __name__ == "__main__":
    unittest.main()
