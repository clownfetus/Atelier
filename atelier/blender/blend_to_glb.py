"""Headless Blender: export the user's edited .blend back to .glb, optionally decimated.

A decimate ratio < 1 is used to generate the lower LODs from the same edited mesh, so the
user only ever edits LOD0. The Decimate modifier is applied explicitly here rather than
via the exporter's export_apply, because export_apply also evaluates the Armature modifier
and that interferes with exporting clean skinning data.

    blender --background --python blend_to_glb.py -- <in.blend> <out.glb> [ratio]
"""
import json
import os
import sys

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
ratio = float(argv[2]) if len(argv) > 2 else 1.0
detail_options=json.loads(argv[3]) if len(argv)>3 and argv[3].startswith('{') else {}

bpy.ops.wm.open_mainfile(filepath=src)

sys.path.insert(0, os.path.dirname(__file__))
from import_geometry import authored_lods

donors = authored_lods(bpy.data.objects)
level = detail_options.get('source_lod')
if level is not None and (type(level) is not int or level not in donors):
    raise ValueError(f'There is no authored mesh for detail level {level}.')
obj = donors[level] if level is not None else bpy.data.objects.get('SkeletalMesh')
if obj is None:
    raise SystemExit("no 'SkeletalMesh' object in the .blend -- do not rename it")
arm = bpy.data.objects.get('Armature')
if arm is None:
    raise SystemExit("no 'Armature' object in the .blend -- do not delete it; it is hidden, not unused")
for o in list(bpy.data.objects):
    if o not in (arm, obj):
        bpy.data.objects.remove(o, do_unlink=True)

print('ATELIER_AUTHORED_LODS '+json.dumps(sorted(donors)))
if level is None:
    print('ATELIER_IMPORT_OPTIONS '+obj.get('atelier_import_options','{}'))

obj.hide_viewport = obj.hide_render = obj.hide_select = False
obj.hide_set(False)
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
if obj.mode != "OBJECT":
    bpy.ops.object.mode_set(mode="OBJECT")

before = (len(obj.data.vertices), len(obj.data.polygons))
if obj.data.shape_keys:
    # This export is base geometry. The cooker remaps the game's original morph
    # buffers after topology changes; Blender cannot apply Decimate to shape keys.
    basis=obj.data.shape_keys.reference_key
    for vertex in obj.data.vertices:vertex.co=basis.data[vertex.index].co
    obj.shape_key_clear()
# Reduce each material separately so thin hair/eye sections retain geometry.
bpy.ops.object.select_all(action='DESELECT');obj.select_set(True)
bpy.ops.object.mode_set(mode='EDIT');bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.separate(type='MATERIAL');bpy.ops.object.mode_set(mode='OBJECT')
parts=[part for part in bpy.data.objects if part.type=='MESH']
for part in parts:
    used={part.data.materials[face.material_index].name for face in part.data.polygons if face.material_index < len(part.data.materials) and part.data.materials[face.material_index]}
    part_ratio=min((detail_options.get('section_ratios',{}).get(name,ratio) for name in used),default=ratio)
    if part_ratio>=1:continue
    original_data=part.data.copy();bpy.context.view_layer.objects.active=part
    mod=part.modifiers.new(name='AtelierLOD',type='DECIMATE');mod.decimate_type='COLLAPSE'
    mod.ratio=max(part_ratio,min(1,4/max(1,len(part.data.polygons))));mod.use_collapse_triangulate=True
    bpy.ops.object.modifier_apply(modifier=mod.name)
    if not part.data.polygons:
        failed=part.data;part.data=original_data;bpy.data.meshes.remove(failed)
        print('LOD_RETAINED '+','.join(sorted(used)))
    else:bpy.data.meshes.remove(original_data)
after=(sum(len(part.data.vertices) for part in parts),sum(len(part.data.polygons) for part in parts))
print(f"DECIMATE ratio={ratio} verts {before[0]}->{after[0]} polys {before[1]}->{after[1]}")

# Re-bind the armature that glb_to_blend.py unbound for editing. The glTF exporter decides
# what to write as a skin from the mesh's ARMATURE modifier, so without this the export
# silently omits JOINTS/WEIGHTS and every vertex would come back unweighted. Added AFTER
# the decimate is applied so the modifier stack order stays clean.
arm.hide_viewport = False
arm.hide_render = False
arm.hide_select = False
for part in parts:
    if not any(m.type=='ARMATURE' for m in part.modifiers):
        mod=part.modifiers.new(name='Armature',type='ARMATURE');mod.object=arm
    if part.parent is None:part.parent=arm
print('REBOUND armature for export')

# Flush any still-modified image to disk before the mod is built, since the project PNGs these
# point at are the exact files the builder injects.
#
# This CANNOT rescue an unsaved texture-paint session, and it is worth being precise about why:
# Blender does not store edits to LINKED images inside the .blend. Painting without saving the
# image and then saving the .blend loses the paint on the next open -- verified: the datablock
# reports is_dirty=False and the original pixels come back. Since this script always opens the
# file fresh, a dirty linked image can never reach it. The loop therefore only ever catches
# PACKED or generated images, where the pixels do live in the .blend. Users must save painted
# images themselves (Image > Save, or Alt+S); that is Blender's rule, not this pipeline's.
for img in bpy.data.images:
    if img.is_dirty and img.filepath and 'preview' not in argv[3:]:
        try:
            img.save()
            print("SAVED_IMG " + bpy.path.abspath(img.filepath))
        except Exception as e:
            print(f"WARN could not save image {img.name}: {e}")

# Report surviving materials so the caller can fail loudly if decimation wiped a section
# out entirely, rather than discovering it as a confusing "material not found" later.
used = sorted({part.data.materials[p.material_index].name
               for part in parts for p in part.data.polygons
               if part.data.materials and part.data.materials[p.material_index]})
print("MATERIALS " + "|".join(used))

# Split by material before export -- Blender's glTF exporter (verified on 5.2 LTS) only writes
# real COLOR_0 data for the FIRST primitive of a mesh with multiple materials; every other
# primitive comes out uniformly (1,1,1,1) even though the source Color Attribute holds real
# per-vertex data for all of them (checked directly against the .blend: every material's
# average differed from white and matched the vanilla mask values before this split; only
# material index 0 survived export). MR reads vertex colour as mask data (mostly (0,0,0) --
# see docs/BLENDER.md S3.14), which several materials use to drive things like an outline, so this
# silently shipped a wrong mask -- reading as "full on" -- for every section except the first,
# invisible until someone actually edited a non-first material and looked closely at it.
# Separating into one single-material object per material sidesteps the bug entirely (each
# becomes its own single-primitive mesh); `mesh.separate` carries the Armature modifier and
# vertex groups to every part, so skinning is unaffected -- verified against the combined
# export (same joint count, same WEIGHTS_0/1 presence). export_scene.gltf's use_selection=False
# then exports the whole scene as before: just the split parts + the Armature, since nothing
# else survives the KEEP-list cleanup at the top of this file and glb_to_blend.py.
# Already separated before decimation, preserving colours and section budgets.

bpy.ops.export_scene.gltf(
    filepath=dst, export_format="GLB", use_selection=False, export_apply=False,
    export_yup=True, export_texcoords=True, export_normals=True, export_tangents=True, export_attributes=True,
    export_vertex_color="ACTIVE", export_all_vertex_colors=True,
    export_skins=True,
    # The cooked mesh stores up to 8 influences. Blender defaults to 4 and only warns that
    # it keeps "the 4 with highest weight", which would quietly degrade skinning at
    # shoulders and hips before the data ever reached the rebuilder.
    export_all_influences=True, export_influence_nb=8,
    # Materials are exported for their NAMES ONLY -- glb_to_sections matches primitives to cooked
    # sections by material name. The image data must NOT come along: it is already staged as
    # project PNGs the builder injects directly, and embedding it would bloat every per-LOD glb
    # with textures the rebuilder discards.
    export_morph=False, export_materials="EXPORT", export_image_format="NONE",
)
print("GLB_OK", dst)
