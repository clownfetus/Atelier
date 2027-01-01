# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Saved Model Viewer looks are local references, separate from project assets."""
import atexit
import base64
from copy import deepcopy
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory()
atexit.register(data.cleanup)
os.environ['ATELIER_DATA_DIR'] = data.name
from atelier import config, view_references as refs
from atelier.web import routes
atexit.register(routes.shutdown, 5)


def look():
    image = io.BytesIO()
    Image.new('RGBA',(16,9),(244,147,20,240)).save(image,'PNG')
    mesh = 'Characters/1029/1029001/Meshes/SK_Fixture'
    return dict(name='First fitting',mesh=mesh,form='gameplay',
        image='data:image/png;base64,'+base64.b64encode(image.getvalue()).decode(),
        state=dict(geometry='a'*64, recipe='f'*64, camera=dict(target=[0,0,0],position=[0,5,1],up=[0,1,0],zoom=1),
            pose=dict(clip='',time=0), lighting='studio', backdrop='gradient', parts=[dict(mesh=mesh,visible=True)],
            materials=[dict(name='MI_Trim',colors=[dict(name='Base',rgba=[2,.1,.6,.8])],scalars=[])]))


class References(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=routes.PROJECTS_ROOT)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.body = look()
        self.args = (self.root, self.body['mesh'], 'gameplay')

    def test_list_restore_and_delete_are_scoped_to_the_correct_project_mesh_and_form(self):
        identity = refs.save(self.root,self.body)['id']
        self.assertEqual(refs.list_saved(*self.args)['looks'][0]['id'],identity)
        result = refs.read(*self.args,identity)
        self.assertEqual(result['state'],self.body['state'])
        with Image.open(io.BytesIO(base64.b64decode(result['image'].split(',')[1]))) as image:
            self.assertEqual(image.getpixel((0,0)), (244,147,20,240))
        for other in [(self.root,'Characters/Other','gameplay'), (self.root,self.body['mesh'],'lobby-1'),
                      (self.root/'Other', self.body['mesh'], 'gameplay')]:
            self.assertEqual(refs.list_saved(*other)['looks'], [])
            with self.assertRaises(ValueError):
                refs.read(*other, identity)
        with self.assertRaises(ValueError):
            refs.save(self.root,dict(self.body,name=' FIRST FITTING '))
        refs.delete(self.root,dict(self.body,id=identity))
        self.assertEqual(refs.list_saved(*self.args)['looks'],[])

    def test_reference_does_not_become_a_tray_edit_or_ship_in_a_project_zip(self):
        refs.save(self.root,self.body)
        with config.project_context(str(self.root)):
            self.assertEqual(routes.all_imported(), [])
        marker = self.root/'.atelier'/'project.json'
        marker.write_text('{"name":"Test"}')
        with zipfile.ZipFile(routes._build_project_zip_reserved([self.root.name])) as archive:
            self.assertIn('.atelier/project.json', archive.namelist())
            self.assertFalse(any(refs.FOLDER in p for p in archive.namelist()))

    def test_reserved_folders_keep_their_zip_privacy_on_case_insensitive_volumes(self):
        from atelier import project_meta, project_trash
        # Use the stored spelling returned by the filesystem. On case-sensitive
        # hosts these reserved directories must retain their canonical names.
        def folder(parent, name):
            alternate = parent / name.upper()
            alternate.mkdir()
            path = parent / name
            if not path.is_dir():
                alternate.rename(path)
            return path

        meta = folder(self.root, '.atelier')
        folder(meta, refs.FOLDER)
        identity = refs.save(self.root, self.body)['id']
        self.assertEqual(refs.read(*self.args, identity)['name'], self.body['name'])
        trash = folder(self.root, project_trash.DIRECTORY)
        (trash / 'removed.png').write_bytes(b'local trash')
        unused = folder(meta, 'artwork') / ('a' * 64)
        unused.mkdir()
        (unused / 'before.png').write_bytes(b'local artwork')
        store = folder(meta, 'custom_textures')
        current, undo = 'b' * 20 + '.png', 'c' * 20 + '.png'
        project_meta.set_asset_opts(str(self.root), 'Characters/MI_Demo',
                                    {'custom_textures': {'BaseColor': {'file': current}}})
        (store / current).write_bytes(b'live')
        (store / undo).write_bytes(b'private')
        (self.root / 'Content').mkdir()
        (self.root / 'Content' / 'before.png').write_bytes(b'ordinary edit')
        with zipfile.ZipFile(routes._build_project_zip([self.root.name])) as archive:
            files = {name.lower(): name for name in archive.namelist() if not name.endswith('/')}
            self.assertEqual(archive.read(files['.atelier/custom_textures/' + current]), b'live')
            self.assertEqual(archive.read(files['content/before.png']), b'ordinary edit')
            self.assertFalse(any(unused.name in p for p in archive.namelist()))
            self.assertEqual([p for p in files if refs.FOLDER in p or p.startswith('.atelier-trash/')
                              or p.startswith('.atelier/artwork/') or p.endswith(undo)], [])
        self.assertEqual(refs.read(*self.args, identity)['name'], self.body['name'])
        self.assertEqual((store / undo).read_bytes(), b'private')

    def test_only_live_artwork_and_its_editable_base_enter_the_zip(self):
        import hashlib
        import json
        game_rel = 'Characters/T_Coat'
        target = Path(config.project_base(game_rel, str(self.root)) + '.png')
        target.parent.mkdir()
        target.write_bytes(b'current')
        digest = hashlib.sha256(game_rel.encode()).hexdigest()
        folder = self.root / '.atelier' / 'artwork' / digest
        folder.mkdir(parents=True)
        (folder.parent / 'undo.png').write_bytes(b'local restore')
        (folder / 'extra.png').write_bytes(b'discarded')
        (folder / 'before.png').write_bytes(b'original')
        layer = dict(game_rel=game_rel, before=hashlib.sha256(b'original').hexdigest(),
                     after=hashlib.sha256(b'current').hexdigest())
        (folder / 'layer.json').write_text(json.dumps(layer), encoding='utf-8')
        with zipfile.ZipFile(routes._build_project_zip([self.root.name])) as archive:
            files = [name for name in archive.namelist() if not name.endswith('/')]
            self.assertEqual(archive.read(game_rel + '.png'), b'current')
            self.assertCountEqual([name for name in files if name.startswith('.atelier/artwork/')],
                                  [f'.atelier/artwork/{digest}/{name}' for name in ('layer.json', 'before.png')])

    def test_private_image_store_cannot_pack_a_nested_undo_copy(self):
        nested = self.root / '.atelier' / 'custom_textures' / 'old'
        nested.mkdir(parents=True)
        (nested / 'unused.png').write_bytes(b'local undo')
        with zipfile.ZipFile(routes._build_project_zip([self.root.name])) as archive:
            self.assertFalse(any(name.endswith('unused.png') for name in archive.namelist()))

    def test_malformed_or_mismatched_records_and_invalid_images_are_rejected(self):
        for kwargs in [dict(form='../'),dict(mesh='../escape'),dict(image='data:image/png;base64,aQ=='),
                       dict(name=''),dict(state=None),dict(name='X\nY')]:
            with self.assertRaises(ValueError):
                refs.save(self.root, dict(self.body,**kwargs))
        body = deepcopy(self.body)
        body['state']['camera']['position'] = [0,float('nan'),0]
        with self.assertRaises(ValueError):
            refs.save(self.root,body)
        for identity in ['../project','',None,'0'*32]:
            with self.assertRaises(ValueError):
                refs.delete(self.root,dict(self.body,id=identity))
        self.assertFalse((self.root/'.atelier'/refs.FOLDER).exists())


if __name__ == '__main__':
    unittest.main()
