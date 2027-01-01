# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Concurrent original material observations share one real, disposable SQLite history."""
import atexit
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing, contextmanager, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import unittest
from unittest.mock import patch

# Keep standalone suite discovery away from any installed game.
_data = TemporaryDirectory(prefix="atelier-history-")
atexit.register(_data.cleanup)
Path(_data.name, "mr_config.json").write_text(json.dumps({"paks": _data.name}), encoding="utf-8")
with patch.dict(os.environ, ATELIER_DATA_DIR=_data.name):
    from atelier import config, index, jobs, texture_history as history


OWNERS = tuple(f"Characters/1000/1000001/Materials/MI_Test{i}" for i in range(4))
TEXTURE = "Characters/1000/1000001/Textures/T_Cloth"
DATA = {"textures": {"BaseColor": TEXTURE}, "texture_classes": {"BaseColor": "Texture2D"}}


def after_batch(callback):
    """Interrupt the real transaction between its updates and its commit."""
    connect = sqlite3.connect

    class Connection(sqlite3.Connection):
        def executemany(self, sql, rows):
            result = super().executemany(sql, rows)
            callback()
            return result

    return patch.object(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Connection))


class HistoryTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(config, "DATA_ROOT", root))
        self.path = Path(root, "_state", "texture-history.sqlite3")
        self.lookup = {p.lower() + ".uasset": (p + ".uasset", "stock.utoc", history.MOUNT)
                       for p in (*OWNERS, TEXTURE)}
        self.removed = self.lookup.copy()
        del self.removed[TEXTURE.lower() + ".uasset"]
        self.enterContext(patch.object(index, "ensure_index", return_value=list(self.lookup.values())))
        self.enterContext(patch.object(index, "index_lookup", return_value=self.lookup))
        self.enterContext(patch.object(index, "index_warnings", return_value=[]))
        self.enterContext(patch.object(history, "_moves", return_value={}))

    def observe(self, owner=OWNERS[0]):
        history.observe(history.MOUNT + owner, DATA)

    def owners(self):
        return history.material_candidates(TEXTURE, "BaseColor")

    @contextmanager
    def slow_writer(self):
        inserted, release = Event(), Event()

        def pause():
            inserted.set()
            self.assertTrue(release.wait(5))

        with ThreadPoolExecutor(max_workers=4) as pool, after_batch(pause):
            first = pool.submit(self.observe)
            try:
                self.assertTrue(inserted.wait(5))
                yield pool
            finally:
                release.set()
                first.result(timeout=5)

    def test_four_materials_survive_one_commit_slower_than_sqlite_busy_timeout(self):
        ready = Barrier(4, timeout=5)

        def checked():
            ready.wait()
            return []

        with redirect_stderr(StringIO()) as errors, self.slow_writer() as pool:
            with patch.object(index, "index_warnings", side_effect=checked):
                others = [pool.submit(self.observe, owner) for owner in OWNERS[1:]]
                ready.wait()
                wait(others, timeout=0.8)  # Keep the first transaction open beyond 0.5 s.
        for task in others:
            task.result()
        self.assertEqual(self.owners(), set(OWNERS), errors.getvalue())
        self.assertEqual(errors.getvalue(), "")

    def test_eight_simultaneous_previews_record_the_same_binding_once(self):
        ready = Barrier(8, timeout=5)
        writes = []

        def preview():
            ready.wait()
            self.observe()

        with after_batch(lambda: writes.append(1)), ThreadPoolExecutor(max_workers=8) as pool:
            requests = [pool.submit(preview) for _ in range(8)]
            for task in requests:
                task.result(timeout=5)
            self.observe()
        self.assertEqual(self.owners(), {OWNERS[0]})
        self.assertEqual(len(writes), 1)

    def test_cancellation_while_waiting_never_writes_or_suppresses_a_retry(self):
        cancel = Event()

        def queued():
            with jobs.cancellation_scope(cancel):
                self.observe(OWNERS[1])

        with self.slow_writer() as pool, patch.object(index, "index_warnings", side_effect=cancel.set):
            with self.assertRaises(jobs.Cancelled):
                pool.submit(queued).result(timeout=2)
        self.assertEqual(self.owners(), {OWNERS[0]})
        self.observe(OWNERS[1])
        self.assertEqual(self.owners(), set(OWNERS[:2]))

    def test_cancel_during_insert_rolls_back_and_allows_an_independent_retry(self):
        cancel = Event()
        with jobs.cancellation_scope(cancel), after_batch(cancel.set), self.assertRaises(jobs.Cancelled):
            self.observe()
        self.assertEqual(self.owners(), set())
        self.observe()
        self.assertEqual(self.owners(), {OWNERS[0]})

    def test_compare_retires_the_observation_already_in_flight(self):
        started = Event()

        def compare():
            started.set()
            history.compare(self.removed)

        with self.slow_writer() as pool:
            pending = pool.submit(compare)
            self.assertTrue(started.wait(5))
            wait([pending], timeout=0.2)
        pending.result()
        self.assertEqual(history.retired(), {TEXTURE: [(OWNERS[0], "BaseColor")]})
        self.observe()
        self.assertEqual(self.owners(), {OWNERS[0]})

    def test_reset_during_insert_rejects_old_data_even_if_the_mount_is_unchanged(self):
        with after_batch(config.invalidate_asset_evidence):
            self.observe()
        self.assertEqual(self.owners(), set())
        self.observe()
        self.assertEqual(self.owners(), {OWNERS[0]})

    def test_reset_during_retirement_preserves_the_last_good_binding_until_a_fresh_compare(self):
        self.observe()
        with after_batch(config.invalidate_asset_evidence):
            history.compare(self.removed)
        self.assertEqual(self.owners(), {OWNERS[0]})
        history.compare(self.removed)
        self.assertEqual(history.retired(), {TEXTURE: [(OWNERS[0], "BaseColor")]})

    def test_a_retirement_during_lookup_discards_the_old_result(self):
        self.observe()

        def retire():
            old = self.lookup
            history.compare(self.removed)
            return old

        with patch.object(index, "index_lookup", side_effect=retire):
            self.observe()
        self.assertEqual(history.retired(), {TEXTURE: [(OWNERS[0], "BaseColor")]})
        self.assertEqual(self.owners(), set())
        self.observe()
        self.assertEqual(self.owners(), {OWNERS[0]})

    def test_the_initial_index_build_can_still_record_its_first_observation(self):
        def cold():
            history.compare(self.lookup)
            return list(self.lookup.values())

        with patch.object(index, "ensure_index", side_effect=cold) as build:
            self.observe()
            build.assert_called_once()
        self.assertEqual(self.owners(), {OWNERS[0]})

    def test_old_observation_cannot_revive_a_binding_retired_during_validation(self):
        self.observe()
        with patch.object(index, "index_warnings", side_effect=lambda: history.compare(self.removed)):
            self.observe()
        self.assertEqual(history.retired(), {TEXTURE: [(OWNERS[0], "BaseColor")]})
        self.observe()
        self.assertEqual(self.owners(), {OWNERS[0]})

    def test_external_writer_failure_does_not_cache_success_or_repeat_a_saved_write(self):
        self.observe()
        with closing(sqlite3.connect(self.path)) as external, redirect_stderr(StringIO()) as errors:
            external.execute("BEGIN IMMEDIATE")
            self.observe()
            self.observe(OWNERS[1])
            self.assertEqual(self.owners(), {OWNERS[0]})
        self.assertEqual(errors.getvalue().count("database is locked"), 1)
        self.observe(OWNERS[1])
        self.assertEqual(self.owners(), set(OWNERS[:2]))

    def test_read_only_history_preserves_old_rows_and_does_not_mask_a_later_retry(self):
        self.observe()
        connect = sqlite3.connect

        def read_only(path, **kwargs):
            return connect(path.as_uri() + "?mode=ro", uri=True, **kwargs)

        with patch.object(sqlite3, "connect", read_only), redirect_stderr(StringIO()) as errors:
            self.observe(OWNERS[1])
        self.assertIn("Could not record texture history", errors.getvalue())
        self.assertEqual(self.owners(), {OWNERS[0]})
        self.observe(OWNERS[1])
        self.assertEqual(self.owners(), set(OWNERS[:2]))

    def test_wrong_mount_wrong_class_and_partial_index_cannot_create_history(self):
        for path in (OWNERS[0], TEXTURE):
            key = path.lower() + ".uasset"
            with patch.dict(self.lookup, {key: (path + ".uasset", "stock.utoc", "Marvel/Content/Marvel_LQ/")}):
                self.observe()
        with patch.dict(DATA["texture_classes"], BaseColor="TextureCube"):
            self.observe()
        with patch.object(index, "index_warnings", return_value=[{"container": "incomplete"}]):
            self.observe()
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
