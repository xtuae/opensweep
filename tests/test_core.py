"""
Safety & correctness tests for the cleaning engine.

Every test runs inside a throw-away fake home folder, so nothing on the real
machine is ever scanned for deletion or removed.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import core  # noqa: E402


class FakeHome(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opensweep-test-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        (self.home / ".Trash").mkdir()
        self.patches = [
            mock.patch.object(core, "HOME", self.home),
            mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.home / ".local" / "share")}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, size=10, data=None):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if data is not None else os.urandom(size))
        return p

    def fake_cats(self, cache_dir, exclude=()):
        cat = core.Category("c", "Cache", "", [cache_dir], exclude=list(exclude))
        return mock.patch.object(core, "junk_categories", lambda: [cat])


class TestTreeSize(FakeHome):
    def test_counts_nested_files(self):
        self.write("d/a", 100)
        self.write("d/sub/b", 50)
        self.assertEqual(core.tree_size(str(self.home / "d")), (150, 2))

    def test_missing_path_is_zero(self):
        self.assertEqual(core.tree_size(str(self.home / "nope")), (0, 0))

    @unittest.skipIf(sys.platform.startswith("win"), "symlinks need admin on Windows")
    def test_does_not_follow_symlinks(self):
        self.write("big/file", 10_000)
        (self.home / "d").mkdir()
        os.symlink(self.home / "big", self.home / "d" / "link")
        size, _ = core.tree_size(str(self.home / "d"))
        self.assertLess(size, 10_000)


class TestCleanJunkSafety(FakeHome):
    def test_deletes_direct_children_and_reports_freed(self):
        cache = self.home / "cache"
        self.write("cache/app1/data", 1000)
        self.write("cache/file.tmp", 500)
        with self.fake_cats(cache):
            scan = core.scan_junk()
            paths = [i["path"] for i in scan[0]["items"]]
            self.assertEqual(scan[0]["size"], 1500)
            res = core.clean_junk({"c": paths})
        self.assertEqual(res["freed"], 1500)
        self.assertEqual(res["removed"], 2)
        self.assertTrue(cache.exists(), "the cache root itself must never be removed")
        self.assertEqual(list(cache.iterdir()), [])

    def test_refuses_paths_outside_category(self):
        doc = self.write("Documents/thesis.docx", 100)
        with self.fake_cats(self.home / "cache"):
            (self.home / "cache").mkdir()
            res = core.clean_junk({"c": [str(doc)]})
        self.assertTrue(doc.exists())
        self.assertEqual(res["freed"], 0)
        self.assertTrue(res["errors"])

    def test_refuses_traversal_and_grandchildren(self):
        doc = self.write("Documents/keep.txt", 100)
        nested = self.write("cache/app/inner.txt", 100)
        trick = str(self.home / "cache" / ".." / "Documents" / "keep.txt")
        with self.fake_cats(self.home / "cache"):
            res = core.clean_junk({"c": [trick, str(nested)]})
        self.assertTrue(doc.exists())
        self.assertTrue(nested.exists())
        self.assertEqual(len(res["errors"]), 2)

    def test_refuses_root_itself(self):
        cache = self.home / "cache"
        self.write("cache/x", 10)
        with self.fake_cats(cache):
            core.clean_junk({"c": [str(cache)]})
        self.assertTrue((cache / "x").exists())

    def test_excluded_items_skipped_in_scan_and_clean(self):
        cache = self.home / "cache"
        keep = self.write("cache/com.apple.important/x", 10)
        self.write("cache/other/x", 10)
        with self.fake_cats(cache, exclude=["com.apple.*"]):
            names = [i["name"] for i in core.scan_junk()[0]["items"]]
            res = core.clean_junk({"c": [str(keep.parent)]})
        self.assertEqual(names, ["other"])
        self.assertTrue(keep.exists())
        self.assertTrue(res["errors"])

    def test_unknown_category_ignored(self):
        doc = self.write("Documents/a", 10)
        with self.fake_cats(self.home / "cache"):
            res = core.clean_junk({"evil": [str(doc)]})
        self.assertTrue(doc.exists())
        self.assertEqual(res["freed"], 0)

    @unittest.skipIf(sys.platform.startswith("win"), "symlinks need admin on Windows")
    def test_symlink_removed_but_target_kept(self):
        target = self.write("Documents/precious/photo.jpg", 100)
        (self.home / "cache").mkdir()
        link = self.home / "cache" / "link"
        os.symlink(target.parent, link)
        with self.fake_cats(self.home / "cache"):
            core.clean_junk({"c": [str(link)]})
        self.assertFalse(os.path.lexists(link))
        self.assertTrue(target.exists())

    def test_min_age_filter(self):
        cache = self.home / "tmp"
        old = self.write("tmp/old", 10)
        self.write("tmp/new", 10)
        past = 1_000_000_000
        os.utime(old, (past, past))
        cat = core.Category("t", "Temp", "", [cache], min_age_hours=24)
        with mock.patch.object(core, "junk_categories", lambda: [cat]):
            names = [i["name"] for i in core.scan_junk()[0]["items"]]
        self.assertEqual(names, ["old"])

    def test_real_categories_build_on_this_os(self):
        cats = core.junk_categories()
        self.assertTrue(cats)
        ids = [c.id for c in cats]
        self.assertEqual(len(ids), len(set(ids)), "category ids must be unique")
        for c in cats:
            for r in c.roots:
                self.assertNotEqual(core.norm(r), core.norm(self.home), f"{c.id} must never target HOME")


class TestTrash(FakeHome):
    def test_refuses_outside_home(self):
        outside = self.tmp / "outside.txt"
        outside.write_text("x")
        res = core.trash_items([str(outside)])
        self.assertTrue(outside.exists())
        self.assertTrue(res["errors"])

    def test_refuses_protected_folders(self):
        (self.home / "Documents").mkdir()
        res = core.trash_items([str(self.home), str(self.home / "Documents")])
        self.assertTrue((self.home / "Documents").exists())
        self.assertEqual(len(res["errors"]), 2)

    @unittest.skipIf(sys.platform.startswith("win"), "Windows uses the real Recycle Bin")
    def test_moves_file_to_trash(self):
        f = self.write("Downloads/big.iso", 2048)
        res = core.trash_items([str(f)])
        self.assertFalse(f.exists())
        self.assertEqual(res["moved"], 1)
        self.assertEqual(res["freed"], 2048)

    def test_linux_trash_spec(self):
        f = self.write("Downloads/a b.txt", 5)
        core._trash_linux(str(f))
        base = self.home / ".local" / "share" / "Trash"
        self.assertTrue((base / "files" / "a b.txt").exists())
        info = (base / "info" / "a b.txt.trashinfo").read_text()
        self.assertIn("[Trash Info]", info)
        self.assertIn("a%20b.txt", info)
        self.assertIn("DeletionDate=", info)

    def test_unique_names_never_overwrite(self):
        d = self.home / "t"
        d.mkdir()
        (d / "a.txt").write_text("1")
        self.assertEqual(core._unique(d, "a.txt").name, "a 2.txt")


class TestFinders(FakeHome):
    def test_large_files_threshold_and_skips(self):
        self.write("Movies/big.mp4", 3 * 1024 * 1024)
        self.write("Movies/small.mp4", 1024)
        self.write(".hidden/big.bin", 3 * 1024 * 1024)
        self.write("Library/Caches/big.bin", 3 * 1024 * 1024)
        self.write("AppData/big.bin", 3 * 1024 * 1024)
        res = core.find_large_files(str(self.home), min_mb=2)
        names = [r["name"] for r in res]
        self.assertIn("big.mp4", names)
        self.assertNotIn("small.mp4", names)
        self.assertEqual(res[0]["kind"], "video")
        self.assertEqual(len(res), 1)

    def test_duplicates(self):
        data = os.urandom(700_000)
        a = self.write("Pictures/a.jpg", data=data)
        b = self.write("Downloads/a copy.jpg", data=data)
        self.write("Downloads/other.jpg", data=os.urandom(700_000))  # same size, different content
        os.utime(a, (1_000_000_000, 1_000_000_000))  # a is the older "original"
        groups = core.find_duplicates(str(self.home), min_kb=100)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["files"][0]["path"], str(a))
        self.assertEqual(groups[0]["files"][1]["path"], str(b))
        self.assertEqual(groups[0]["wasted"], 700_000)

    @unittest.skipIf(sys.platform.startswith("win"), "hard links behave differently")
    def test_hardlinks_are_not_duplicates(self):
        a = self.write("x/a.bin", 600_000)
        os.link(a, self.home / "x" / "b.bin")
        self.assertEqual(core.find_duplicates(str(self.home), min_kb=100), [])

    def test_same_head_and_tail_but_different_middle(self):
        head, tail = os.urandom(70_000), os.urandom(70_000)
        self.write("x/a", data=head + b"A" * 300_000 + tail)
        self.write("x/b", data=head + b"B" * 300_000 + tail)
        self.assertEqual(core.find_duplicates(str(self.home), min_kb=100), [])

    def test_space_lens_sorted(self):
        self.write("big/f", 5000)
        self.write("small/f", 10)
        res = core.space_lens(str(self.home))
        self.assertEqual(res["children"][0]["name"], "big")
        self.assertEqual(res["total"], 5010)

    def test_cancel(self):
        d = self.home / "many"
        d.mkdir()
        for i in range(2100):  # scanners check for cancel every 1000–2000 entries
            (d / f"f{i}").touch()
        with self.assertRaises(core.Cancelled):
            core.find_large_files(str(self.home), min_mb=0, cancel=lambda: True)
        with self.assertRaises(core.Cancelled):
            core.tree_size(str(self.home), cancel=lambda: True)


class TestStartupAndMisc(FakeHome):
    @unittest.skipUnless(core.OS == "linux", "linux only")
    def test_linux_startup_rejects_paths(self):
        for bad in ["../evil.desktop", "/etc/passwd", "x.sh"]:
            with self.assertRaises(PermissionError):
                core.set_startup(bad, False)

    @unittest.skipUnless(core.OS == "mac", "mac only")
    def test_mac_startup_rejects_system_agents(self):
        with self.assertRaises(PermissionError):
            core.set_startup("/Library/LaunchDaemons/com.example.plist", False)

    def test_system_info_shape(self):
        info = core.system_info()
        self.assertGreater(info["disk"]["total"], 0)
        self.assertIn(info["os"], ("mac", "windows", "linux"))

    def test_list_startup_runs(self):
        self.assertIsInstance(core.list_startup(), list)

    def test_parse_human(self):
        self.assertEqual(core._parse_human("1.5 GB"), 1_500_000_000)
        self.assertEqual(core._parse_human("300 kB"), 300_000)
        self.assertEqual(core._parse_human("garbage"), 0)

    def test_kind_of(self):
        self.assertEqual(core.kind_of("x.MKV"), "video")
        self.assertEqual(core.kind_of("x.dmg"), "installer")
        self.assertEqual(core.kind_of("x.zzz"), "other")


if __name__ == "__main__":
    unittest.main()
