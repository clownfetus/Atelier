# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Project backups: the content store, settling, limits, low disk and restoring a copy."""
from collections import namedtuple
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import backups, kept_settings  # noqa: E402

Usage = namedtuple("Usage", "total used free")
PLENTY = Usage(1000 * backups.GB, 100 * backups.GB, 900 * backups.GB)


class Clock:
    def __init__(self, start=1_800_000_000.0):
        self.now = start

    def __call__(self):
        return self.now


class BackupStore(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-backups-")
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.data = base / "data"
        self.projects = self.data / "assets" / "projects"
        self.folder = base / "Atelier Backups"
        self.projects.mkdir(parents=True)
        self.clock = Clock()
        self.usage = PLENTY
        self.restored = []
        self.store = backups.Backups(
            self.data, self.projects, environ={}, default=str(self.folder), clock=self.clock,
            disk_usage=lambda _path: self.usage, after_restore=self.restored.append)

    def project(self, name, files):
        root = self.projects / name
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode() if isinstance(text, str) else text)
        root.mkdir(parents=True, exist_ok=True)
        return root

    def rewrite_file(self, path, content):
        # The backup change detector uses size and mtime, not the simulated
        # scheduler clock. Explicitly advance mtime even on a coarse clock.
        before = path.stat()
        path.write_bytes(content)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000_000))

    def objects(self):
        return sorted(p for p in (self.folder / "objects").rglob("*") if p.is_file())

    def manifests(self, name):
        return sorted((self.folder / "snapshots" / backups.slug(name)).glob("*.json"))

    def test_identical_files_are_stored_once(self):
        self.project("Alpha", {"a.txt": "same bytes", "nested/b.txt": "same bytes", "c.txt": "other"})
        self.project("Beta", {"copy.txt": "same bytes"})
        self.assertEqual(self.store.back_up("Alpha")["state"], "created")
        self.assertEqual(self.store.back_up("Beta")["state"], "created")
        self.assertEqual(len(self.objects()), 2)
        manifest = json.loads(self.manifests("Alpha")[0].read_text(encoding="utf-8"))
        self.assertEqual(manifest["project"], "Alpha")
        self.assertEqual(manifest["reason"], "manual")
        self.assertEqual({row["path"] for row in manifest["files"]}, {"a.txt", "nested/b.txt", "c.txt"})
        for row in manifest["files"]:
            self.assertEqual(set(row), {"path", "size", "mtime_ns", "sha256"})
            digest = row["sha256"]
            self.assertTrue((self.folder / "objects" / digest[:2] / digest[2:]).is_file())
        self.assertFalse(any((self.folder / "tmp").iterdir()))

    def test_unchanged_project_is_skipped_and_a_change_is_backed_up(self):
        root = self.project("Alpha", {"a.txt": "one"})
        self.assertEqual(self.store.back_up("Alpha")["state"], "created")
        self.clock.now += 60
        self.assertEqual(self.store.back_up("Alpha", "settled")["state"], "unchanged")
        self.assertEqual(len(self.manifests("Alpha")), 1)
        self.rewrite_file(root / "a.txt", b"two")
        self.assertEqual(self.store.back_up("Alpha", "settled")["state"], "created")
        self.assertEqual(len(self.manifests("Alpha")), 2)
        self.assertEqual([row["reason"] for row in self.store.list("Alpha")], ["settled", "manual"])

    def test_settled_backup_waits_for_the_settle_time(self):
        root = self.project("Alpha", {"a.txt": "one"})
        monotonic = Clock(100.0)
        scheduler = backups.Scheduler(self.store, clock=monotonic)
        self.assertEqual(scheduler.tick(), [])  # First sight: starts the settle timer.
        monotonic.now += 119
        self.assertEqual(scheduler.tick(), [])
        monotonic.now += 2
        [result] = scheduler.tick()
        self.assertEqual((result["state"], result["snapshot"].rsplit("-", 1)[1]), ("created", "settled"))
        monotonic.now += 500
        self.assertEqual(scheduler.tick(), [])  # Nothing changed since.
        (root / "a.txt").write_text("edited", encoding="utf-8")
        os.utime(root / "a.txt", ns=(1, 1))
        self.assertEqual(scheduler.tick(), [])  # Changed: the timer restarts.
        monotonic.now += 60
        (root / "b.txt").write_text("still editing", encoding="utf-8")
        self.assertEqual(scheduler.tick(), [])
        monotonic.now += 121
        [result] = scheduler.tick()
        self.assertEqual(result["state"], "created")
        self.assertEqual(len(self.manifests("Alpha")), 2)

    def test_scheduler_does_nothing_while_backups_are_off(self):
        self.project("Alpha", {"a.txt": "one"})
        self.store.update_settings(enabled=False)
        monotonic = Clock(0.0)
        scheduler = backups.Scheduler(self.store, clock=monotonic)
        scheduler.tick()
        monotonic.now += 1000
        self.assertEqual(scheduler.tick(), [])
        self.assertEqual(self.store.back_up("Alpha", "before-update")["state"], "off")
        self.assertEqual(self.store.back_up("Alpha", "manual")["state"], "created")

    def test_scheduler_skips_a_project_already_backed_up(self):
        self.project("Alpha", {"a.txt": "one"})
        self.store.back_up("Alpha")
        monotonic = Clock(0.0)
        scheduler = backups.Scheduler(self.store, clock=monotonic)
        scheduler.tick()
        monotonic.now += 1000
        self.assertEqual(scheduler.tick(), [])
        self.assertEqual(len(self.manifests("Alpha")), 1)

    def test_scheduler_thread_stops_cleanly(self):
        scheduler = backups.Scheduler(self.store, interval=0.01)
        scheduler.start()
        self.assertTrue(scheduler.stop(2))

    def test_limit_removes_oldest_but_keeps_latest_of_each_project(self):
        alpha = self.project("Alpha", {"big.bin": os.urandom(4000)})
        self.project("Beta", {"big.bin": os.urandom(4000)})
        self.store.back_up("Beta")  # Oldest of all, but Beta's only backup.
        for _ in range(3):
            self.clock.now += 10
            self.rewrite_file(alpha / "big.bin", os.urandom(4000))
            self.assertEqual(self.store.back_up("Alpha")["state"], "created")
        self.assertEqual(len(self.manifests("Alpha")), 3)
        latest_alpha = self.manifests("Alpha")[-1].name
        # Room for about two backups' objects.
        stored = kept_settings.read(self.data, "backups")
        kept_settings.write(self.data, "backups", {**stored, "max_gb": 9500 / backups.GB})
        removed = self.store.prune()
        self.assertTrue(removed)
        self.assertEqual(len(self.manifests("Beta")), 1)
        self.assertIn(latest_alpha, [path.name for path in self.manifests("Alpha")])
        self.assertLessEqual(self.store.total_bytes(), 9500 + 2000)
        # Every remaining manifest still has all its objects; nothing else is kept.
        referenced = set()
        for path in (self.folder / "snapshots").rglob("*.json"):
            for row in json.loads(path.read_text(encoding="utf-8"))["files"]:
                referenced.add(row["sha256"])
        self.assertEqual({p.parent.name + p.name for p in self.objects()}, referenced)

    def test_backups_in_the_same_second_keep_the_newest(self):
        root = self.project("One", {"a.bin": b"first"})
        atomic_json = backups._atomic_json

        def write_with_coarse_timestamp(path, data):
            atomic_json(path, data)
            os.utime(path, ns=(1_790_000_000_000_000_000,) * 2)

        with patch.object(backups, "_atomic_json", side_effect=write_with_coarse_timestamp):
            first = self.store.back_up("One", "before-experiment")["snapshot"]
            (root / "a.bin").write_bytes(b"newest bytes")
            newest = self.store.back_up("One", "before-copy-back")["snapshot"]
        self.assertEqual([row["id"] for row in self.store.list("One")], [newest, first])
        self.assertEqual(self.store.back_up("One", "manual")["state"], "unchanged")
        self.store._prune(str(self.folder), {"max_gb": 1 / backups.GB})
        self.assertEqual([row["id"] for row in self.store.list("One")], [newest])
        restored = Path(self.store.restore(newest)["path"])
        self.assertEqual((restored / "a.bin").read_bytes(), b"newest bytes")

    def test_same_second_order_survives_restart_and_more_than_nine_backups(self):
        root = self.project("One", {"a.bin": b"original"})
        atomic_json = backups._atomic_json

        def write_with_coarse_timestamp(path, data):
            atomic_json(path, data)
            os.utime(path, ns=(1_790_000_000_000_000_000,) * 2)

        ids = []
        with patch.object(backups, "_atomic_json", side_effect=write_with_coarse_timestamp):
            for i in range(12):
                (root / "a.bin").write_bytes(bytes(i + 1))
                result = self.store.back_up("One", "manual")
                self.assertEqual(result["state"], "created")
                ids.append(result["snapshot"])
            fresh = backups.Backups(self.data, self.projects, environ={}, default=str(self.folder),
                                    clock=self.clock, disk_usage=lambda _path: self.usage)
            (root / "a.bin").write_bytes(b"last after restart")
            ids.append(fresh.back_up("One", "manual")["snapshot"])
        self.assertEqual([row["id"] for row in fresh.list("One")], list(reversed(ids)))
        fresh._prune(str(self.folder), {"max_gb": 1 / backups.GB})
        self.assertEqual([row["id"] for row in fresh.list("One")], [ids[-1]])

    def test_same_second_prunes_oldest_across_projects_not_reason_or_project_name(self):
        alpha = self.project("Alpha", {"a.bin": b"alpha first"})
        beta = self.project("Beta", {"a.bin": b"beta first"})
        atomic_json = backups._atomic_json

        def write_with_coarse_timestamp(path, data):
            atomic_json(path, data)
            os.utime(path, ns=(1_790_000_000_000_000_000,) * 2)

        with patch.object(backups, "_atomic_json", side_effect=write_with_coarse_timestamp):
            oldest = self.store.back_up("Alpha", "before-experiment")["snapshot"]
            beta_first = self.store.back_up("Beta", "before-copy-back")["snapshot"]
            (alpha / "a.bin").write_bytes(b"alpha second bytes")
            alpha_latest = self.store.back_up("Alpha")["snapshot"]
            (beta / "a.bin").write_bytes(b"beta second bytes")
            beta_latest = self.store.back_up("Beta")["snapshot"]
        oldest_path = self.folder / "snapshots" / f"{oldest}.json"
        room = self.store.total_bytes() - oldest_path.stat().st_size - len(b"alpha first")
        self.assertEqual(self.store._prune(str(self.folder), {"max_gb": room / backups.GB}), [oldest])
        self.assertEqual([row["id"] for row in self.store.list("Alpha")], [alpha_latest])
        self.assertEqual([row["id"] for row in self.store.list("Beta")], [beta_latest, beta_first])

    def test_legacy_same_second_tie_keeps_both_until_a_new_snapshot(self):
        root = self.project("One", {"a.bin": b"first"})
        first = self.store.back_up("One", "before-experiment")["snapshot"]
        (root / "a.bin").write_bytes(b"second bytes")
        second = self.store.back_up("One", "before-copy-back")["snapshot"]
        stamp = first.split("/", 1)[1][:16]
        legacy = []
        for snapshot, reason in ((first, "before-experiment"), (second, "before-copy-back")):
            path = self.folder / "snapshots" / f"{snapshot}.json"
            old = self.folder / "snapshots" / backups.slug("One") / f"{stamp}-{reason}.json"
            if path != old:
                path.rename(old)
            os.utime(old, ns=(1_790_000_000_000_000_000,) * 2)
            legacy.append(f"{backups.slug('One')}/{old.stem}")
        self.assertEqual(self.store._prune(str(self.folder), {"max_gb": 1 / backups.GB}), [])
        self.assertEqual({row["id"] for row in self.store.list("One")}, set(legacy))
        (root / "a.bin").write_bytes(b"third and newest bytes")
        newest = self.store.back_up("One", "manual")["snapshot"]
        self.store._prune(str(self.folder), {"max_gb": 1 / backups.GB})
        self.assertEqual([row["id"] for row in self.store.list("One")], [newest])
        self.assertEqual((Path(self.store.restore(newest)["path"]) / "a.bin").read_bytes(), b"third and newest bytes")

    def test_limit_never_removes_the_only_backups(self):
        self.project("Alpha", {"big.bin": os.urandom(5000)})
        self.project("Beta", {"big.bin": os.urandom(5000)})
        kept_settings.write(self.data, "backups", {"max_gb": 1 / backups.GB})
        self.store.back_up("Alpha")
        self.store.back_up("Beta")
        self.assertEqual((len(self.manifests("Alpha")), len(self.manifests("Beta"))), (1, 1))

    def test_low_disk_stops_and_warns(self):
        self.project("Alpha", {"a.txt": "one"})
        self.usage = Usage(100 * backups.GB, 98.5 * backups.GB, int(1.5 * backups.GB))
        result = self.store.back_up("Alpha")
        self.assertEqual(result["state"], "low-disk")
        self.assertIn("Backups stopped", result["message"])
        self.assertFalse(self.folder.exists())
        status = self.store.status()
        self.assertEqual(status["state"], "stopped")
        self.assertIn("Free up space", status["warning"])
        # 5 % of a large drive is more than 2 GB.
        self.usage = Usage(1000 * backups.GB, 955 * backups.GB, 45 * backups.GB)
        self.assertEqual(self.store.back_up("Alpha")["state"], "low-disk")
        self.usage = PLENTY
        self.assertEqual(self.store.back_up("Alpha")["state"], "created")

    def test_restore_creates_a_copy_and_never_overwrites(self):
        root = self.project("Alpha", {"a.txt": "original", "nested/deep/b.bin": b"\x00\x01", "empty/.keep": ""})
        (root / "empty" / ".keep").unlink()
        snapshot = self.store.back_up("Alpha")["snapshot"]
        (root / "a.txt").write_text("edited later", encoding="utf-8")
        result = self.store.restore(snapshot)
        self.assertRegex(result["name"], r"^Alpha \(restored \d{4}-\d{2}-\d{2}\)$")
        copy = self.projects / result["name"]
        self.assertEqual((copy / "a.txt").read_text(encoding="utf-8"), "original")
        self.assertEqual((copy / "nested" / "deep" / "b.bin").read_bytes(), b"\x00\x01")
        self.assertTrue((copy / "empty").is_dir())
        self.assertEqual((root / "a.txt").read_text(encoding="utf-8"), "edited later")
        self.assertEqual(self.restored, [str(copy)])
        second = self.store.restore(snapshot)
        self.assertEqual(second["name"], result["name"] + " 2")
        self.assertFalse(any((self.data / "_cache" / "backup-restore").iterdir()))

    def test_restore_rejects_unknown_or_unsafe_snapshots(self):
        self.project("Alpha", {"a.txt": "one"})
        snapshot = self.store.back_up("Alpha")["snapshot"]
        for bad in ("../../etc/passwd", "Alpha/../../x", "", None, snapshot + "x/.."):
            with self.assertRaises(backups.BackupError):
                self.store.restore(bad)
        path = self.manifests("Alpha")[0]
        data = json.loads(path.read_text(encoding="utf-8"))
        data["files"][0]["path"] = "../escape.txt"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(backups.BackupError):
            self.store.restore(snapshot)
        self.assertFalse((self.projects.parent / "escape.txt").exists())

    def test_folder_inside_the_data_folder_is_refused(self):
        for folder in (self.data, self.data / "Backups", self.projects / "Backups", self.data.parent):
            with self.assertRaises(backups.BackupError) as caught:
                self.store.update_settings(folder=str(folder))
            self.assertIn("outside", str(caught.exception))
        with self.assertRaises(backups.BackupError):
            self.store.update_settings(folder="relative/folder")
        elsewhere = Path(self.temp.name) / "Elsewhere"
        settings = self.store.update_settings(folder=str(elsewhere), max_gb=5, enabled=False)
        self.assertEqual((settings["folder"], settings["max_gb"], settings["enabled"]), (str(elsewhere), 5, False))
        with self.assertRaises(backups.BackupError):
            self.store.update_settings(max_gb=0)
        with self.assertRaises(backups.BackupError):
            self.store.update_settings(enabled="yes")

    def test_settings_survive_in_the_kept_settings_file(self):
        self.store.update_settings(max_gb=7)
        path = Path(kept_settings.path(self.data))
        self.assertEqual(path.parent.name, "_preferences")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["backups"]["max_gb"], 7)
        fresh = backups.Backups(self.data, self.projects, environ={}, default=str(self.folder))
        self.assertEqual(fresh.settings()["max_gb"], 7)

    def test_default_folder_is_outside_the_data_folder(self):
        home = Path(self.temp.name) / "home"
        folder = backups.default_folder({}, self.data, home=str(home))
        expected = home / ("Documents/Atelier Backups" if os.name == "nt" else "Atelier Backups")
        self.assertEqual(Path(folder), expected)
        isolated = backups.default_folder({"ATELIER_DATA_DIR": str(self.data)}, self.data)
        self.assertEqual(Path(isolated), Path(os.path.realpath(self.data.parent)) / "data Backups")
        self.assertFalse(backups.inside(isolated, self.data))
        self.assertEqual(backups.default_folder({"ATELIER_BACKUP_DIR": str(home / "x")}, self.data),
                         os.path.realpath(home / "x"))

    def test_export_exclusions_are_left_out(self):
        root = self.project("Alpha", {"Characters/a.png": "texture", ".atelier-trash/old.png": "deleted",
                                       ".atelier/transactions/1/journal.json": "{}"})
        self.store.back_up("Alpha")
        manifest = json.loads(self.manifests("Alpha")[0].read_text(encoding="utf-8"))
        self.assertEqual([row["path"] for row in manifest["files"]], ["Characters/a.png"])
        self.assertTrue((root / ".atelier-trash" / "old.png").exists())

    def test_status_lists_projects_and_sizes(self):
        self.project("Alpha", {"a.txt": "one"})
        self.project("Beta", {"b.txt": "two"})
        self.store.back_up("Alpha")
        status = self.store.status()
        self.assertEqual(status["state"], "on")
        self.assertGreater(status["total_bytes"], 0)
        rows = {row["name"]: row for row in status["projects"]}
        self.assertEqual(rows["Alpha"]["count"], 1)
        self.assertEqual(rows["Alpha"]["latest"]["reason"], "manual")
        self.assertEqual((rows["Beta"]["count"], rows["Beta"]["latest"]), (0, None))
        self.assertEqual([r["state"] for r in self.store.back_up_all("before-update")], ["unchanged", "created"])

    def test_concurrent_backups_of_one_project_store_it_once(self):
        import threading
        self.project("Alpha", {f"f{i}.txt": f"file {i}" for i in range(40)})
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.store.back_up("Alpha")["state"]))
                   for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["created", "unchanged", "unchanged", "unchanged"])
        self.assertEqual(len(self.manifests("Alpha")), 1)

    def test_interrupted_write_leaves_no_manifest(self):
        self.project("Alpha", {"a.txt": "one"})
        original = backups._atomic_json

        def crash(path, data):
            raise OSError(28, "No space left on device")
        backups._atomic_json = crash
        try:
            result = self.store.back_up("Alpha")
        finally:
            backups._atomic_json = original
        self.assertEqual(result["state"], "failed")
        self.assertEqual(self.manifests("Alpha"), [])
        self.assertEqual(self.store.back_up("Alpha")["state"], "created")


if __name__ == "__main__":
    unittest.main()
