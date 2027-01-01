# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Thumbnail delivery/jobs regressions using generated PNGs and fake native decoders only."""
import atexit
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from contextlib import ExitStack
import io
import json
import ntpath
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote, urlencode
from wsgiref.util import setup_testing_defaults

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-thumbnail-tests-")
os.environ["ATELIER_DATA_DIR"] = _data.name
from atelier import config as C, jobs, operations as O
from atelier.web import routes as R

_configured_thumb_dir = R.THUMBS_DIR


def _cleanup():
    R._observer.stop()
    R._observer.join()
    _data.cleanup()


atexit.register(_cleanup)


def call(path, body=None, project="A", query=None):
    env = {}
    setup_testing_defaults(env)
    payload = json.dumps(body).encode() if body is not None else b""
    env.update(REQUEST_METHOD="POST" if body is not None else "GET", PATH_INFO=path,
               QUERY_STRING=urlencode(query or {}), CONTENT_TYPE="application/json",
               CONTENT_LENGTH=str(len(payload)), **{"wsgi.input": io.BytesIO(payload)})
    if project is not None:
        env["HTTP_X_ATELIER_PROJECT"] = quote(project, safe="")
    response = []
    result = R.app(env, lambda status, headers, exc_info=None: response.append((status, dict(headers))))
    try:
        data = b"".join(result)
    finally:
        if hasattr(result, "close"): result.close()
    status, headers = response[0]
    if headers.get("Content-Type", "").startswith("application/json"):
        data = json.loads(data)
    return int(status.split()[0]), data, headers


def png(color="blue", size=(256, 128)):
    stream = io.BytesIO()
    Image.new("RGBA", size, color).save(stream, "PNG")
    return stream.getvalue()


class Thumbnails(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-thumbs-case-")
        self.root = Path(self.temp.name)
        self.projects = self.root / "projects"
        for project in ("A", "B"): (self.projects / project).mkdir(parents=True)
        self.cache = self.root / "cache"
        self.thumbs = self.cache / "thumbs"
        self.thumbs.mkdir(parents=True)
        self.events = []
        self.executor = ThreadPoolExecutor(max_workers=2)
        self.stack = ExitStack()
        self.stack.enter_context(patch.multiple(R._mesh_toc,
            _toc_cache={}, _toc_closed=False))
        self.stack.enter_context(patch.multiple(C, PROJECTS_ROOT=str(self.projects),
            IMPORT_ROOT=str(self.root / "imported"), _active_project="A"))
        self.stack.enter_context(patch.multiple(R, PROJECTS_ROOT=str(self.projects), IMPORT_ROOT=C.IMPORT_ROOT,
            _CACHE=str(self.cache), THUMBS_DIR=str(self.thumbs), _thumb_states={}, _thumb_files={},
            _thumb_executor=self.executor, _thumb_cancelled=threading.Event(), _push_sse=self.events.append,
            _thumb_views=OrderedDict(), _thumb_queue=OrderedDict(), _thumb_dispatches=0))
        self.base = self.stack.enter_context(patch.object(R._asset_cache, "cache_base", return_value=""))
        self.extract = self.stack.enter_context(patch.object(R, "extract_many", return_value={}))
        self.decode = self.stack.enter_context(patch.object(R, "decode_thumb", return_value=False))

    def tearDown(self):
        self.executor.shutdown(wait=True)
        self.stack.close()
        self.temp.cleanup()

    def request(self, names, retry=False, project="A", **scope):
        code, result, _ = call("/api/prefetch_thumbs", {"game_rels": names, "retry": retry, **scope}, project)
        self.assertEqual(code, 200, result)
        return result

    def status(self, names, project="A"):
        code, result, _ = call("/api/thumb_status", {"game_rels": names}, project)
        self.assertEqual(code, 200, result)
        return result

    def completed(self, names):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            result = self.status(names)
            if not result["pending"]: return result
            time.sleep(0.01)
        self.fail("Thumbnail fixture jobs did not finish")

    def cached_uasset(self, gr):
        base = self.root / "native" / gr
        base.parent.mkdir(parents=True, exist_ok=True)
        base.with_suffix(".uasset").write_bytes(b"fixture")
        return str(base)

    def stub_native_decoder(self, names, decode_png):
        # Emulate an already-extracted package; the scheduler now uses the
        # real decoder entry point instead of guessing a mip in the PAK.
        stems = {name: self.cached_uasset(name) for name in names}
        self.base.side_effect = stems.get
        def decode(uasset, target):
            name = Path(uasset).relative_to(self.root / "native").with_suffix("").as_posix()
            Path(target).write_bytes(decode_png(name))
            return True
        self.decode.side_effect = decode

    def shutdown_thumbnails(self):
        # Close only the test's thumbnail pool. Other tests share the process-lifetime services.
        with patch.object(R.import_server, "shutdown"), patch.object(R, "_observer"), \
                patch.object(R, "_png_handler"), patch("atelier.tools._shutdown"):
            self.assertTrue(R.shutdown(1))

    def test_toc_cache_outlives_busy_jobs_but_cannot_be_refilled_after_shutdown(self):
        thumb = R._mesh_toc
        thumb._toc_cache["cached.utoc"] = object()
        with patch.object(R.jobs, "shutdown", return_value=False):
            self.assertFalse(R.shutdown(0))
        self.assertIn("cached.utoc", thumb._toc_cache)
        # A mesh lookup can finish parsing after the thumbnail pool has drained.
        def finish_during_parse(path):
            self.shutdown_thumbnails()
            return Mock(entry_count=0)
        (self.root / "late.utoc").touch()
        with patch.object(thumb, "PAKS", str(self.root)), \
                patch.object(thumb.io_lib, "parse_toc", side_effect=finish_during_parse) as parse, \
                patch.object(thumb.io_lib, "parse_dir_index", return_value=[]):
            thumb._get_toc("late.utoc")
            self.assertEqual(thumb._toc_cache, {})
            self.assertIsNone(thumb._get_toc("late.utoc"))
            parse.assert_called_once()
        self.shutdown_thumbnails()
        self.assertEqual(thumb._toc_cache, {})

    def test_setup_change_drops_an_old_mesh_directory_even_if_it_finishes_late(self):
        cache = R._mesh_toc
        (self.root / 'old.utoc').touch()
        (self.root / 'unrelated.utoc').touch()
        def parse(_path):
            cache.clear_toc_cache()
            return Mock()
        with patch.object(cache, 'PAKS', str(self.root)), \
                patch.object(cache.io_lib, 'parse_toc', side_effect=parse) as load, \
                patch.object(cache.io_lib, 'parse_dir_index', return_value=[]):
            self.assertIsNone(cache._get_toc('old.utoc'))
            self.assertEqual(cache._toc_cache, {})
            load.assert_called_once_with(str(self.root / 'old.utoc'))

    def test_legacy_generated_thumb_does_not_block_regeneration(self):
        gr = "Textures/Rectangular"
        old = Path(R._CACHE) / "thumbs" / (gr + ".png")
        old.parent.mkdir(parents=True, exist_ok=True)
        striped = png("red", (128, 128))
        old.write_bytes(striped)
        # Use the real cache namespace inside the isolated test profile.
        self.assertNotEqual(Path(_configured_thumb_dir).name, "thumbs")
        with patch.object(R, "THUMBS_DIR", str(self.cache / Path(_configured_thumb_dir).name)):
            self.base.return_value = self.cached_uasset(gr)
            def decode(_source, target):
                Path(target).write_bytes(png("blue", (128, 64)))
                return True
            self.decode.side_effect = decode
            self.assertEqual(call("/api/thumb", query={"game_rel": gr})[0], 404)
            self.request([gr])
            self.assertEqual(self.completed([gr])["cached"], [gr])
            code, body, _ = call("/api/thumb", query={"game_rel": gr})
            self.assertEqual(code, 200)
            with Image.open(io.BytesIO(body)) as image:
                self.assertEqual(image.size, (128, 64))
                self.assertEqual(image.getpixel((0, 0)), (0, 0, 255, 255))
            self.assertEqual(old.read_bytes(), striped)

    def test_status_is_read_only_missing_after_restart_and_rejects_escape(self):
        result = self.status(["Textures/Missing"])
        self.assertEqual(result["missing"], ["Textures/Missing"])
        self.assertEqual(result["pending"], [])
        self.assertEqual(result["failed"], [])
        for path, body, query in (
            ("/api/thumb", None, {"game_rel": "../outside"}),
            ("/api/thumb_status", {"game_rels": ["../outside"]}, None),
            ("/api/prefetch_thumbs", {"game_rels": [{"game_rel": "Textures/A"}]}, None),
        ):
            self.assertEqual(call(path, body, query=query)[0], 400)
        code, _, headers = call("/api/thumb", query={"game_rel": "Textures/Missing"})
        self.assertEqual(code, 404)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_cached_and_project_png_priority_and_query_project_context(self):
        gr = "Textures/Same"
        blue, red, green = png("blue"), png("red"), png("green")
        for name, value in (("A", red), ("B", green)):
            target = self.projects / name / (gr + ".png")
            target.parent.mkdir(parents=True)
            target.write_bytes(value)
        self.assertEqual(call("/api/thumb", project=None,
                              query={"game_rel": gr, "_project": "B"})[1], green)
        shared = Path(R._thumb_path(gr)); shared.parent.mkdir(parents=True); shared.write_bytes(blue)
        self.assertEqual(call("/api/thumb", query={"game_rel": gr})[1], blue)
        self.assertEqual(self.request([gr])["cached"], [gr])
        shared.write_bytes(b"broken old cache")
        self.assertEqual(call("/api/thumb", query={"game_rel": gr})[1], red)
        # A legacy flat project image still uses the established route fallback.
        (self.projects / "A" / "Legacy.png").write_bytes(red)
        self.assertEqual(call("/api/thumb", query={"game_rel": "Textures/Legacy"})[1], red)

    def test_overlapping_clients_deduplicate_without_cancelling_other_batches(self):
        started, unblock = threading.Event(), threading.Event()
        a, b, c = "Textures/A", "Textures/B", "Textures/C"
        stems = {gr: self.cached_uasset(gr) for gr in (a, b, c)}
        self.base.side_effect = stems.get
        def decode(uasset, target):
            if uasset == stems[a] + ".uasset":
                started.set()
                if not unblock.wait(5): raise RuntimeError("fixture gate timeout")
            Path(target).write_bytes(png())
            return True
        self.decode.side_effect = decode
        try:
            self.request([a, b, a])
            self.assertTrue(started.wait(2))
            second = self.request([a, c], project="B")
            self.assertIn(a, second["pending"])
            self.assertEqual(sum(call.args[0] == stems[a] + ".uasset" for call in self.decode.call_args_list), 1)
            with self.assertRaises(O.BusyError):
                with O.change_all(): pass
        finally:
            unblock.set()
        self.assertCountEqual(self.completed([a, b, c])["cached"], [a, b, c])
        # A PNG can be visible to the status route before its worker sends the event.
        self.executor.shutdown(wait=True)
        self.assertEqual(self.decode.call_count, 3)
        self.assertCountEqual([event["game_rel"] for event in self.events if event.get("thumb_ready")], [a, b, c])
        self.assertEqual(self.status([a, b, c], project="B")["pending"], [])
        for name in (a, b, c):
            with Image.open(R._thumb_path(name)) as image: self.assertEqual(image.size, (128, 64))

    def test_new_viewport_skips_older_work_without_dropping_other_clients(self):
        entered, release = threading.Event(), threading.Event()
        old = [f"Textures/Old{i}" for i in range(12)]
        latest = [f"Textures/New{i}" for i in range(4)]
        other = ["Textures/Other", latest[0], old[-1]]
        calls = []
        active = {old[0], old[2]}
        texture = png()
        def decode(gr):
            calls.append(gr)
            if gr in active:
                entered.set()
                if not release.wait(3):
                    raise RuntimeError("fixture gate timeout")
            return texture
        self.stub_native_decoder(set(old + latest + other), decode)
        client = "a" * 32
        self.request(old, viewport=client, generation=1)
        try:
            self.assertTrue(entered.wait(2))
            self.request(other, viewport="b" * 32, generation=1, project="B")
            self.request(latest, viewport=client, generation=2)
            # A delayed request from the superseded range must not bring it back.
            self.request(old, viewport=client, generation=1)
            self.assertIn(old[-2], self.status(old)["missing"])
        finally:
            release.set()
        self.assertCountEqual(self.completed(other + latest)["cached"], set(other + latest))
        self.executor.shutdown(wait=True)
        called = calls
        self.assertNotIn(old[-2], called)
        self.assertEqual(len(called), len(set(called)))
        self.assertIn(old[0], called)

    def test_legacy_waiter_keeps_a_shared_queued_texture_after_the_viewport_leaves(self):
        entered, release = threading.Event(), threading.Event()
        old = [f"Textures/Wait{i}" for i in range(8)]
        picture = png()
        calls = []
        def decode(gr):
            calls.append(gr)
            if gr in {old[0], old[2]}:
                entered.set()
                if not release.wait(3):
                    raise RuntimeError("fixture gate timeout")
            return picture
        self.stub_native_decoder(old, decode)
        client = "a" * 32
        self.request(old, viewport=client, generation=1)
        try:
            self.assertTrue(entered.wait(2))
            self.request([old[-1]], project="B")
            self.request([], viewport=client, generation=2)
            self.assertEqual(self.status([old[-2], old[-1]])["missing"], [old[-2]])
        finally:
            release.set()
        self.assertEqual(self.completed([old[-1]])["cached"], [old[-1]])
        self.assertIn(old[0], calls)
        self.assertEqual(calls.count(old[-1]), 1)

    def test_viewport_identifiers_generations_and_batch_size_are_bounded(self):
        for invalid in ({"viewport": "a" * 33, "generation": 1},
                        {"viewport": "a" * 32, "generation": True},
                        {"viewport": "a" * 32}, {"generation": 1},
                        {"viewport": "a" * 32, "generation": 2**53},
                        {"viewport": "a" * 32, "generation": 1,
                         "game_rels": [f"Textures/Bound{i}" for i in range(257)]}):
            with self.subTest(invalid=invalid):
                self.assertEqual(call("/api/prefetch_thumbs", {"game_rels": ["Textures/X"], **invalid})[0], 400)
        self.decode.assert_not_called()
        self.extract.assert_not_called()

    def test_batch_uses_extractor_returned_paths(self):
        a, b = "Textures/A", "Textures/B"
        self.extract.return_value = {gr: self.cached_uasset(gr) for gr in (a, b)}
        def fallback(uasset, target):
            self.assertFalse(Path(target).exists())
            self.assertNotEqual(target, R._thumb_path(a))
            Path(target).write_bytes(png("red", (512, 256)))
            return True
        self.decode.side_effect = fallback
        self.request([a, b])
        self.assertCountEqual(self.completed([a, b])["cached"], [a, b])
        self.extract.assert_called_once_with([a, b], stage_output=True)
        self.assertEqual(self.decode.call_count, 2)
        # Cached files become visible before their decoder's temporary directory
        # is removed. Join the batch before asserting that cleanup has finished.
        self.executor.shutdown(wait=True)
        self.assertFalse(list(self.thumbs.glob(".decode-*")))
        self.assertFalse(list(self.thumbs.rglob(".thumb-*")))

    def test_decode_failures_are_terminal_and_retry_is_explicit_during_cooldown(self):
        gr = "Textures/Unsupported"
        self.base.return_value = self.cached_uasset(gr)
        self.request([gr])
        result = self.completed([gr])
        self.assertEqual(result["failed"], [gr])
        self.assertIn("could not be decoded", result["errors"][gr])
        calls = self.decode.call_count
        self.request([gr])
        self.assertEqual(self.decode.call_count, calls)
        self.decode.side_effect = lambda _, target: bool(Path(target).write_bytes(png()))
        self.request([gr], retry=True)
        self.assertEqual(self.completed([gr])["cached"], [gr])
        self.executor.shutdown(wait=True)
        self.assertTrue(any(event.get("thumb_failed") for event in self.events))
        self.assertEqual(self.decode.call_count, calls + 1)

    def test_missing_assets_and_batch_exception_never_remain_pending(self):
        self.request(["Textures/Absent"])
        self.assertEqual(self.completed(["Textures/Absent"])["failed"], ["Textures/Absent"])
        self.extract.side_effect = RuntimeError("extraction fixture failed")
        names = ["Textures/Bad1", "Textures/Bad2"]
        self.request(names)
        self.assertCountEqual(self.completed(names)["failed"], names)
        self.executor.shutdown(wait=True)
        self.assertFalse(any(event.get("thumb_ready") for event in self.events))

    def test_shutdown_cancels_running_fallback_decodes_and_releases_queued_batches(self):
        started = threading.Barrier(3, timeout=3)
        unblock = threading.Event()
        names = ["Textures/Running", "Textures/AlsoRunning", "Textures/Queued"]
        self.extract.side_effect = lambda requested, **_: {gr: self.cached_uasset(gr) for gr in requested}

        def decode(uasset, target):
            started.wait()
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and not unblock.wait(.01):
                jobs.checkpoint()
            self.fail("Running decode did not receive cancellation")

        self.decode.side_effect = decode
        for name in names:
            self.request([name])
        try:
            started.wait()
            self.shutdown_thumbnails()
            status = self.status(names)
            self.assertEqual(status["pending"], [])
            self.assertEqual(set(status["errors"].values()), {"Thumbnail generation cancelled."})
            code, _, _ = call("/api/prefetch_thumbs", {"game_rels": ["Textures/TooLate"]})
            self.assertEqual(code, 409)
            with O.change_all():
                pass
            self.assertFalse(list(self.thumbs.glob(".decode-*")))
        finally:
            unblock.set()

    def test_shutdown_leaves_the_shared_work_cache_intact_if_extraction_is_interrupted(self):
        from atelier.handlers import texture
        work = self.root / "work"
        previous = work / "Textures" / "Interrupted.uasset"
        previous.parent.mkdir(parents=True)
        previous.write_bytes(b"complete cached asset")
        started, unblock = threading.Event(), threading.Event()

        def extract(args):
            partial = Path(args[2]) / previous.relative_to(work)
            partial.parent.mkdir(parents=True, exist_ok=True)
            partial.write_bytes(b"partial native output")
            started.set()
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and not unblock.wait(.01):
                jobs.checkpoint()
            self.fail("Running extraction did not receive cancellation")

        with patch.object(R, "extract_many", texture.extract_many), \
                patch.object(texture, "WORK_IMPORT_ROOT", str(work)), \
                patch.object(texture, "prefers_retoc", return_value=False), \
                patch.object(texture, "uat", side_effect=extract):
            self.request(["Textures/Interrupted"])
            try:
                self.assertTrue(started.wait(3))
                self.shutdown_thumbnails()
                self.assertEqual(self.status(["Textures/Interrupted"])["errors"],
                                 {"Textures/Interrupted": "Thumbnail generation cancelled."})
                self.assertEqual(previous.read_bytes(), b"complete cached asset")
                self.assertFalse(list(self.root.glob(".extract-*")))
            finally:
                unblock.set()

    def test_atomic_publish_keeps_old_file_until_valid_replacement(self):
        gr = "Textures/Existing"
        target = Path(R._thumb_path(gr)); target.parent.mkdir(parents=True)
        old = png("red"); target.write_bytes(old)
        replace = os.replace
        def checked_replace(src, dst):
            self.assertEqual(target.read_bytes(), old)
            with Image.open(src) as image: image.verify()
            return replace(src, dst)
        with patch.object(R.os, "replace", side_effect=checked_replace):
            R._publish_thumb(gr, png("blue"))
        self.assertNotEqual(target.read_bytes(), old)
        with self.assertRaises(Exception): R._publish_thumb(gr, b"broken")
        with Image.open(target) as image: image.verify()
        self.assertFalse(list(target.parent.glob(".thumb-*")))

    def test_old_batch_cleanup_cannot_fail_a_new_retry(self):
        a, b = "Textures/Retry", "Textures/Slow"
        old_gate, retry_gate = threading.Event(), threading.Event()
        old_started, retry_started = threading.Event(), threading.Event()
        a_calls = 0
        stems = {gr: self.cached_uasset(gr) for gr in (a, b)}
        def decode(uasset, target):
            nonlocal a_calls
            if uasset == stems[a] + ".uasset":
                a_calls += 1
                if a_calls == 1: return False
                retry_started.set()
                if not retry_gate.wait(5): raise RuntimeError("retry fixture timeout")
            else:
                old_started.set()
                if not old_gate.wait(5): raise RuntimeError("old fixture timeout")
            Path(target).write_bytes(png())
            return True
        self.decode.side_effect = decode
        self.base.side_effect = stems.get
        try:
            self.request([a, b])
            self.assertTrue(old_started.wait(2))
            self.assertEqual(self.status([a])["failed"], [a])
            self.request([a], retry=True)
            self.assertTrue(retry_started.wait(2))
            old_gate.set()
            self.completed([b])
            time.sleep(0.05)
            self.assertEqual(self.status([a])["pending"], [a])
        finally:
            old_gate.set(); retry_gate.set()
        self.assertCountEqual(self.completed([a, b])["cached"], [a, b])

    def test_ready_publication_between_status_reads_is_reported_cached(self):
        gr = "Textures/PublicationRace"
        source = R._thumb_source
        first = True

        def publishing_source(name):
            nonlocal first
            if first:
                first = False
                # The initial lookup observed absence; the worker finishes before
                # the snapshot reads the job state. Reproduce without sleep/timing.
                R._publish_thumb(name, png())
                R._finish_thumb(name)
                return None
            return source(name)

        with patch.object(R, "_thumb_source", side_effect=publishing_source):
            result = self.status([gr])
        self.assertEqual(result["cached"], [gr])
        self.assertEqual(result["missing"], [])

    def test_windows_realpath_prefix_differences_preserve_contained_paths(self):
        # Windows realpath may return an extended-length child during concurrent
        # parent creation, although the root has already resolved without it.
        # Simulate both spellings deterministically on every test platform.
        for root, child in (
            (r"D:\cache\thumbs", r"\\?\D:\cache\thumbs\Textures\A"),
            (r"\\?\D:\cache\thumbs", r"D:\cache\thumbs\Textures\A"),
            (r"\\server\share\thumbs", r"\\?\UNC\server\share\thumbs\Textures\A"),
            (r"\\?\UNC\server\share\thumbs", r"\\server\share\thumbs\Textures\A"),
        ):
            with self.subTest(root=root), patch.object(C.os, "path", ntpath):
                with patch.object(ntpath, "realpath", side_effect=[root, child]):
                    result = C.project_base("Textures/A", root)
                # Preserve the original resolved root for I/O, including its
                # extended-length spelling when required for long paths.
                self.assertEqual(result, ntpath.join(root, "Textures", "A"))
                project_child = ntpath.dirname(child)
                with patch.object(ntpath, "realpath", side_effect=[root, project_child]):
                    self.assertEqual(C.project_dir("Textures", root), ntpath.join(root, "Textures"))

    def test_windows_prefix_normalization_still_rejects_resolved_escapes(self):
        for root, outside in (
            (r"D:\cache\thumbs", r"\\?\E:\cache\thumbs\Textures\A"),
            (r"D:\cache\thumbs", r"\\?\D:\outside\Textures\A"),
            (r"\\server\share\thumbs", r"\\?\UNC\server\other\thumbs\Textures\A"),
            (r"D:\cache\thumbs", r"\\?\GLOBALROOT\Device\HarddiskVolume1\Textures\A"),
        ):
            with self.subTest(outside=outside), patch.object(C.os, "path", ntpath):
                with patch.object(ntpath, "realpath", side_effect=[root, outside]):
                    with self.assertRaises(ValueError):
                        C.project_base("Textures/A", root)
                with patch.object(ntpath, "realpath", side_effect=[root, ntpath.dirname(outside)]):
                    with self.assertRaises(ValueError):
                        C.project_dir("Textures", root)


if __name__ == "__main__":
    unittest.main()
