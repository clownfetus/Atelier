# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Stock cache regressions using readable, uncompressed synthetic IoStore containers."""
import atexit
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-evidence-")
atexit.register(_data.cleanup)
os.environ["ATELIER_DATA_DIR"] = _data.name
# Supply even the initial config before importing Atelier so it needn't discover Steam.
Path(_data.name, "mr_config.json").write_text(
    json.dumps({"paks": str(Path(_data.name, "Paks"))}), encoding="utf-8")

from atelier import config, index, jobs, material_owners, texture_history
from atelier.asset_records import Components
from atelier.handlers import costume_components
from fake_paks import serialize_dir_index
import io_lib
from benchmark_asset_evidence import cache_bytes, read_counts, summary
from test_asset_contract import _BODY, _DST, _FORMS, _MASTER, _SKIN, _SRC, _TEXTURE, surface

_STOCK = surface()[0]
_OTHER = "Characters/1002/1002001/Materials/MI_Shared"
_PKG = {a.path: int(a.package_id, 16) for a in _STOCK.assets} | {_OTHER: 20}
_IMPORTS = {a.path: () for a in _STOCK.assets}
for _slot in _STOCK.bindings:
    _IMPORTS[_slot.actor] = (_slot.mesh,)
    _IMPORTS[_slot.mesh] = (_slot.material,)
    _IMPORTS[_slot.material] = (_TEXTURE, _MASTER)


def _container(path, identity, imports, *, unlisted=None):
    """One block per export and one real NoExportInfo container header."""
    count = len(imports)
    packages, rows, refs = bytearray(), bytearray(), bytearray()
    for i, (name, targets) in enumerate(imports.items()):
        packages.extend(struct.pack("<Q", _PKG[name]))
        # Array offsets are relative to the start of each 16-byte store entry.
        offset = 16 * (count - i) + len(refs) if targets else 0
        rows.extend(struct.pack("<4I", len(targets), offset, 0, 0))
        for target in targets:
            refs.extend(struct.pack("<Q", _PKG[target]))
    store = (struct.pack("<IIQI", 0x496F436E, 3, identity, count) + packages
             + struct.pack("<I", len(rows) + len(refs)) + rows + refs + bytes(20))
    directory = serialize_dir_index([(name + ".uasset", i) for i, name in enumerate(imports)
                                     if name != unlisted],
                                    mount="../../../Marvel/Content/Marvel")
    chunks = [(_PKG[name], 1, name.encode()) for name in imports] + [(identity, 6, store)]
    header = bytearray(144)
    header[:17] = b"-==--==--==--==-\x05"
    struct.pack_into("<9IQ", header, 20, 144, len(chunks), len(chunks), 12,
                     0, 32, 65536, len(directory), 1, identity)
    header[80] = 8
    ids, extents, blocks, payload = bytearray(), bytearray(), bytearray(), bytearray()
    for i, (package, kind, chunk) in enumerate(chunks):
        ids.extend(struct.pack("<Q3xB", package, kind))
        extents.extend((i * 65536).to_bytes(5, "big") + len(chunk).to_bytes(5, "big"))
        blocks.extend(len(payload).to_bytes(5, "little") + len(chunk).to_bytes(3, "little") * 2 + b"\0")
        payload.extend(chunk)
    path.write_bytes(header + ids + extents + blocks + directory + bytes(33 * len(chunks)))
    path.with_suffix(".ucas").write_bytes(payload)
    path.with_suffix(".pak").write_bytes(b"fixture")


@contextmanager
def stock():
    with tempfile.TemporaryDirectory(dir=_data.name) as folder:
        root = Path(folder)
        paks, cache, tools = root / "Paks", root / "_cache", root / "Tools"
        paks.mkdir()
        cache.mkdir()
        (tools / "AtelierNative").mkdir(parents=True)
        for tool in ("fixture.usmap", "AtelierNative/AtelierNative.exe", "UAssetTool.exe"):
            (tools / tool).write_bytes(tool.encode())
        _container(paks / "pakchunkBase.utoc", 100, _IMPORTS)
        # Match the stock stamps across otherwise independent cold runs.
        for source in root.rglob("*"):
            if source.is_file():
                os.utime(source, (1700000000, 1700000000))

        def components(skin_id, forms):
            if skin_id != _SKIN:
                raise ValueError("Unknown synthetic costume")
            return Components(tuple(b for b in _STOCK.bindings if b.form in forms),
                              dependencies=(_TEXTURE, _MASTER))

        with (patch.multiple(config, DATA_ROOT=str(root), PAKS=str(paks), _CACHE=str(cache),
                             TOOLS=str(tools), USMAP=str(tools / "fixture.usmap")),
              patch.multiple(index, PAKS=str(paks), _CACHE=str(cache), _INDEX=None, _FAILED=[],
                             _CACHE_FILE=str(cache / "index.json"), warm_views=lambda: None),
              patch.object(texture_history, "compare", lambda entries: None),
              patch.object(costume_components, "stock_evidence", components, create=True)):
            yield root


def _digest(snapshot):
    data = json.dumps(asdict(snapshot), sort_keys=True, ensure_ascii=False,
                      allow_nan=False, separators=(",", ":"))
    return sha256(data.encode()).hexdigest()


def simultaneous(read):
    ready = threading.Barrier(8, timeout=10)

    def worker():
        ready.wait()
        return read()

    with ThreadPoolExecutor(max_workers=8) as pool:
        requests = [pool.submit(worker) for _ in range(8)]
        return [request.result(timeout=30) for request in requests]


def cancel_during_build(read):
    """Request cooperative cancellation after component extraction starts."""
    cancelled = threading.Event()
    original = costume_components.stock_evidence

    def stop(*args, **kwargs):
        result = original(*args, **kwargs)
        cancelled.set()
        return result

    with (jobs.cancellation_scope(cancelled),
          patch.object(costume_components, "stock_evidence", stop)):
        return read()


class StoreControl(unittest.TestCase):
    def test_cold_index_writes_the_same_cache_in_bounded_batches(self):
        from atelier import storage

        # Include a short final batch, empty lists and characters which must
        # be escaped. The current version must still read every row verbatim.
        with stock() as root, patch.object(index, "_OPT_MIPS", set()):
            prefix = "../../../Marvel/Content/Marvel/"
            names = [f'Characters/T_é"\\{i:04d}' for i in range(8193)]
            entries = [(prefix + name + ext, 0) for name in names for ext in ('.uasset', '.uptnl')]
            with (patch.object(io_lib, "parse_dir_index", return_value=entries),
                  patch.object(storage, 'atomic_json', wraps=storage.atomic_json) as save):
                built = index.ensure_index()
            self.assertEqual(len(built), len(names))
            self.assertEqual(len(index.optional_mips()), len(names))
            expected = dict(key=index._utoc_key(), entries=built, failed=[],
                            optional_mips=sorted(index.optional_mips()))
            path = Path(index._CACHE_FILE)
            self.assertEqual(path.read_bytes(), json.dumps(expected).encode())
            encoder = save.call_args.kwargs.get("cls", json.JSONEncoder)()
            chunks = list(encoder.iterencode(expected))
            self.assertLessEqual(max(part.count(".uasset") for part in chunks), 1024)
            self.assertLess(len(chunks), 64)
            with patch.object(index, "_INDEX", None), patch.object(io_lib, 'parse_toc',
                                                                  side_effect=AssertionError('cold read')):
                self.assertEqual(index.ensure_index(), built)
            with self.assertRaises(TypeError):
                storage.atomic_json(path, dict(expected, entries=built + [object()]), cls=type(encoder))
            self.assertEqual(path.read_bytes(), json.dumps(expected).encode())
            self.assertFalse(list((root / "_cache").glob(".atelier-write-*")))

    def test_container_has_real_material_and_mesh_imports(self):
        with stock() as root:
            self.assertEqual(len(index.ensure_index()), len(_IMPORTS))
            toc = io_lib.parse_toc(root / "Paks/pakchunkBase.utoc")
            blob = material_owners._header(toc.path, toc, [len(_IMPORTS)])
            mi, mesh, actor = (struct.pack("<Q", _PKG[key])
                               for key in (_SRC, _BODY, _STOCK.bindings[0].actor))
            packages = [_PKG[key] for key in _IMPORTS]
            self.assertEqual(material_owners._imports(blob, 100, packages, (mi, mesh)),
                             {mi: {mesh}, mesh: {actor}})

    def test_counter_separates_header_from_export_reads(self):
        with stock() as root, read_counts() as counts:
            toc = io_lib.parse_toc(root / "Paks/pakchunkBase.utoc")
            self.assertEqual(len(io_lib.parse_dir_index(toc)), len(_IMPORTS))
            material_owners._header(toc.path, toc, [len(_IMPORTS)])
            data = io_lib.read_chunk(toc, str(toc.path.with_suffix(".ucas")), 0)
            self.assertEqual(data, _BODY.encode())
            self.assertEqual([counts[k] for k in ("tables", "directories", "headers", "packages")],
                             [1, 1, 1, 1])

    def test_timing_summary_preserves_tail_and_sample_size(self):
        self.assertEqual(summary(range(20, 0, -1)),
                         {"n": 20, "median": 10.5, "p95": 19, "min": 1, "max": 20})

    def test_listing_and_incremental_search_do_not_read_package_headers(self):
        from atelier import search
        from atelier.handlers import asset_labels
        with (stock() as root, patch.object(asset_labels, "get_labels", return_value={}),
              read_counts() as counts):
            self.assertEqual(index.children(_TEXTURE.rpartition("/")[0] + "/")[1],
                             {"t_fabric": "T_Fabric"})
            for query in ("Fab", "Fabr", "Fabric"):
                hits = search.search(query)["assets"]
                self.assertIn(_TEXTURE, [item["game_rel"] for item in hits])
            self.assertEqual((counts["builds"], counts["headers"], counts["packages"]), (0, 0, 0))
            self.assertEqual(cache_bytes(root / "_cache/asset-evidence"), 0)


class StockCache(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(stock())
        from atelier import asset_evidence
        self.reader = asset_evidence
        self.reader.invalidate()
        self.addCleanup(self.reader.invalidate)
        self.base = self.root / "Paks/pakchunkBase.ucas"
        self.cache = self.root / "_cache/asset-evidence/v1"

    def current(self):
        generation = self.reader.generation()
        return self.reader.snapshot(_SKIN, _FORMS, generation=generation)

    def complete(self):
        value = self.current()
        self.assertEqual(value.outcome, "complete", value.issues)
        self.assertEqual({b.material for b in value.bindings}, {_SRC, _DST})
        return value

    def published(self):
        return [p for p in self.cache.rglob("*.json") if b"Outer_fabric" in p.read_bytes()]

    def test_file_stamp_keeps_a_single_identity_and_closes_on_error(self):
        info = self.base.stat()
        value = index.file_stamp(self.base, info)
        self.assertEqual(value[:2], (info.st_size, info.st_mtime_ns))
        if os.name != "nt":
            self.assertEqual(value[2], (info.st_dev, info.st_ino, info.st_ctime_ns) if info.st_ino else None)
            return
        with patch.object(os, "open", wraps=os.open) as opened, patch.object(os, "close", wraps=os.close) as closed:
            self.assertEqual(index.file_stamp(self.base, info), value)
            self.assertEqual((opened.call_count, closed.call_count), (1, 1))
            with patch.object(os, "fstat", side_effect=OSError("synthetic identity failure")), self.assertRaises(OSError):
                index.file_stamp(self.base, info)
            self.assertEqual((opened.call_count, closed.call_count), (2, 2))
        target = self.base.with_suffix(".moved")
        self.base.rename(target)
        with self.assertRaises(FileNotFoundError):
            index.file_stamp(self.base, info)
        target.rename(self.base)

    @unittest.skipUnless(os.name == "nt", "Windows file identity")
    def test_windows_handle_errors_close_the_same_descriptor_and_reject_failed_info(self):
        import ctypes
        import msvcrt

        def failed_read(handle, kind, output, size):
            # Ignore even a populated output buffer on a failed API call.
            output._obj.changed = 123
            return False

        info = self.base.stat()
        # Construct an isolated reader without replacing the cached kernel function.
        with patch.object(ctypes, "WinDLL") as library:
            read = library.return_value.GetFileInformationByHandleEx
            read.side_effect = failed_read
            identity = index._windows_basic_info.__wrapped__()
        with (patch.object(index, "_windows_basic_info", return_value=identity),
              patch.object(os, "fstat", wraps=os.fstat) as stat,
              patch.object(os, "close", wraps=os.close) as closed):
            with (patch.object(msvcrt, "get_osfhandle", side_effect=OSError("no handle")) as handle,
                  self.assertRaisesRegex(OSError, "no handle")):
                index.file_stamp(self.base, info)
            stat.assert_called_once()
            handle.assert_called_once_with(*stat.call_args.args)
            closed.assert_called_once_with(*stat.call_args.args)
            read.assert_not_called()
            stat.reset_mock()
            closed.reset_mock()
            self.assertEqual(index.file_stamp(self.base, info), (info.st_size, info.st_mtime_ns, None))
            stat.assert_called_once()
            read.assert_called_once()
            closed.assert_called_once_with(*stat.call_args.args)

    def test_compact_reader_cache_key_tracks_refresh_and_same_stamp_replacement(self):
        first = self.reader.reader_revision()
        self.assertEqual(first, self.reader.reader_revision())
        self.reader.invalidate()
        second = self.reader.reader_revision()
        self.assertNotEqual(second, first)
        stamp = self.base.stat()
        updated = self.base.with_suffix(".replacement")
        updated.write_bytes(self.base.read_bytes())
        os.utime(updated, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        updated.replace(self.base)
        self.assertNotEqual(second, self.reader.reader_revision())
        with patch.object(self.reader.material_owners, "installation", side_effect=OSError("missing")):
            with self.assertRaises(ValueError):
                self.reader.reader_revision()

    def test_recent_snapshot_only_reuses_a_live_exact_scope_without_a_new_read(self):
        recent = self.reader.recent_snapshot
        with patch.object(material_owners, "installation", side_effect=AssertionError("no cold lookup")):
            self.assertIsNone(recent(_SKIN, _FORMS))
        proof = self.complete()
        with read_counts() as reads:
            self.assertIs(recent(_SKIN, list(_FORMS)), proof)
        self.assertFalse(sum(reads.values()), reads)
        with patch.object(material_owners, "installation", side_effect=AssertionError("no matching scope")):
            self.assertIsNone(recent("1001999", _FORMS))
            self.assertIsNone(recent(_SKIN, tuple(reversed(_FORMS))))
            self.assertIsNone(recent(_SKIN, _FORMS[:1]))
            self.reader.invalidate()
            self.assertIsNone(recent(_SKIN, _FORMS))

    def test_preview_uses_one_current_scan_and_rejects_older_same_generation_rows(self):
        proof = self.complete()
        revision = self.reader.reader_revision()
        recent = self.reader.recent_snapshot
        with patch.object(index, "stock_signature", wraps=index.stock_signature) as stamps:
            self.assertIs(recent(_SKIN, _FORMS, revision=revision), proof)
            self.assertEqual(stamps.call_count, 1)
        epoch, generation, local = revision
        for wrong in ((epoch+1, generation, local), (epoch, "0"*64, local), (epoch, generation, "0"*64)):
            self.assertIsNone(recent(_SKIN, _FORMS, revision=wrong))
        stamp = self.base.stat()
        replacement = self.base.with_suffix(".new")
        replacement.write_bytes(self.base.read_bytes())
        os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        replacement.replace(self.base)
        self.assertIsNone(recent(_SKIN, _FORMS, revision=revision))
        new = self.complete()
        self.assertEqual(new.generation, generation)
        self.assertIsNone(recent(_SKIN, _FORMS, revision=revision))
        current = self.reader.reader_revision()
        self.assertIs(recent(_SKIN, _FORMS, revision=current), new)
        self.reader.invalidate()
        self.complete()
        self.assertIsNone(recent(_SKIN, _FORMS, revision=current))

    def test_recent_snapshot_refuses_corrupt_local_receipt_and_new_reader(self):
        recent = self.reader.recent_snapshot
        self.complete()
        path, = self.published()
        path.write_text("{}", encoding="utf-8")
        self.assertIsNone(recent(_SKIN, _FORMS))
        proof = self.complete()
        tool = self.root / "Tools/UAssetTool.exe"
        stamp = tool.stat()
        os.utime(tool, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
        self.assertEqual(self.reader.generation(), proof.generation)
        self.assertIsNone(recent(_SKIN, _FORMS))

    def test_recent_snapshot_declines_weak_identities_without_a_second_read(self):
        recent = self.reader.recent_snapshot
        def no_identity(path, info):
            return info.st_size, info.st_mtime_ns, None

        with patch.object(index, "file_stamp", no_identity):
            self.complete()
            with read_counts() as counts:
                self.assertIsNone(recent(_SKIN, _FORMS))
            self.assertFalse(sum(counts.values()), counts)

    def test_recent_snapshot_refuses_a_late_reset_and_never_builds_on_a_miss(self):
        recent = self.reader.recent_snapshot
        self.complete()
        current = self.reader._current

        def reset(*args, **kwargs):
            ok = current(*args, **kwargs)
            self.reader.invalidate()
            return ok

        with patch.object(self.reader, "_current", reset), read_counts() as counts:
            self.assertIsNone(recent(_SKIN, _FORMS))
            self.assertIsNone(recent(_SKIN, _FORMS))
        self.assertFalse(sum(counts.values()), counts)

    def test_preview_reads_components_again_if_the_receipt_changes_after_the_live_check(self):
        proof = self.complete()
        revision = self.reader.reader_revision()
        current = self.reader._current
        gallery = costume_components.gallery_scene
        preview = costume_components._Preview(revision, proof.bindings[0], (_BODY,), b'[{"game_rel":"preview"}]')
        lookup = {**index.index_lookup(), costume_components._GAMEPLAY_TABLE.casefold(): ()}

        with (patch.dict(costume_components._PREVIEW_ROWS, {(_SKIN, "gameplay"): preview}),
              patch.object(index, "index_lookup", return_value=lookup),
              patch.object(gallery, "_cache_root", return_value=self.root / "gallery"),
              patch.object(gallery, "_cached", return_value=[{"game_rel": "ordinary"}]) as ordinary):
            with costume_components.review_components(_SKIN, "gameplay", stock=proof):
                self.assertEqual(costume_components.installed_components(_SKIN), [{"game_rel": "preview"}])
            ordinary.assert_not_called()
            for event in ("evict", "replace"):
                def change(*args, **kwargs):
                    self.assertTrue(current(*args, **kwargs))
                    with self.reader._lock:
                        key, (item, size) = self.reader._recent.popitem()
                        self.assertIs(item, proof)
                        if event == "replace":
                            self.reader._recent[key] = (replace(item), size)
                    return True

                with (self.subTest(event=event), patch.dict(self.reader._recent),
                      patch.object(self.reader, "_current", side_effect=change) as checked):
                    ordinary.reset_mock()
                    with costume_components.review_components(_SKIN, "gameplay", stock=proof):
                        self.assertEqual(costume_components.installed_components(_SKIN), ordinary.return_value)
                    checked.assert_called_once()
                    ordinary.assert_called_once()
                    self.assertEqual(self.reader.reader_revision(), revision)

    def test_parallel_then_warm_reads_only_build_once(self):
        with read_counts() as cold:
            replies = simultaneous(self.current)
        self.assertEqual(len(replies), 8)
        self.assertEqual({row.outcome for row in replies}, {"complete"})
        self.assertEqual(len({_digest(row) for row in replies}), 1)
        self.assertEqual((cold["builds"], cold["headers"]), (1, 1))
        self.assertGreater(cold["packages"], 0)
        self.assertEqual(cold["duplicate_package_reads"], 0)
        size = cache_bytes(self.cache)
        self.assertGreater(size, 0)
        with read_counts() as warm:
            for _ in range(20):
                self.assertEqual(self.current(), replies[0])
        self.assertEqual([warm[k] for k in ("builds", "headers", "packages", "unpack_calls")],
                         [0, 0, 0, 0])
        self.assertEqual(cache_bytes(self.cache), size)

    def test_cancelled_snapshot_is_absent_and_retryable(self):
        with self.assertRaises(jobs.Cancelled):
            cancel_during_build(self.current)
        self.assertEqual(self.published(), [])
        with read_counts() as retry:
            self.complete()
        self.assertEqual(retry["builds"], 1)

    def test_refresh_keeps_project_edits_out_of_stock_and_intact(self):
        before = self.complete()
        with config.project_context(self.root / "project"):
            path = Path(config.project_base(_DST) + ".json")
            path.parent.mkdir(parents=True)
            saved = b'{"Other":"untouched edit"}'
            path.write_bytes(saved)
            config.invalidate_index()
            self.assertEqual(self.complete(), before)
            self.assertEqual(path.read_bytes(), saved)
        for entry in self.cache.rglob("*.json"):
            self.assertNotIn(b"untouched edit", entry.read_bytes())

    def test_late_completion_after_invalidation_cannot_publish(self):
        started, finish = threading.Event(), threading.Event()
        original = costume_components.stock_evidence

        def blocked(*args, **kwargs):
            result = original(*args, **kwargs)
            started.set()
            if not finish.wait(10):
                raise TimeoutError("Snapshot builder did not resume")
            return result

        with (patch.object(costume_components, "stock_evidence", blocked),
              ThreadPoolExecutor(max_workers=1) as pool):
            late = pool.submit(self.current)
            try:
                self.assertTrue(started.wait(10))
                self.reader.invalidate()
            finally:
                finish.set()
            self.assertEqual(late.result(timeout=10).outcome, "stale")
        self.assertEqual(self.published(), [])
        self.complete()

    def test_transient_header_error_cannot_be_reused_as_absence(self):
        generation = self.reader.generation()
        with patch.object(io_lib, "read_chunk", side_effect=OSError("synthetic read failure")):
            unavailable = self.reader.references(_TEXTURE, generation)
        self.assertNotEqual(unavailable.outcome, "complete")
        self.assertTrue(unavailable.issues)
        retry = self.reader.references(_TEXTURE, generation)
        self.assertEqual((retry.outcome, set(retry.importers)), ("complete", {_SRC, _DST}))

    def test_cache_handles_damaged_and_decodable_but_changed_payloads(self):
        first = self.complete()
        for damage in ("tampered", "truncated"):
            with self.subTest(damage=damage):
                (entry,) = self.published()
                data = entry.read_bytes()
                self.assertNotIn(self.root.name.encode(), data)
                entry.write_bytes(data.replace(b"Outer_fabric", b"Other_fabric")
                                  if damage == "tampered" else data[:13])
                self.reader.invalidate()
                self.assertEqual(self.complete(), first)

    def test_oversized_scopes_bound_marker_only_generations_and_preserve_foreign_files(self):
        # Force the in-memory fallback without allocating large costume snapshots.
        with patch.object(self.reader, "_MAX_RECORD", 1024):
            first = self.complete()
            sibling = self.cache / first.generation / "notes.txt"
            sibling.write_bytes(b"keep these notes")
            # A digest-shaped directory alone does not establish ownership.
            external = b'{"schema":"another-program"}'
            marker = self.cache / sha256(external).hexdigest() / "manifest.json"
            marker.parent.mkdir()
            marker.write_bytes(external)
            os.utime(marker, (1, 1))

            generations = set()
            for _ in range(66):
                with Path(config.USMAP).open("ab") as mapping:
                    mapping.write(b"x")
                latest = self.complete()
                generations.add(latest.generation)
            self.assertEqual(len(generations), 66)
            self.assertEqual(sibling.read_bytes(), b"keep these notes")
            self.assertEqual(marker.read_bytes(), external)
            self.assertEqual(self.published(), [])
            self.assertTrue(self.reader.revalidate(latest))
            # No more orphaned manifests than the four retained in-memory scopes.
            remaining = [g for g in generations if (self.cache / g).exists()]
            self.assertLessEqual(len(remaining), 4)

    def test_fresh_reader_copies_have_portable_evidence_but_expire_local_reviews(self):
        for name in ("fixture.usmap", "AtelierNative/AtelierNative.exe", "UAssetTool.exe"):
            with self.subTest(input=name):
                previous = self.complete()
                revision = self.reader.reader_revision()
                draft = self.reader.draft_revision()
                path = self.root / "Tools" / name
                stamp = path.stat()
                os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 5_000_000_000))
                self.assertFalse(self.reader.review_current(previous))
                self.assertFalse(self.reader.revalidate(previous))
                self.assertNotEqual(self.reader.draft_revision(), draft)
                self.assertNotEqual(self.reader.reader_revision(), revision)
                with read_counts() as counts:
                    current = self.complete()
                self.assertEqual(counts["builds"], 1)
                self.assertEqual(_digest(current), _digest(previous))

    def test_tool_replaced_during_evidence_read_cannot_publish_the_old_review(self):
        reader = costume_components.stock_evidence
        tool = self.root / "Tools/UAssetTool.exe"

        def replaced(*args, **kwargs):
            result = reader(*args, **kwargs)
            stamp = tool.stat()
            copy = tool.with_suffix(".new")
            copy.write_bytes(tool.read_bytes())
            os.utime(copy, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            copy.replace(tool)
            return result

        with patch.object(costume_components, "stock_evidence", replaced):
            invalid = self.current()
        self.assertEqual(invalid.outcome, "stale")
        self.assertFalse(self.published())
        self.assertFalse(self.reader.revalidate(invalid))
        self.complete()

    def test_changed_reader_bytes_with_preserved_size_and_time_change_generation(self):
        for name in ("fixture.usmap", "AtelierNative/AtelierNative.exe", "UAssetTool.exe"):
            with self.subTest(input=name):
                previous = self.complete()
                path = self.root / "Tools" / name
                stamp = path.stat()
                path.write_bytes(path.read_bytes()[::-1])
                os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self.assertNotEqual(self.reader.generation(), previous.generation)
                self.assertFalse(self.reader.review_current(previous))
                self.assertFalse(self.reader.revalidate(previous))

    def test_generation_covers_partitions_mapping_tools_and_rules(self):
        initial = self.reader.generation()
        self.assertRegex(initial, r"^[a-f0-9]{64}$")
        self.reader.invalidate()
        self.assertEqual(self.reader.generation(), initial)
        for change in ("Paks/pakchunkBase_s1.ucas", "Paks/pakchunkBase.pak",
                       "Tools/fixture.usmap", "Tools/AtelierNative/AtelierNative.exe",
                       "Tools/UAssetTool.exe"):
            with self.subTest(change=change):
                previous = self.reader.generation()
                with (self.root / change).open("ab") as out:
                    out.write(b"changed")
                self.assertNotEqual(self.reader.generation(), previous)
        previous = self.reader.generation()
        with patch.object(self.reader, "_REVISION", "synthetic-rule-change"):
            self.assertNotEqual(self.reader.generation(), previous)

    def test_case_insensitive_index_cannot_upgrade_alias_to_verified(self):
        generation = self.reader.generation()
        alias = _TEXTURE.replace("Fabric", "fabric")
        batch = self.reader.references_many([alias, _TEXTURE, _SRC], generation)
        self.assertNotEqual(batch[alias].outcome, "complete")
        self.assertTrue(batch[alias].issues)
        self.assertEqual(set(batch[_TEXTURE].importers), {_SRC, _DST})
        self.assertEqual(batch[_SRC].importers, (_BODY,))
        self.assertEqual(batch, self.reader.references_many([_SRC, _TEXTURE, alias], generation))

    def test_partial_directory_cannot_hide_an_unknown_user(self):
        _container(self.root / "Paks/patch_P.utoc", 200, {_OTHER: (_TEXTURE,)}, unlisted=_OTHER)
        result = self.reader.references(_TEXTURE, self.reader.generation())
        self.assertNotEqual(result.outcome, "complete")
        self.assertTrue(result.issues)

    def test_same_stamp_material_replacement_blocks_save(self):
        before = self.complete()
        self.assertTrue(self.reader.revalidate(before))
        original = self.base.stat()
        self.base.write_bytes(self.base.read_bytes().replace(b"MI_Cloth", b"MI_Other"))
        os.utime(self.base, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(self.base.stat().st_size, original.st_size)
        self.assertFalse(self.reader.revalidate(before))

    def test_same_stamp_changed_importer_blocks_save(self):
        patch_toc = self.root / "Paks/patch_P.utoc"
        _container(patch_toc, 200, {_OTHER: (_MASTER,)})
        before = self.complete()
        self.assertTrue(self.reader.revalidate(before))
        # Only change the other costume's import. Its export, TOC and all
        # target packages remain byte-identical and stock stamps still match.
        payload = patch_toc.with_suffix(".ucas")
        original = payload.stat()
        data = payload.read_bytes()
        self.assertEqual(data[-28:-20], struct.pack("<Q", _PKG[_MASTER]))
        payload.write_bytes(data[:-28] + struct.pack("<Q", _PKG[_TEXTURE]) + data[-20:])
        os.utime(payload, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertFalse(self.reader.revalidate(before))

    def test_actor_changes_shape_and_invalidates_previous_binding(self):
        before = self.complete()
        initial = _STOCK.bindings[1].actor.encode()
        self.base.write_bytes(self.base.read_bytes().replace(initial, initial[:-1] + b"2"))
        original = costume_components.stock_evidence

        def new_shape(*args, **kwargs):
            result = original(*args, **kwargs)
            rows = tuple(replace(b, shape="2") if b.form == "lobby" else b for b in result.bindings)
            return replace(result, bindings=rows)

        with patch.object(costume_components, "stock_evidence", new_shape):
            self.assertFalse(self.reader.revalidate(before))
            after = self.complete()
        self.assertNotEqual(after.generation, before.generation)
        self.assertEqual([(b.form, b.shape) for b in after.bindings if b.form == "lobby"],
                         [("lobby", "2")])

    def test_new_importer_without_a_single_changed_target_byte(self):
        first = self.reader.generation()
        before = self.reader.references(_TEXTURE, first)
        self.assertEqual((before.outcome, set(before.importers)), ("complete", {_SRC, _DST}))
        _container(self.root / "Paks/patch_P.utoc", 200, {_OTHER: (_TEXTURE,)})
        config.invalidate_index()
        second = self.reader.generation()
        self.assertNotEqual(first, second)
        self.assertNotEqual(self.reader.references(_TEXTURE, first).outcome, "complete")
        after = self.reader.references(_TEXTURE, second)
        self.assertEqual((after.outcome, set(after.importers)), ("complete", {_SRC, _DST, _OTHER}))
        # The same package drops this import in a later update.
        _container(self.root / "Paks/patch_P.utoc", 200, {_OTHER: ()})
        config.invalidate_index()
        removed = self.reader.references(_TEXTURE, self.reader.generation())
        self.assertEqual((removed.outcome, set(removed.importers)), ("complete", {_SRC, _DST}))


class IndexWarmupTests(unittest.TestCase):
    def test_first_request_and_warmup_share_a_single_lookup(self):
        """Force both callers to enter before the first traversal finishes."""
        entered = threading.Event()
        resume = threading.Event()
        started = threading.Event()
        traversals = []

        class Rows(list):
            def __iter__(self):
                traversals.append(threading.current_thread().name)
                if len(traversals) == 1:
                    entered.set()
                    if not resume.wait(5):
                        raise AssertionError("Timed out releasing the first lookup")
                return super().__iter__()

        rows = Rows([("Body.uasset", "base", "mount"), ("BODY.uasset", "patch", "mount")])

        def request():
            started.set()
            return index.index_lookup()

        with patch.multiple(index, _INDEX=rows, _LOOKUP=None, _LOOKUP_FOR=None):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(index.index_lookup)
                try:
                    self.assertTrue(entered.wait(5))
                    second = pool.submit(request)
                    self.assertTrue(started.wait(5))
                finally:
                    resume.set()
                a, b = first.result(5), second.result(5)
            self.assertEqual(1, len(traversals))
            self.assertIs(a, b)
            self.assertEqual(a["body.uasset"], rows[-1])
            self.assertIs(index.index_lookup(), a)
            index._INDEX = list(rows)
            self.assertIsNot(index.index_lookup(), a)

    def test_refresh_during_lookup_does_not_publish_pre_patch_paths(self):
        replacement = [("New.uasset", "patch", "mount")]

        class Rows(list):
            def __iter__(self):
                yield from super().__iter__()
                index._INDEX = replacement

        with patch.multiple(index, _INDEX=Rows([("Old.uasset", "base", "mount")]),
                            _LOOKUP=None, _LOOKUP_FOR=None):
            view = index.index_lookup()
            self.assertEqual(set(view), {"new.uasset"})
            self.assertIs(view, index.index_lookup())
            self.assertIs(index._LOOKUP_FOR, replacement)

    def test_refresh_just_after_index_read_invalidates_both_hot_and_cold_results(self):
        for warm in (False, True):
            with self.subTest(warm=warm), patch.multiple(index, _INDEX=[("Old.uasset", "base", "mount")],
                                                         _LOOKUP=None, _LOOKUP_FOR=None):
                if warm:
                    index.index_lookup()
                original = index.ensure_index
                replacement = [("New.uasset", "patch", "mount")]

                def read():
                    prior = original()
                    index._INDEX = replacement
                    return prior

                with patch.object(index, "ensure_index", read):
                    view = index.index_lookup()
                self.assertEqual(set(view), {"new.uasset"})
                self.assertIs(view, index.index_lookup())
                self.assertIs(index._LOOKUP_FOR, replacement)

    def test_continuous_churn_stops_without_publishing(self):
        class Rows(list):
            def __iter__(self):
                yield from super().__iter__()
                index._INDEX = Rows()

        with patch.multiple(index, _INDEX=Rows(), _LOOKUP=None, _LOOKUP_FOR=None):
            with self.assertRaisesRegex(ValueError, "index changed"):
                index.index_lookup()
            self.assertIsNone(index._LOOKUP)
            self.assertIsNone(index._LOOKUP_FOR)


if __name__ == "__main__":
    unittest.main()
