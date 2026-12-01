"""Automatic updates: everything offline, using fake releases in a temp folder."""

import hashlib
import io
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import core, monitor, updater  # noqa: E402


def make_release(folder: Path, bad_hash=False, evil=False) -> dict:
    """A fake Linux release: OpenSweep-linux.tar.gz + SHA256SUMS.txt."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        data = b"#!/bin/sh\necho new\n"
        info = tarfile.TarInfo("../../evil" if evil else "OpenSweep/OpenSweep")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    blob = buf.getvalue()
    h = "0" * 64 if bad_hash else hashlib.sha256(blob).hexdigest()
    return {"OpenSweep-linux.tar.gz": blob, "SHA256SUMS.txt": f"{h}  OpenSweep-linux.tar.gz\n".encode()}


class UpdaterBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opensweep-upd-"))
        self.p = [mock.patch.object(core, "HOME", self.tmp), mock.patch.object(core, "OS", "linux"),
                  mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.tmp / ".config")})]
        for x in self.p:
            x.start()
        updater._state.update(status="idle", latest=None, error=None, ready=None)

    def tearDown(self):
        for x in self.p:
            x.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def getter(self, files):
        def get(url, dest):
            dest.write_bytes(files[url.rsplit("/", 1)[1]])
        return get


class TestVersions(UpdaterBase):
    def test_compare(self):
        self.assertTrue(updater.newer("v1.10.0", "1.9.3"))
        self.assertTrue(updater.newer("v2.0", "1.99.99"))
        self.assertFalse(updater.newer("v1.1.0", "1.1.0"))
        self.assertFalse(updater.newer("garbage", "1.0.0"))

    def test_expected_hash(self):
        h = "a" * 64
        self.assertEqual(updater.expected_hash(f"{h}  OpenSweep-macos.zip\n{'b'*64} *X.zip", "OpenSweep-macos.zip"), h)
        self.assertIsNone(updater.expected_hash("nothash  OpenSweep-macos.zip", "OpenSweep-macos.zip"))


class TestPrepare(UpdaterBase):
    def test_good_release_is_unpacked_and_ready(self):
        root = updater.prepare("v9.0.0", get=self.getter(make_release(self.tmp)))
        self.assertTrue((root / "OpenSweep").exists())
        self.assertEqual(updater.ready()["version"], "v9.0.0")

    def test_checksum_mismatch_is_thrown_away(self):
        with self.assertRaises(RuntimeError):
            updater.prepare("v9.0.0", get=self.getter(make_release(self.tmp, bad_hash=True)))
        self.assertIsNone(updater.ready())

    def test_unsafe_archive_refused(self):
        with self.assertRaises(RuntimeError):
            updater.prepare("v9.0.0", get=self.getter(make_release(self.tmp, evil=True)))
        self.assertFalse((self.tmp / "evil").exists())

    def test_old_ready_update_is_dropped(self):
        updater.prepare("v9.0.0", get=self.getter(make_release(self.tmp)))
        with mock.patch.object(core, "VERSION", "9.0.0"):
            self.assertIsNone(updater.ready())


class TestCheck(UpdaterBase):
    def test_up_to_date(self):
        r = updater.check(latest=lambda: "v" + core.VERSION, prep=mock.Mock())
        self.assertEqual(r["status"], "current")

    def test_source_checkout_only_reports(self):
        prep = mock.Mock()
        r = updater.check(latest=lambda: "v99.0.0", prep=prep)
        self.assertEqual(r["status"], "available")
        prep.assert_not_called()

    def test_packaged_app_downloads_when_on(self):
        prep = mock.Mock()
        with mock.patch.object(updater, "frozen", return_value=True):
            r = updater.check(latest=lambda: "v99.0.0", prep=prep, settings=dict(monitor.DEFAULTS))
            self.assertEqual(r["status"], "ready")
            prep.assert_called_once_with("v99.0.0")
            prep.reset_mock()
            r = updater.check(latest=lambda: "v99.0.1", prep=prep, settings=dict(monitor.DEFAULTS, auto_update=False))
            self.assertEqual(r["status"], "available")
            prep.assert_not_called()

    def test_network_error_is_reported(self):
        def boom():
            raise OSError("offline")
        self.assertEqual(updater.check(latest=boom)["status"], "error")

    def test_auto_update_on_by_default(self):
        self.assertTrue(monitor.load_settings()["auto_update"])


class TestSwap(UpdaterBase):
    def test_swap_replaces_and_cleans_up(self):
        target, new = self.tmp / "OpenSweep.app", self.tmp / "u" / "OpenSweep.app"
        (target / "Contents").mkdir(parents=True)
        (target / "Contents" / "v").write_text("old")
        (new / "Contents").mkdir(parents=True)
        (new / "Contents" / "v").write_text("new")
        updater._swap(new, target)
        self.assertEqual((target / "Contents" / "v").read_text(), "new")
        self.assertFalse((self.tmp / ".OpenSweep.app.old").exists())

    def test_swap_rolls_back_on_failure(self):
        target = self.tmp / "OpenSweep.app"
        target.mkdir()
        (target / "v").write_text("old")
        with mock.patch.object(updater.shutil, "move", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                updater._swap(self.tmp / "missing", target)
        self.assertEqual((target / "v").read_text(), "old")


if __name__ == "__main__":
    unittest.main()
