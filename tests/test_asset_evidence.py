"""Small real IoStore directories and NoExportInfo package-store headers."""
import atexit
from dataclasses import replace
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
_DATA = tempfile.TemporaryDirectory(prefix='stock-evidence-')
atexit.register(_DATA.cleanup)
os.environ['ATELIER_DATA_DIR'] = _DATA.name
Path(_DATA.name, 'mr_config.json').write_text(json.dumps({'paks': _DATA.name}), encoding='utf-8')

from atelier import asset_evidence, config, index, jobs, material_owners as owners, storage
from atelier.asset_records import Binding, Components, Issue


_MOUNT = 'Marvel/Content/Marvel/'
_ROOT = 'Characters/1001/1001001/'
_MESH = _ROOT + 'Meshes/SK_Fabric'
_ACTOR = _ROOT + 'Hero_ChildBP'
_MAT = _ROOT + 'Materials/MI_Cloth'
_BASE = _ROOT + 'Textures/T_Base'
_OTHER = 'Characters/1001/1001002/Material/MI_Cloth'
_TABLE = 'Data/DataTable/MarvelHeroSkinTable'
_MASTER = 'Characters/Common/Materials/M_Common_Body'
_ROWS = [
    (1, _MESH, (2,)), (2, _MAT, (3, 7)), (3, _BASE, ()),
    (4, _ACTOR, (1,)), (5, _OTHER, (3,)), (6, _TABLE, ()), (7, _MASTER, ()),
]


def _utoc(path, rows, *, mount=_MOUNT, identity=7, extra=None, **kwargs):
    def text(s):
        return struct.pack('<I', len(s)+1) + s.encode('ascii') + b'\0'

    # Single directory containing the full virtual filenames.
    files = len(rows)
    directory = text('../../../'+mount) + struct.pack('<IIIIII', 1, *([0xffffffff]*3), 0, files)
    directory += b''.join(struct.pack('<III', i, i+1 if i+1 < files else 0xffffffff, i)
                          for i in range(files))
    directory += struct.pack('<I', files) + b''.join(text(name+'.uasset') for _, name, _ in rows)
    imports = {pid: links for pid, _, links in rows}
    imports.update(extra or {})
    chunks = [(pid, 1, f'{path.stem}:{pid}'.encode()) for pid, _, _ in rows]
    chunks.append((identity, 6, _header(imports, identity=identity, **kwargs)))
    prefix = bytearray(144)
    prefix[:16] = b'-==--==--==--==-'
    prefix[16] = 8
    struct.pack_into('<9IQ', prefix, 20, 144, len(chunks), len(chunks), 12,
                     0, 0, 4096, len(directory), 1, identity)
    prefix[80] = 8
    ids, offlen, blocks, payload = bytearray(), bytearray(), bytearray(), bytearray()
    for n, (pid, kind, data) in enumerate(chunks):
        ids += struct.pack('<QHBB', pid, 0, 0, kind)
        offlen += (4096*n).to_bytes(5, 'big') + len(data).to_bytes(5, 'big')
        blocks += len(payload).to_bytes(5, 'little') + len(data).to_bytes(3, 'little')*2 + b'\0'
        payload += data
    path.write_bytes(prefix + ids + offlen + blocks + directory + bytes(len(chunks)*24))
    path.with_suffix('.ucas').write_bytes(payload)


def _components():
    return Components((Binding('gameplay', '0', _ACTOR, 'Mesh', 'body', _MESH, 'Fabric',
                               0, _MAT, _MAT, 'imports', ((0, 1, 0, 0),),
                               ('Exports[0].Mesh',), 'verified'),), dependencies=(_TABLE,))


def _header(dependencies, *, identity=7, redirects=(), localised=()):
    data = bytearray(len(dependencies) * 16)
    for n, users in enumerate(dependencies.values()):
        offset = n * 16
        if users:
            struct.pack_into('<II', data, offset, len(users), len(data)-offset)
            data.extend(struct.pack(f'<{len(users)}Q', *users))
        # A false positive inside a shader hash, followed by a four-byte
        # misalignment for the next package's import IDs.
        struct.pack_into('<II', data, offset+8, 1, len(data)-offset-8)
        data.extend(struct.pack('<Q', 3)+bytes(12))
    prefix = struct.pack('<IIQI', 0x496F436E, 3, identity, len(dependencies))
    ids = struct.pack(f'<{len(dependencies)}Q', *dependencies)
    tail = bytes(12) + struct.pack('<I', len(localised))
    tail += b''.join(struct.pack('<QQ', pid, 0) for pid in localised)
    tail += struct.pack('<I', len(redirects))
    tail += b''.join(struct.pack('<QQQ', *pair, 0) for pair in redirects)
    return prefix + ids + struct.pack('<I', len(data)) + data + tail


class PackageRanges(unittest.TestCase):
    def test_batch_matches_the_two_id_search_even_next_to_shader_hashes(self):
        imports = {1: (2, 3), 2: (3,), 3: (), 4: (1, 1, 2), 5: ()}
        blob = _header(imports)
        ids = list(imports)
        wanted = [n.to_bytes(8, 'little') for n in (2, 3)]
        old = owners._imports(blob, 7, ids, wanted)
        self.assertEqual({k[0]: {v[0] for v in values} for k, values in old.items()},
                         {2: {1, 4}, 3: {1, 2}})
        batch = owners._reverse(blob, 7, ids)
        for pid, expected in zip((2, 3), old.values()):
            self.assertEqual(set(batch.importers(pid)),
                             {int.from_bytes(k, 'little') for k in expected})
        self.assertEqual(set(batch.importers(5)), set())
        self.assertEqual(set(batch.imports(4)), {1, 2})

    def test_reject_tables_with_aliased_shader_bytes_and_duplicate_package_ids(self):
        for duplicate in (False, True):
            blob = bytearray(_header({1: (2,), 2: ()}))
            if duplicate:
                struct.pack_into('<Q', blob, 28, 1)
            else:
                struct.pack_into('<I', blob, 44, 40)  # package 1's shader, not its imports
            with self.subTest(duplicate=duplicate), self.assertRaises(ValueError):
                owners._imports(bytes(blob), 7, [1], [bytes(8)])

    def test_truncated_names_and_embedded_ranges_do_not_prove_absence(self):
        good = _header({1: (2,), 2: ()})
        for damaged in (good[:-1], good+b'x', good[:-12]+struct.pack('<I', 100)+bytes(8),
                        good[:44]+bytes(4)+good[48:], good[:4]+bytes(4)+good[8:]):
            with self.subTest(blob=damaged), self.assertRaises(ValueError):
                owners._reverse(damaged, 7, [1, 2])

    def test_no_unclaimed_import_or_shader_ranges(self):
        # Count/offset changes must not turn an importer into a clean absence.
        for view in (32, 40):
            for zero_offset in (False, True):
                blob = bytearray(_header({5: (2,)}))
                struct.pack_into('<I', blob, view, 0)
                if zero_offset:
                    struct.pack_into('<I', blob, view+4, 0)
                with self.subTest(view=view, cleared=zero_offset), self.assertRaises(ValueError):
                    owners._reverse(blob, 7, [5])

    def test_unclaimed_trailing_import_bytes_without_any_active_view(self):
        blob = bytearray(_header({5: (2,)}))
        blob[32:48] = bytes(16)
        with self.assertRaises(ValueError):
            owners._imports(blob, 7, [5], [struct.pack('<Q', 2)])


class Stock(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root/'base.utoc'
        _utoc(self.path, _ROWS)
        for module, key, value in ((index, 'PAKS', str(self.root)), (index, '_INDEX', None),
                                   (index, '_CACHE_FILE', str(self.root/'index.json')),
                                   (config, '_CACHE', str(self.root/'cache')),
                                   (config, 'USMAP', str(self.root/'mapping.usmap')),
                                   (config, 'TOOLS', str(self.root/'tools')),
                                   (config, 'PAKS', str(self.root))):
            self.enterContext(patch.object(module, key, value))
        self.enterContext(patch.object(index, 'warm_views'))
        self.enterContext(patch('atelier.texture_history.compare'))
        self.reader = asset_evidence
        self.addCleanup(asset_evidence.invalidate)

    def test_complete_directory_detects_unindexed_added_and_removed_packages(self):
        store = lambda: owners.stock(owners.installation())
        self.assertTrue(store().directory_complete)
        extra = self.root/'patch_P.utoc'
        _utoc(extra, [(91, 'Other/Added', ())], identity=9)
        # No refresh yet. A path absent from yesterday's lookup can now be in use.
        self.assertFalse(store().directory_complete)
        config.invalidate_index()
        self.assertTrue(store().directory_complete)
        extra.unlink()
        self.assertFalse(store().directory_complete)
        config.invalidate_index()
        self.assertTrue(store().directory_complete)

    def test_new_winner_invalidates_a_previously_complete_directory(self):
        self.assertTrue(owners.stock(owners.installation()).directory_complete)
        _utoc(self.root/'patch_P.utoc', [(1, _MESH, (2,))], identity=9)
        self.assertFalse(owners.stock(owners.installation()).directory_complete)
        config.invalidate_index()
        self.assertTrue(owners.stock(owners.installation()).directory_complete)

    def test_union_counts_shadowed_importers_once_and_verifies_selected_mesh(self):
        _utoc(self.root/'patch_P.utoc', [(1, _MESH, (2,)), (2, _MAT, (7,)),
                                         (5, _OTHER, ())], identity=9)
        gen = self.reader.generation()
        with patch.object(owners, '_header', wraps=owners._header) as headers:
            refs = self.reader.references_many((_MESH, _MAT, _BASE), gen)
            self.assertEqual(refs[_MAT].importers, (_MESH,))
            self.assertEqual(refs[_MESH].importers, (_ACTOR,))
            self.assertEqual(refs[_BASE].importers, tuple(sorted((_MAT, _OTHER))))
            self.assertEqual([v.outcome for v in refs.values()], ['complete']*3)
            self.assertTrue(owners.verify(_MAT, _MESH))
            self.assertEqual(headers.call_count, 2)

    def test_read_only_group_checks_every_owner_between_two_source_reads(self):
        pairs = ((_MAT, _MESH), (_BASE, _MESH), (_OTHER, _MESH), (_MAT, _MESH))
        self.assertTrue(owners.verify(_MAT, _MESH))  # Prime the immutable package store.
        with (patch.object(owners, 'installation', wraps=owners.installation) as signatures,
              patch.object(owners, 'verify', wraps=owners.verify) as checked,
              patch.object(owners, '_owners', wraps=owners._owners) as scanned):
            self.assertEqual(owners.review_group(pairs), (True, False, False, True))
            self.assertEqual([call.args for call in checked.call_args_list], list(pairs))
            self.assertEqual([call.args[1:] for call in scanned.call_args_list],
                             [pairs[0], pairs[1], pairs[3]])
            self.assertEqual(signatures.call_count, 2)
        saved = checked.call_args.kwargs['_review']
        self.assertIsNone(saved.lookup)
        with self.assertRaises(ValueError):
            owners.verify(_MAT, _MESH, _review=saved)
        stamp = owners.installation()
        with patch.object(owners, 'installation', wraps=owners.installation) as signatures:
            self.assertEqual(owners.verify(_MAT, _MESH), stamp)
            self.assertEqual(signatures.call_count, 2)

    def test_weak_group_keeps_per_material_installation_checks(self):
        strong = owners.installation()
        weak = (*strong[:2], tuple((*row[:3], None) for row in strong[2]))
        self.assertTrue(weak[2])
        with (patch.object(owners, 'installation', return_value=weak) as signatures,
              patch.object(owners, '_owners', return_value=True) as scanned):
            self.assertEqual(owners.review_group(((_MAT, _MESH), (_BASE, _MESH))), (True, True))
            self.assertGreaterEqual(signatures.call_count, 5)
            self.assertEqual(scanned.call_count, 2)

    def test_read_only_group_discards_every_result_after_late_source_drift(self):
        self.assertTrue(owners.verify(_MAT, _MESH))
        pairs = ((_MAT, _MESH), (_MAT, _MESH))
        def assert_changed(action):
            calls = []
            def read(*args):
                calls.append(args)
                if len(calls) == len(pairs):
                    action()
                return True
            with patch.object(owners, '_owners', side_effect=read), self.assertRaises(ValueError):
                owners.review_group(pairs)
            self.assertEqual(len(calls), len(pairs))

        assert_changed(owners.invalidate)
        with patch.object(index, 'index_lookup', return_value=index.index_lookup()) as lookup:
            assert_changed(lambda: setattr(lookup, 'return_value', dict(lookup.return_value)))
        assert_changed(lambda: (self.root / 'new.pak').write_bytes(b'new'))

    def test_read_only_group_honours_cancellation_after_the_final_owner_check(self):
        stop = threading.Event()
        calls = []
        def cancel(*args):
            calls.append(args)
            if len(calls) == 2:
                stop.set()
            return True
        with (jobs.cancellation_scope(stop), patch.object(owners, '_owners', side_effect=cancel),
              self.assertRaises(jobs.Cancelled)):
            owners.review_group(((_MAT, _MESH), (_MAT, _MESH)))
        self.assertEqual(len(calls), 2)
        self.assertTrue(owners.verify(_MAT, _MESH))

    def test_shadowed_foreign_mesh_user_still_fails_the_ownership_gate(self):
        _utoc(self.path, _ROWS + [(8, _OTHER+'2', (1,))])
        _utoc(self.root/'patch_P.utoc', [(8, _OTHER+'2', ())], identity=9)
        self.assertEqual(set(self.reader.references(_MESH, self.reader.generation()).importers),
                         {_ACTOR, _OTHER+'2'})
        with self.assertRaises(ValueError):
            owners.verify(_MAT, _MESH)

    def test_mount_variants_are_independent_and_spelling_requires_proof(self):
        _utoc(self.root/'lq.utoc', [(11, _BASE, ())], mount='Marvel/Content/Marvel_LQ/', identity=9)
        _utoc(self.root/'plug.utoc', [(12, _BASE, ())], mount='Marvel/Plugins/Art/Content/', identity=10)
        gen = self.reader.generation()
        paths = [_BASE, 'Marvel_LQ/'+_BASE, 'Plugins/Art/'+_BASE]
        refs = self.reader.references_many(paths, gen)
        self.assertEqual([(refs[p].outcome, len(refs[p].importers)) for p in paths],
                         [('complete', 2), ('complete', 0), ('complete', 0)])
        for name in (_BASE.lower(), _BASE+'.uasset', _BASE+'/../x', _BASE+'Missing'):
            result = self.reader.references(name, gen)
            self.assertNotEqual(result.outcome, 'complete')
            self.assertTrue(result.issues)

    def test_redirect_and_localisation_are_scoped_to_affected_edges(self):
        _utoc(self.path, _ROWS, redirects=[(2, 30)], localised=[5])
        gen = self.reader.generation()
        self.assertEqual(self.reader.references(_TABLE, gen).outcome, 'complete')
        for path in (_MAT, _OTHER, _BASE):
            self.assertNotEqual(self.reader.references(path, gen).outcome, 'complete')
        with self.assertRaises(ValueError):
            owners.verify(_MAT, _MESH)

    def test_collided_id_or_unresolved_importer_is_not_exclusive(self):
        _utoc(self.path, _ROWS, extra={12: (3,)})
        _utoc(self.root/'patch_P.utoc', [(2, _OTHER+'2', ())], identity=9)
        for path in (_MAT, _OTHER+'2', _BASE):
            result = self.reader.references(path, self.reader.generation())
            self.assertNotEqual(result.outcome, 'complete')
            self.assertTrue(result.issues)
        with self.assertRaises(ValueError):
            owners.verify(_MAT, _MESH)

    def test_different_ids_at_the_same_mounted_path_cannot_hide_a_user(self):
        _utoc(self.root/'patch_P.utoc', [(12, _MAT, (3, 7)), (1, _MESH, (12,))], identity=9)
        result = self.reader.references(_MAT, self.reader.generation())
        self.assertNotEqual(result.outcome, 'complete')
        with self.assertRaises(ValueError):
            owners.verify(_MAT, _MESH)

    def test_patched_directory_cannot_alias_a_different_mount(self):
        _utoc(self.root/'patch_P.utoc', [(12, _MAT, (3, 7))],
              mount='Engine/Content/', identity=9)
        result = self.reader.references(_MAT, self.reader.generation())
        self.assertNotEqual(result.outcome, 'complete')

    def test_changed_header_during_scan_cannot_produce_a_clean_result(self):
        ucas = self.path.with_suffix('.ucas')
        original = owners._header

        def changed(*args):
            blob = original(*args)
            before = ucas.stat()
            data = ucas.read_bytes()
            ucas.write_bytes(data[:-21]+b'x'+data[-20:])
            os.utime(ucas, ns=(before.st_atime_ns, before.st_mtime_ns))
            return blob

        with patch.object(owners, '_header', changed):
            result = self.reader.references(_MAT, self.reader.generation())
        self.assertNotEqual(result.outcome, 'complete')

    def test_one_bad_header_reports_known_sharing_and_stays_retryable(self):
        bad = self.root/'broken.utoc'
        _utoc(bad, [(11, _OTHER+'2', (3,))], identity=11)
        bad.with_suffix('.ucas').write_bytes(b'x')
        result = self.reader.references(_BASE, self.reader.generation())
        self.assertEqual((result.outcome, set(result.importers)), ('partial', {_MAT, _OTHER}))
        self.assertTrue(result.issues)
        _utoc(bad, [(11, _OTHER+'2', (3,))], identity=11)
        result = self.reader.references(_BASE, self.reader.generation())
        self.assertEqual((result.outcome, len(result.importers)), ('complete', 3))

    def test_snapshot_pins_exact_winning_dependency_bytes_outside_the_project(self):
        _utoc(self.root/'patch_P.utoc', [(2, _MAT, (3, 7))], identity=12)
        project = self.root/'mine'
        def read(*_):
            self.assertNotEqual(Path(config.get_import_root()), project.resolve())
            return _components()
        with config.project_context(project), patch(
                'atelier.handlers.costume_components.stock_evidence', read, create=True):
            gen = self.reader.generation()
            result = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
            self.assertEqual(Path(config.get_import_root()), project.resolve())
        self.assertEqual(result.outcome, 'complete', result.issues)
        self.assertEqual(result.bindings, _components().bindings)
        assets = {a.path: a for a in result.assets}
        self.assertEqual(set(assets), {_MESH, _ACTOR, _MAT, _MASTER, _TABLE, _BASE})
        self.assertEqual(assets[_MAT].container, 'patch_P.utoc')
        self.assertEqual(assets[_MAT].digest, sha256(b'patch_P:2').hexdigest())
        self.assertEqual(assets[_MAT].package_id, '0000000000000002')
        self.assertEqual(assets[_BASE].digest, sha256(b'base:3').hexdigest())
        self.assertEqual({r.path for r in result.references}, set(assets))
        self.assertTrue(self.reader.revalidate(snapshot=result))
        path = self.path.with_suffix('.ucas')
        info = path.stat()
        path.write_bytes(path.read_bytes().replace(b'base:3', b'edit:3'))
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertFalse(self.reader.revalidate(result))

    def test_limited_slot_does_not_erase_unrelated_actor_evidence(self):
        stock = _components()
        for scope, outcome in (('slot_hidden', 'complete'), ('actor_missing', 'partial')):
            self.reader.invalidate()
            err = Issue(scope, _OTHER, 'Missing details', 'Refresh')
            limited = Components(stock.bindings, (err,), stock.dependencies)
            with patch('atelier.handlers.costume_components.stock_evidence',
                       return_value=limited, create=True):
                result = self.reader.snapshot('1001001', ('gameplay',), generation=self.reader.generation())
                self.assertEqual(result.outcome, outcome)
                self.assertIn(err, result.issues)

    def test_absent_parent_actor_and_missing_form_leave_global_evidence_partial(self):
        stock = _components()
        parent = _ROOT+'Hero_Parent'
        for forms, dependencies in ((('gameplay',), (_TABLE, parent)), (('gameplay', 'lobby'), (_TABLE,))):
            with self.subTest(forms=forms), patch(
                    'atelier.handlers.costume_components.stock_evidence',
                    return_value=Components(stock.bindings, (), dependencies), create=True):
                result = self.reader.snapshot('1001001', forms, generation=self.reader.generation())
                self.assertEqual(result.outcome, 'partial')
                self.assertTrue(result.issues)

    def test_failed_slot_and_missing_dependency_are_not_interchangeable(self):
        stock = _components()
        failed = _ROOT+'Meshes/SK_Secondary'
        issue = Issue('mesh_unreadable', failed, 'Missing details', 'Refresh')
        components = Components(stock.bindings, (issue,), (_TABLE, failed))
        with patch('atelier.handlers.costume_components.stock_evidence',
                   return_value=components, create=True):
            result = self.reader.snapshot('1001001', ('gameplay',), generation=self.reader.generation())
        self.assertEqual(result.outcome, 'complete')
        self.assertIn(issue, result.issues)

    def test_local_manifest_pins_reader_versions_without_private_paths_or_keys(self):
        tools = Path(config.TOOLS)
        (tools/'AtelierNative').mkdir(parents=True)
        (tools/'tools.json').write_text(json.dumps({
            'tools': {'AtelierNative': {'version': '1.23.45', 'files': {'local': str(self.root)}}}
        }), encoding='utf-8')
        codec = tools/'AtelierNative/oo2core_9_win64.dll'
        codec.write_bytes(b'codec')
        gen = self.reader.generation()
        with patch('atelier.handlers.costume_components.stock_evidence',
                   return_value=_components(), create=True):
            self.reader.snapshot('1001001', ('gameplay',), generation=gen)
        marker = Path(config._CACHE)/'asset-evidence'/'v1'/gen/'manifest.json'
        data = marker.read_bytes()
        self.assertEqual(sha256(data).hexdigest(), gen)
        self.assertNotIn(self.root.name.encode(), data)
        self.assertNotIn(index._aes_fingerprint().encode(), data)
        self.assertIn(b'1.23.45', data)
        self.assertIn(sha256(b'codec').hexdigest().encode(), data)
        codec.write_bytes(b'new-codec')
        self.assertNotEqual(self.reader.generation(), gen)

    def test_expiry_does_not_delete_a_foreign_digest_named_file(self):
        with patch('atelier.handlers.costume_components.stock_evidence',
                   return_value=_components(), create=True):
            gen = self.reader.generation()
            self.reader.snapshot('1001001', ('gameplay',), generation=gen)
            folder = Path(config._CACHE)/'asset-evidence'/'v1'/gen
            foreign = folder/('0'*64+'.json')
            foreign.write_bytes(b'foreign')
            os.utime(foreign, (1, 1))
            for n in range(1, 65):
                (folder/(f'{n:064x}.json')).write_bytes(b'unrecognised')
            self.reader.snapshot('1001002', ('gameplay',), generation=gen)
            self.assertTrue(foreign.exists())

    def test_manifest_corruption_and_replacement_do_not_survive_a_warm_hit(self):
        gen = self.reader.generation()
        with patch('atelier.handlers.costume_components.stock_evidence',
                   return_value=_components(), create=True):
            first = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
            marker = Path(config._CACHE)/'asset-evidence'/'v1'/gen/'manifest.json'
            marker.write_text('{"schema":"false"}', encoding='utf-8')
            second = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
        self.assertEqual(second, first)
        self.assertEqual(sha256(marker.read_bytes()).hexdigest(), gen)

    def test_bad_path_rejected_without_starting_a_store_pass(self):
        gen = self.reader.generation()
        with patch.object(owners, '_header', wraps=owners._header) as header:
            self.assertEqual(self.reader.references('../outside', gen).outcome, 'unverified')
            self.assertEqual(header.call_count, 0)

    def test_erasing_an_import_count_does_not_prove_exclusive_use(self):
        other = self.root/'other.utoc'
        _utoc(other, [(12, _OTHER+'2', (2,))], identity=15)
        payload = other.with_suffix('.ucas')
        data = bytearray(payload.read_bytes())
        struct.pack_into('<II', data, len(b'other:12') + 32, 0, 0)
        payload.write_bytes(data)
        result = self.reader.references(_MAT, self.reader.generation())
        self.assertEqual(result.outcome, 'partial')
        with self.assertRaises(ValueError):
            owners.verify(_MAT, _MESH)

    def test_standalone_owner_gate_rechecks_same_stamp_addition_and_removal(self):
        other = self.root/'other.utoc'
        _utoc(other, [(12, _OTHER+'2', (7,))], identity=15)
        payload = other.with_suffix('.ucas')
        original = payload.stat()
        self.assertTrue(owners.verify(_MAT, _MESH))
        for pid in (2, 7):
            data = bytearray(payload.read_bytes())
            struct.pack_into('<Q', data, len(b'other:12') + 48, pid)
            payload.write_bytes(data)
            os.utime(payload, ns=(original.st_atime_ns, original.st_mtime_ns))
            self.assertEqual(payload.stat().st_mtime_ns, original.st_mtime_ns)
            if pid == 2:
                with self.assertRaises(ValueError):
                    owners.verify(_MAT, _MESH)
            else:
                self.assertTrue(owners.verify(_MAT, _MESH))

    def _interrupted_publish(self, kind, after_manifest):
        event = threading.Event()
        original = storage.atomic_json
        gen = self.reader.generation()

        def interrupted(path, *args, **kwargs):
            original(path, *args, **kwargs)
            if 'asset-evidence' in Path(path).parts and (Path(path).name == 'manifest.json') == after_manifest:
                if kind == 'cancelled':
                    event.set()
                else:
                    self.path.with_suffix('.pak').write_bytes(b'patch')

        with patch.object(storage, 'atomic_json', interrupted), jobs.cancellation_scope(event), patch(
                'atelier.handlers.costume_components.stock_evidence', return_value=_components(), create=True):
            if kind == 'cancelled':
                with self.assertRaises(jobs.Cancelled):
                    self.reader.snapshot('1001001', ('gameplay',), generation=gen)
            else:
                result = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
                self.assertEqual(result.outcome, 'stale')
        folder = Path(config._CACHE)/'asset-evidence'/'v1'/gen
        self.assertFalse(folder.exists())

    def test_cancelled_after_manifest_before_snapshot(self):
        self._interrupted_publish('cancelled', True)

    def test_cancelled_after_snapshot_write(self):
        self._interrupted_publish('cancelled', False)

    def test_changed_after_manifest_before_snapshot(self):
        self._interrupted_publish('stale', True)

    def test_changed_after_snapshot_write(self):
        self._interrupted_publish('stale', False)

    def test_missing_verified_material_cannot_survive_as_verified(self):
        _utoc(self.path, [row for row in _ROWS if row[1] != _MAT])
        with patch('atelier.handlers.costume_components.stock_evidence',
                   return_value=_components(), create=True):
            result = self.reader.snapshot('1001001', ('gameplay',), generation=self.reader.generation())
            self.assertNotEqual(result.bindings[0].confidence, 'verified')
            self.assertEqual(result.outcome, 'partial')
            self.assertFalse(self.reader.revalidate(result))

    def test_unreadable_sibling_does_not_hide_an_independent_verified_slot(self):
        good, = _components().bindings
        absent = _ROOT+'Materials/Missing'
        sibling = replace(good, slot_index=1, slot='Other', material=absent, default=absent)
        with patch('atelier.handlers.costume_components.stock_evidence',
                   return_value=Components((good, sibling), dependencies=(_TABLE,)), create=True):
            result = self.reader.snapshot('1001001', ('gameplay',), generation=self.reader.generation())
            self.assertEqual(result.outcome, 'complete')
            self.assertEqual([b.confidence for b in result.bindings], ['verified', 'unknown'])
            self.assertIn(absent, {i.path for i in result.issues})
            self.assertNotEqual(next(r.outcome for r in result.references if r.path == absent), 'complete')

    def test_unknown_change_time_rechecks_reverse_inputs_before_reuse(self):
        def weak_stamp(path, stat):
            return stat.st_size, stat.st_mtime_ns, None

        other = self.root/'other.utoc'
        _utoc(other, [(12, _OTHER+'2', (7,))], identity=15)
        payload = other.with_suffix('.ucas')
        original = payload.stat()
        with patch.object(index, 'file_stamp', weak_stamp), patch(
                'atelier.handlers.costume_components.stock_evidence', return_value=_components(), create=True):
            gen = self.reader.generation()
            old = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
            self.assertTrue(self.reader.revalidate(old))
            data = bytearray(payload.read_bytes())
            struct.pack_into('<Q', data, len(b'other:12') + 48, 2)
            payload.write_bytes(data)
            os.utime(payload, ns=(original.st_atime_ns, original.st_mtime_ns))
            with self.assertRaises(ValueError):
                owners.verify(_MAT, _MESH)
            self.assertFalse(self.reader.revalidate(old))
            updated = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
            self.assertEqual(len(next(r.importers for r in updated.references if r.path == _MAT)), 2)

    def test_transitive_shader_users_are_lazy_but_their_source_bytes_stay_pinned(self):
        dependency = 'Shaders/Functions/Blend'
        rows = [*_ROWS[:-1], (7, _MASTER, (8,)), (8, dependency, ())]
        _utoc(self.path, rows)
        gen = self.reader.generation()
        with patch('atelier.handlers.costume_components.stock_evidence',
                   return_value=_components(), create=True):
            result = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
        self.assertIn(dependency, {a.path for a in result.assets})
        self.assertEqual({r.path for r in result.references}, {_MESH, _MAT, _BASE, _ACTOR, _TABLE, _MASTER})
        self.assertEqual(self.reader.references(dependency, gen).importers, (_MASTER,))

    def test_large_scope_reuses_checked_memory_without_reextracting(self):
        with patch.object(self.reader, '_MAX_RECORD', 1024), patch(
                'atelier.handlers.costume_components.stock_evidence',
                return_value=_components(), create=True) as reader:
            gen = self.reader.generation()
            first = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
            for _ in range(20):
                self.assertEqual(self.reader.snapshot('1001001', ('gameplay',), generation=gen), first)
            self.assertEqual(reader.call_count, 1)
            self.reader.invalidate()
            self.assertEqual(self.reader.snapshot('1001001', ('gameplay',), generation=gen), first)
            self.assertEqual(reader.call_count, 2)

    def test_memory_only_expiry_preserves_recent_receipts_and_foreign_files(self):
        root = Path(config._CACHE)/'asset-evidence'/'v1'
        foreign = b'{"schema":"other-app"}'
        marker = root/sha256(foreign).hexdigest()/'manifest.json'
        marker.parent.mkdir(parents=True)
        marker.write_bytes(foreign)
        values = []
        with patch.object(self.reader, '_MAX_RECORD', 1024), patch(
                'atelier.handlers.costume_components.stock_evidence', return_value=_components(), create=True):
            for n in range(9):
                Path(config.USMAP).write_bytes(b'm'*(n+1))
                gen = self.reader.generation()
                values.append(self.reader.snapshot('1001001', ('gameplay',), generation=gen))
                if n == 0:
                    sibling = root/gen/'unrelated.txt'
                    sibling.write_bytes(b'keep')
            self.assertTrue(self.reader.revalidate(values[-1]))
            self.assertEqual(marker.read_bytes(), foreign)
            self.assertEqual(sibling.read_bytes(), b'keep')
            self.assertEqual({p.name for p in root.iterdir()},
                             {marker.parent.name, sibling.parent.name, *(v.generation for v in values[-4:])})

    def test_over_budget_scope_keeps_observations_but_cannot_authorise(self):
        with patch.object(self.reader, '_MEMORY_BUDGET', 1024), patch(
                'atelier.handlers.costume_components.stock_evidence', return_value=_components(), create=True):
            result = self.reader.snapshot('1001001', ('gameplay',), generation=self.reader.generation())
        self.assertEqual(result.outcome, 'partial')
        self.assertTrue(result.bindings)
        self.assertIn('limit', [issue.code for issue in result.issues])
        self.assertFalse(self.reader.revalidate(result))

    def test_cache_write_failure_is_retryable_and_non_authorising(self):
        gen = self.reader.generation()
        index.ensure_index()
        with patch('atelier.handlers.costume_components.stock_evidence', return_value=_components(), create=True):
            with patch.object(storage, 'atomic_json', side_effect=PermissionError('read-only')):
                result = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
            self.assertEqual(result.outcome, 'partial')
            self.assertIn('cache', [issue.code for issue in result.issues])
            self.assertFalse(self.reader.revalidate(result))
            self.assertTrue(self.reader.revalidate(self.reader.snapshot('1001001', ('gameplay',), generation=gen)))

    def _interrupted_rename(self, stage):
        gen = self.reader.generation()
        target = Path(config._CACHE)/'asset-evidence'/'v1'/gen
        original = os.replace

        def fail(source, dest):
            path = Path(dest)
            if path.parent == target and (path.name == 'manifest.json') == (stage == 'manifest'):
                raise PermissionError('cache blocked')
            original(source, dest)

        with patch.object(os, 'replace', fail), patch(
                'atelier.handlers.costume_components.stock_evidence', return_value=_components(), create=True):
            result = self.reader.snapshot('1001001', ('gameplay',), generation=gen)
        self.assertEqual(result.outcome, 'partial')
        self.assertFalse(self.reader.revalidate(result))
        self.assertFalse(target.exists())

    def test_failed_marker_rename_leaves_no_empty_generation(self):
        self._interrupted_rename('manifest')

    def test_failed_final_rename_leaves_no_marker_or_receipt(self):
        self._interrupted_rename('snapshot')

    def test_cancelled_marker_rename_cannot_commit_a_snapshot(self):
        gen = self.reader.generation()
        target = Path(config._CACHE)/'asset-evidence'/'v1'/gen
        cancelled = threading.Event()
        original = os.replace

        def stop(source, dest):
            original(source, dest)
            if Path(dest) == target/'manifest.json':
                cancelled.set()

        with patch.object(os, 'replace', stop), jobs.cancellation_scope(cancelled), patch(
                'atelier.handlers.costume_components.stock_evidence', return_value=_components(), create=True):
            with self.assertRaises(jobs.Cancelled):
                self.reader.snapshot('1001001', ('gameplay',), generation=gen)
        self.assertFalse(target.exists())


if __name__ == '__main__':
    unittest.main()
