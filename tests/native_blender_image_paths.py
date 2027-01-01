# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Use Blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python on this file."""
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory

import bpy

SCRIPTS = Path(__file__).resolve().parents[1] / "atelier/blender"


def fixture(path, name, target):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.object.armature_add()
    armature = bpy.context.object
    armature.name = "Armature"
    bpy.ops.mesh.primitive_cube_add()
    mesh = bpy.context.object
    mesh.name = "SkeletalMesh"
    weights = mesh.vertex_groups.new(name=armature.data.bones[0].name)
    weights.add(list(range(len(mesh.data.vertices))), 1.0, 'REPLACE')
    material = bpy.data.materials.new('Surface')
    if bpy.app.version < (5, 0, 0):
        material.use_nodes = True
    mesh.data.materials.append(material)
    image = bpy.data.images.new(name, width=4, height=4)
    image.filepath_raw = str(target)
    image.file_format = 'PNG'
    image.save()
    image.pack()
    target.unlink()
    material.node_tree.nodes.new('ShaderNodeTexImage').image = image
    bpy.ops.wm.save_as_mainfile(filepath=str(path))


def run(script, *args):
    sys.argv = ["blender", "--", *map(str, args)]
    runpy.run_path(str(SCRIPTS / script))


with TemporaryDirectory(prefix="atelier-blender-images-") as scratch:
    root = Path(scratch)
    project = root / "project"
    project.mkdir()
    template, donor = project / "template.blend", root / "donor.blend"
    candidate, output = project / "candidate.blend", project / "mesh.glb"
    outside, paint = root / "existing.png", project / "paint.png"
    fixture(template, "Project paint", paint)
    fixture(donor, "Donor image", outside)
    outside.write_bytes(b"unchanged")
    run("replacement_to_blend.py", template, donor, candidate, project / "receipt.json")
    bpy.ops.wm.open_mainfile(filepath=str(candidate), load_ui=False, use_scripts=False)
    assert "Project paint" in bpy.data.images and "Donor image" not in bpy.data.images
    run("blend_to_glb.py", candidate, output)
    assert output.read_bytes()[:4] == b"glTF"
    assert outside.read_bytes() == b"unchanged" and not paint.exists()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    print("PASS Blender replacement retains template paint and exports geometry without writing images")
