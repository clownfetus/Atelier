# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Trash keeps every edit sidecar and selection, without entering discovery or exports."""
import atexit
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix='atelier-trash-')
os.environ['ATELIER_DATA_DIR'] = data.name
from atelier import config as C, project_meta as PM, project_trash as T, asset_cache as AC
from atelier.web import routes as R, browse


def cleanup():
    R._observer.stop(); R._observer.join(); data.cleanup()


atexit.register(cleanup)


def call(path, body=None, method='POST'):
    env = {}; setup_testing_defaults(env)
    raw = json.dumps(body or {}).encode()
    env.update(REQUEST_METHOD=method, PATH_INFO=path, CONTENT_TYPE='application/json',
               CONTENT_LENGTH=str(len(raw)), **{'wsgi.input':io.BytesIO(raw), 'HTTP_X_ATELIER_PROJECT':'Trash'})
    return json.loads(b''.join(R.app(env, lambda *_args: None)))


class Trash(unittest.TestCase):
    def setUp(self):
        self.root = Path(C.PROJECTS_ROOT, 'Trash'); self.root.mkdir(parents=True, exist_ok=True)
        self.scope = C.project_context(str(self.root)); self.scope.__enter__()
        self.addCleanup(self.scope.__exit__, None, None, None)
        self.addCleanup(self.clear)
        self.tex = 'Characters/1029/1029001/Textures/T_Test'
        self.mat = 'Characters/1029/1029001/Materials/MI_Test'
        self.mesh = 'Characters/1029/1029001/Meshes/SK_Test'

    def clear(self):
        import shutil
        shutil.rmtree(self.root)
        AC.clear()

    def test_metadata_restore_waits_for_an_open_reader(self):
        PM.set_deselected(self.root, [self.tex])
        snapshot = {'opts': {'no_mips': True}, 'deselected': True}
        entered, release, replacing = threading.Event(), threading.Event(), threading.Event()
        read_json, replace = PM.json.load, PM.os.replace
        reader_id = None

        def read(stream, *args, **kwargs):
            if threading.get_ident() == reader_id:
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('Metadata reader was not released')
            return read_json(stream, *args, **kwargs)

        def read_metadata():
            nonlocal reader_id
            reader_id = threading.get_ident()
            return PM.load(self.root)

        def publish(source, destination):
            replacing.set()
            if not release.is_set():
                raise PermissionError('Windows reader still holds project.json open')
            return replace(source, destination)

        with patch.object(PM.json, 'load', side_effect=read), patch.object(PM.os, 'replace', side_effect=publish):
            with ThreadPoolExecutor(max_workers=2) as workers:
                reader = workers.submit(read_metadata)
                try:
                    self.assertTrue(entered.wait(2))
                    writer = workers.submit(PM.restore_asset, self.root, self.mat, snapshot)
                    self.assertFalse(replacing.wait(.2))
                finally:
                    release.set()
                self.assertIn(self.tex, reader.result(timeout=5)['deselected'])
                writer.result(timeout=5)
        self.assertTrue(replacing.is_set())
        self.assertEqual(PM.get_asset_opts(self.root, self.mat), snapshot['opts'])
        self.assertEqual(PM.get_deselected(self.root), {self.tex, self.mat})

    def seed(self, gr, ext='.png', legacy=False):
        base = C.project_base_legacy(gr) if legacy else C.project_base(gr)
        path = Path(base + ext); path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((gr + ext).encode())
        cached = str(Path(C.WORK_IMPORT_ROOT, Path(gr).name))
        AC.record(gr, cached, 'fixture.pak', '../../../Marvel/Content/')
        PM.set_asset_opts(str(self.root), gr, {'blank':True, 'color_inten':{'Tint':4}})
        PM.set_deselected(str(self.root), PM.get_deselected(str(self.root)) | {gr})
        return path

    def test_http_multi_delete_and_undo_preserve_all_bytes_and_metadata(self):
        files = [self.seed(self.tex), self.seed(self.mat, '.json')]
        files += [self.seed(self.mesh, ext) for ext in T.EDIT_EXTS[2:]]
        original = {p:p.read_bytes() for p in files}
        opts = PM.get_asset_opts(str(self.root)); selected = PM.get_deselected(str(self.root))
        deleted = call('/api/delete_imported', {'game_rels':[self.tex,self.mat,self.mesh]})
        self.assertEqual(deleted['deleted'], 3)
        self.assertEqual(len(list((self.root/T.DIRECTORY).iterdir())), 1)
        self.assertEqual(browse.all_imported(), [])
        self.assertEqual(PM.get_asset_opts(str(self.root)), {})
        self.assertEqual(PM.get_deselected(str(self.root)), set())
        result = call('/api/restore_imported', {'entry':deleted['entry']})
        self.assertTrue(result['ok']); self.assertEqual(set(result['game_rels']), {self.tex,self.mat,self.mesh})
        for path, contents in original.items(): self.assertEqual(path.read_bytes(), contents)
        self.assertEqual(PM.get_asset_opts(str(self.root)), opts)
        self.assertEqual(PM.get_deselected(str(self.root)), selected)
        self.assertEqual(len(browse.all_imported()), 3)
        self.assertIsNotNone(AC.get(self.mesh))

    def test_legacy_layout_is_discoverable_after_cache_recreation(self):
        path = self.seed(self.tex, legacy=True); before = path.read_bytes()
        result = T.remove(str(self.root), [self.tex]); self.assertIsNone(AC.by_name('T_Test'))
        self.assertTrue(T.restore(str(self.root), result['entry'])['ok'])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(browse.all_imported()[0]['game_rel'], self.tex)

    def test_a_flat_legacy_edit_is_not_owned_by_another_folder(self):
        path = self.seed(self.tex, legacy=True)
        other = 'Other/' + path.stem
        self.assertFalse(browse._imported_exists(other, '.png'))
        self.assertEqual(T.remove(self.root, [other])['deleted'], 0)
        self.assertTrue(path.exists())
        result = T.remove(self.root, [other, self.tex])
        self.assertEqual(result['deleted'], 1)
        self.assertTrue(T.restore(self.root, result['entry'])['ok'])
        self.assertTrue(path.exists())

    def test_imported_reports_real_file_modification_time(self):
        path = self.seed(self.tex)
        os.utime(path, (1700000000,1700000000))
        item = call('/api/imported',method='GET')[0]
        self.assertEqual(item['modified'],1700000000)
        self.assertEqual(item['modified'],item['mtime'])

    def test_restore_preserves_reimport_and_restores_nonconflicting_assets(self):
        texture = self.seed(self.tex); material = self.seed(self.mat, '.json')
        deleted = T.remove(str(self.root), [self.tex,self.mat])
        texture.write_bytes(b'new user edit')
        PM.set_asset_opts(str(self.root), self.tex, {'no_mips':True})
        result = T.restore(str(self.root), deleted['entry'])
        self.assertFalse(result['ok']); self.assertEqual(result['conflicts'], [self.tex])
        self.assertEqual(result['game_rels'], [self.mat]); self.assertTrue(material.exists())
        self.assertEqual(texture.read_bytes(), b'new user edit')
        self.assertEqual(PM.get_asset_opts(str(self.root), self.tex), {'no_mips':True})
        self.assertTrue((self.root/T.DIRECTORY/deleted['entry']).is_dir())

    def test_copy_failure_rolls_back_whole_delete(self):
        files = [self.seed(self.tex), self.seed(self.mat, '.json')]
        original = os.replace
        def replace(source, dest):
            if str(dest).endswith('MI_Test.json') and T.DIRECTORY in str(dest): raise OSError('disk full')
            return original(source,dest)
        with patch.object(T.os, 'replace', side_effect=replace), self.assertRaises(OSError):
            T.remove(str(self.root), [self.tex,self.mat])
        self.assertTrue(all(p.is_file() for p in files)); self.assertEqual(len(browse.all_imported()),2)
        self.assertTrue(PM.get_asset_opts(str(self.root), self.tex)['blank'])

    def test_purge_bounds_age_and_count(self):
        entries = []
        for index in range(23):
            self.seed(self.tex)
            # Keep watchdog's rename queue on the real clock: a process-wide time.time
            # patch can turn its delayed-event wait into a decades-long sleep on Linux.
            with patch.object(T, 'time') as clock:
                clock.time.return_value = 1000000 + index
                entries.append(T.remove(str(self.root), [self.tex])['entry'])
        self.assertEqual(len(list((self.root/T.DIRECTORY).iterdir())),20)
        self.assertFalse((self.root/T.DIRECTORY/entries[0]).exists())
        T.purge(str(self.root), 1000000+T.MAX_AGE+24)
        self.assertEqual(list((self.root/T.DIRECTORY).iterdir()),[])

    def test_interrupted_rollback_preserves_earlier_and_newer_files(self):
        texture = self.seed(self.tex); self.seed(self.mat, '.json')
        before = texture.read_bytes(); original = os.replace
        def replace(source, dest):
            if str(dest).endswith('MI_Test.json') and T.DIRECTORY in str(dest):
                texture.write_bytes(b'new external edit')
                raise OSError('interrupted')
            return original(source,dest)
        with patch.object(T.os,'replace',side_effect=replace),self.assertRaisesRegex(RuntimeError,'earlier files remain'):
            T.remove(str(self.root),[self.tex,self.mat])
        T.purge(str(self.root))
        self.assertEqual(texture.read_bytes(),b'new external edit')
        saved=list((self.root/T.DIRECTORY).rglob('T_Test.png'))
        self.assertEqual(len(saved),1);self.assertEqual(saved[0].read_bytes(),before)

    def test_conflicting_rollback_keeps_newer_settings_and_is_never_replayed(self):
        texture = self.seed(self.tex); material = self.seed(self.mat, '.json'); before = texture.read_bytes()
        result = T.remove(str(self.root), [self.tex, self.mat]); folder = self.root/T.DIRECTORY/result['entry']
        manifest = json.loads((folder/'manifest.json').read_text()); manifest['state'] = 'moving'
        (folder/'manifest.json').write_text(json.dumps(manifest))
        # A crash left the delete half-done, and a newer edit was saved before the project reopened.
        texture.write_bytes(b'newer edit'); PM.set_asset_opts(str(self.root), self.tex, {'no_mips': True})
        for _ in range(2):  # Every project list, project switch and delete purges again.
            T.purge(str(self.root))
            self.assertEqual(texture.read_bytes(), b'newer edit')
            self.assertEqual(PM.get_asset_opts(str(self.root), self.tex), {'no_mips': True})
            self.assertNotIn(self.tex, PM.get_deselected(str(self.root)))
            self.assertTrue(material.is_file()); self.assertIn(self.mat, PM.get_deselected(str(self.root)))
        self.assertEqual(json.loads((folder/'manifest.json').read_text())['state'], 'kept')
        T.purge(str(self.root), T.time.time() + 2 * T.MAX_AGE)
        self.assertEqual([p.read_bytes() for p in folder.rglob('T_Test.png')], [before])

    def test_locked_file_is_reported_as_json_and_rolled_back(self):
        files = [self.seed(self.mat, '.json')] + [self.seed(self.mesh, ext) for ext in ('.blend', '.mesh.json')]
        original = os.replace
        def replace(source, dest):
            if str(source).endswith('SK_Test.blend') and T.DIRECTORY in str(dest):
                raise PermissionError(13, 'The process cannot access the file because it is being used by another process', str(source))
            return original(source, dest)
        with patch.object(T.os, 'replace', side_effect=replace):
            result = call('/api/delete_imported', {'game_rels':[self.mat, self.mesh]})
        self.assertFalse(result['ok'])
        self.assertIn('SK_Test.blend could not be moved to the project trash', result['error'])
        self.assertIn('Close any program using it', result['error'])
        self.assertTrue(all(p.is_file() for p in files))
        self.assertTrue(PM.get_asset_opts(str(self.root), self.mesh)['blank'])
        self.assertEqual(list((self.root/T.DIRECTORY).iterdir()), [])

    def test_interrupted_http_delete_reports_where_earlier_files_remain(self):
        texture = self.seed(self.tex); self.seed(self.mat, '.json'); original = os.replace
        def replace(source, dest):
            if str(dest).endswith('MI_Test.json') and T.DIRECTORY in str(dest):
                texture.write_bytes(b'new external edit')
                raise OSError('interrupted')
            return original(source, dest)
        with patch.object(T.os, 'replace', side_effect=replace):
            result = call('/api/delete_imported', {'game_rels':[self.tex, self.mat]})
        self.assertFalse(result['ok']); self.assertIn('earlier files remain', result['error'])

    def test_trash_is_absent_from_discovery_counts_and_project_archive(self):
        self.seed(self.tex); self.seed(self.mat,'.json')
        grant = call('/api/confirm_action', {'action': '/api/delete_all_imported'})
        result = call('/api/delete_all_imported', {'confirmation': grant['confirmation']})
        self.assertEqual(result['deleted'],2)
        self.assertEqual(browse.all_imported(),[])
        self.assertIsNone(browse.game_rel_from_token(browse.token(self.tex)))
        project = next(p for p in R._list_projects() if p['name']=='Trash')
        self.assertEqual(project['asset_count'],0)
        archive = R._build_project_zip(['Trash'])
        with zipfile.ZipFile(archive) as z:
            self.assertFalse(any(T.DIRECTORY in p for p in z.namelist()))
        self.assertTrue(T.restore(str(self.root), result['entry'])['ok'])

    def test_project_picker_counts_edits_like_the_tray(self):
        self.seed(self.tex)
        self.seed(self.tex, '.asset.json').write_text(json.dumps({
            'version': 1, 'id': 'a'*32, 'file_type': 'texture'}))
        self.seed(self.mesh, '.blend')
        self.seed(self.mesh, '.blend.mat.json')
        self.seed(self.mesh, '.graft.json')
        self.seed('Audio/Streams/42', '.audio.json').write_text('{}')
        self.seed('Audio/Streams/42', '.wav')
        for preview in [False, True]:
            if preview:
                self.seed(self.mesh, '.mesh.json')
            rows = browse.all_imported()
            project = next(p for p in R._list_projects() if p['name'] == 'Trash')
            self.assertEqual(len(rows), 3)
            self.assertEqual(project['asset_count'], len(rows))

    def test_invalid_entry_and_symlink_paths_cannot_escape_project(self):
        with self.assertRaises(ValueError): T.restore(str(self.root), '../elsewhere')
        with self.assertRaises(ValueError): T._inside(self.root, '../T_Test.png')
        with self.assertRaises(ValueError): C.project_base('.atelier-trash/entry/files/Fixture/T_Test')

    def test_interrupted_delete_recovers_on_open(self):
        path = self.seed(self.tex)
        result = T.remove(str(self.root),[self.tex]); folder = self.root/T.DIRECTORY/result['entry']
        manifest = json.loads((folder/'manifest.json').read_text()); manifest['state']='moving'
        (folder/'manifest.json').write_text(json.dumps(manifest))
        T.purge(str(self.root))
        self.assertTrue(path.exists()); self.assertTrue(PM.get_asset_opts(str(self.root),self.tex)['blank'])

    def test_http_listing_waits_for_an_in_progress_delete(self):
        path = self.seed(self.tex)
        moved, release, listing_done = threading.Event(), threading.Event(), threading.Event()
        replace = T.os.replace

        def move(source, target):
            result = replace(source, target)
            if Path(source) == path and T.DIRECTORY in Path(target).parts:
                moved.set()
                if not release.wait(5):
                    raise TimeoutError('Trash delete was not released')
            return result

        def list_trash():
            try:
                return call('/api/trash', method='GET')
            finally:
                listing_done.set()

        with patch.object(T.os, 'replace', side_effect=move), ThreadPoolExecutor(max_workers=2) as workers:
            deleting = workers.submit(call, '/api/delete_imported', {'game_rel': self.tex})
            try:
                self.assertTrue(moved.wait(5))
                listing = workers.submit(list_trash)
                self.assertFalse(listing_done.wait(.5), 'Listing ran while the delete was moving files')
            finally:
                release.set()
            deleted = deleting.result(timeout=5)
            listed = listing.result(timeout=5)
        self.assertTrue(deleted['ok'])
        self.assertEqual([item['entry'] for item in listed['entries']], [deleted['entry']])
        self.assertFalse(path.exists())

    def test_trash_keeps_colliding_asset_sidecars_together(self):
        mesh = self.seed(self.mesh, '.blend')
        sidecar = self.seed(self.mesh, '.mesh.json')
        old_mesh, old_sidecar = mesh.read_bytes(), sidecar.read_bytes()
        deleted = T.remove(str(self.root), [self.mesh])
        folder = self.root / T.DIRECTORY / deleted['entry']
        manifest_path = folder / 'manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['state'] = 'moving'
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        mesh.write_bytes(b'new model')
        PM.set_asset_opts(self.root, self.mesh, {'no_mips': True})

        listed = call('/api/trash', method='GET')['entries']
        self.assertEqual(listed[0]['state'], 'kept')
        self.assertFalse(sidecar.exists())
        self.assertEqual(mesh.read_bytes(), b'new model')
        self.assertEqual(PM.get_asset_opts(self.root, self.mesh), {'no_mips': True})

        newer = call('/api/delete_imported', {'game_rel': self.mesh})
        self.assertTrue(newer['ok'])
        restored = call('/api/restore_imported', {'entry': deleted['entry']})
        self.assertTrue(restored['ok'])
        self.assertEqual(mesh.read_bytes(), old_mesh)
        self.assertEqual(sidecar.read_bytes(), old_sidecar)

    def test_restore_recovers_surviving_files_from_older_kept_entries(self):
        mesh = self.seed(self.mesh, '.blend')
        sidecar = self.seed(self.mesh, '.mesh.json')
        old_mesh = mesh.read_bytes()
        deleted = T.remove(str(self.root), [self.mesh])
        folder = self.root / T.DIRECTORY / deleted['entry']
        manifest_path = folder / 'manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['state'] = 'kept'
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        # Older recovery can have moved some files back out without updating their manifest.
        original_sidecar = folder / 'files' / sidecar.relative_to(self.root)
        original_sidecar.unlink()

        listed = call('/api/trash', method='GET')['entries']
        self.assertEqual(listed[0]['assets'][0]['files'], 1)
        restored = call('/api/restore_imported', {'entry': deleted['entry']})
        self.assertTrue(restored['ok'])
        self.assertEqual(mesh.read_bytes(), old_mesh)

    def test_discard_requires_an_explicit_target(self):
        self.seed(self.tex)
        deleted = call('/api/delete_imported', {'game_rel': self.tex})

        bad = call('/api/trash/discard', {})
        self.assertFalse(bad['ok'])
        self.assertEqual([item['entry'] for item in call('/api/trash', method='GET')['entries']],
                         [deleted['entry']])

    def test_discard_preserves_unrecognised_folders(self):
        entry = 'a' * 32
        folder = self.root / T.DIRECTORY / entry
        folder.mkdir(parents=True)
        record = folder / 'file.txt'
        record.write_text('saved data', encoding='utf-8')

        bad = call('/api/trash/discard', {'entry': entry})
        self.assertFalse(bad['ok'])
        self.assertEqual(record.read_text(encoding='utf-8'), 'saved data')

    def test_http_list_and_discard_trash_entries(self):
        self.seed(self.tex)
        first = call('/api/delete_imported', {'game_rels': [self.tex]})
        self.seed(self.mat, '.json')
        second = call('/api/delete_imported', {'game_rels': [self.mat]})
        listed = call('/api/trash', method='GET')
        self.assertTrue(listed['ok'])
        self.assertEqual(len(listed['entries']), 2)
        self.assertEqual({e['entry'] for e in listed['entries']}, {first['entry'], second['entry']})
        self.assertEqual(listed['entries'][0]['assets'][0]['name'], 'MI_Test')
        removed_one = call('/api/trash/discard', {'entry': first['entry']})
        self.assertTrue(removed_one['ok']); self.assertEqual(removed_one['removed'], 1)
        remaining = call('/api/trash', method='GET')['entries']
        self.assertEqual([e['entry'] for e in remaining], [second['entry']])
        emptied = call('/api/trash/discard', {'all': True})
        self.assertTrue(emptied['ok']); self.assertEqual(emptied['removed'], 1)
        self.assertEqual(call('/api/trash', method='GET')['entries'], [])
        invalid = call('/api/trash/discard', {'entry': '../escape'})
        self.assertFalse(invalid['ok'])


if __name__ == '__main__': unittest.main()
