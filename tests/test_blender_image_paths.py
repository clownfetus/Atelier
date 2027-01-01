# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run the geometry export with a stand-in for Blender's data and operators."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'atelier' / 'blender'


class BlenderImagePaths(unittest.TestCase):
    def test_export_uses_only_the_selected_geometry_destination(self):
        with TemporaryDirectory() as scratch:
            outside = Path(scratch, 'existing.png')
            outside.write_bytes(b'keep')
            image = SimpleNamespace(is_dirty=True, filepath=str(outside), name='Paint',
                                    save=lambda: outside.write_bytes(b'changed'))
            api = MagicMock()
            mesh = MagicMock(type='MESH', mode='OBJECT')
            arm = MagicMock(type='ARMATURE')
            mesh.data.shape_keys = None
            mesh.data.vertices = range(3)
            mesh.data.polygons = [SimpleNamespace(material_index=0)]
            mesh.data.materials = [SimpleNamespace(name='Skin')]
            api.data.images = [image]
            api.data.objects.__iter__.return_value = [mesh, arm]
            api.data.objects.get.side_effect = {'SkeletalMesh': mesh, 'Armature': arm}.get
            with (patch.dict(sys.modules, bpy=api), patch.object(sys, 'path', list(sys.path)),
                  patch.object(sys, 'argv', ['blender', '--', 'candidate.blend', 'geometry.glb']),
                  redirect_stdout(StringIO())):
                runpy.run_path(str(SCRIPTS / 'blend_to_glb.py'))
            self.assertEqual(outside.read_bytes(), b'keep')
            self.assertFalse(api.ops.wm.open_mainfile.call_args.kwargs['use_scripts'])
            export = api.ops.export_scene.gltf.call_args.kwargs
            self.assertEqual((export['filepath'], export['export_image_format']), ('geometry.glb', 'NONE'))

    def test_replacement_drops_imported_images_but_keeps_template_images(self):
        class Images(list):
            def remove(self, image, *, do_unlink):
                if do_unlink:
                    super().remove(image)

        template = object()
        imported = [object(), object()]
        data = MagicMock()
        data.images = Images([template, *imported])
        geometry = runpy.run_path(str(SCRIPTS / 'import_geometry.py'))
        geometry['discard_source_images'](data, {template})
        self.assertEqual(data.images, [template])
        data.orphans_purge.assert_called_once_with(do_recursive=True)


if __name__ == '__main__':
    unittest.main()
