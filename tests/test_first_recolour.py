# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Tutorial progress is tied to the current project's saved recipes and actual builds."""
import atexit
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory()
os.environ['ATELIER_DATA_DIR'] = _data.name
atexit.register(_data.cleanup)

from atelier import config, first_recolour as guide, project_meta
from atelier.handlers import texture_recolour

BODY = 'Characters/Common/Textures/T_Common_Body_D_1036'
HEAD = 'Characters/1036/1036001/Texture/T_1036001_Head_D'
DETAIL = 'Characters/Common/Textures/T_Common_Equip_02_D_1036_502'
EQUIP = 'Characters/Common/Textures/T_Common_Equip_D_1036'
MESH = 'Characters/1036/1036001/Meshes/SK_1036_1036001'


def installed():
    slots = [dict(kind='body', mesh=MESH, slotIndex=i, slot='MI_1036001_'+part,
                  material='Characters/1036/1036001/Materials/MI_1036001_'+part, textures={'BaseColor':path})
             for i,(part,path) in enumerate([('Body',BODY),('Head',HEAD),('Equip_02',DETAIL),('Equip',EQUIP)],1)]
    return dict(slots=slots)


class Tutorial(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = self.folder.name
        self.enterContext(config.project_context(self.root))
        self.fixture = installed()
        self.enterContext(patch.object(guide.costume_textures,'find',return_value=self.fixture))

    def save(self, path, content=b'colour'):
        file = Path(config.project_base(path)+'.png')
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(content)
        project_meta.set_recolour(self.root,path,dict(stamp=texture_recolour.stamp(file)))
        return file

    def test_resume_uses_exact_files_and_inclusion(self):
        self.save('Elsewhere/T_Common_Body_D_1036')
        self.save(HEAD)
        self.save(DETAIL)
        self.save(EQUIP)
        project_meta.set_deselected(self.root,[EQUIP])
        [body, head, equip, detail] = guide.checklist()['steps']
        self.assertFalse(body['saved'])
        self.assertTrue(head['saved'] and head['included'])
        self.assertTrue(equip['saved'] and not equip['included'])
        self.assertEqual(detail['binding']['gameRel'],DETAIL)
        self.assertEqual(guide.checklist()['steps'], [body, head, equip, detail])
        with tempfile.TemporaryDirectory() as other, config.project_context(other):
            self.assertFalse(any(s['saved'] for s in guide.checklist()['steps']))

    def test_failed_skipped_or_cancelled_build_never_counts(self):
        self.save(BODY)
        guide.checklist()
        result = dict(ok=True, pak_path='demo.pak', applied_paths=[BODY])
        for changes in (dict(ok=False), dict(cancelled=True), dict(applied_paths=[HEAD]), dict(pak_path=None)):
            guide.with_receipt(lambda _: {**result,**changes},{})
            self.assertFalse(guide.checklist()['steps'][0]['exported'])
        guide.with_receipt(lambda _:result,{})
        self.assertTrue(guide.checklist()['steps'][0]['exported'])
        self.save(BODY,b'another bake')
        self.assertFalse(guide.checklist()['steps'][0]['exported'])

    def test_when_changed_during_build_do_not_credit_the_new_version(self):
        self.save(BODY)
        guide.checklist()
        def change(_):
            self.save(BODY,b'newer')
            return dict(ok=True,pak_path='ok.pak',applied_paths=[BODY])
        guide.with_receipt(change,{})
        self.assertFalse(guide.checklist()['steps'][0]['exported'])

    def test_file_without_a_current_recolour_is_not_a_completed_step(self):
        file = self.save(HEAD)
        file.write_bytes(b'an external edit')
        self.assertFalse(guide.checklist()['steps'][1]['saved'])
        self.assertFalse(guide.versions(self.root))

    def test_ambiguous_slot_stays_unavailable_and_stop_preserves_work(self):
        self.fixture['slots'].append(dict(self.fixture['slots'][0],slotIndex=9))
        file = self.save(HEAD)
        self.assertIsNone(guide.checklist()['steps'][0]['binding'])
        self.assertFalse(guide.checklist(False)['active'])
        self.assertNotIn(guide.KEY,project_meta.load(self.root))
        self.assertTrue(file.exists())
        self.assertTrue(project_meta.get_recolour(self.root, HEAD))


if __name__ == '__main__':
    unittest.main()
