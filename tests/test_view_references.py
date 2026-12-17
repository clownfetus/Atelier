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
