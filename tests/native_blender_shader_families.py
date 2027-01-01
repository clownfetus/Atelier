# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise shared shader groups and editable per-material inputs in Blender.

Usage: blender --background --factory-startup --python-exit-code 1 \
    --python tests/native_blender_shader_families.py -- ROOT
"""
from pathlib import Path
import sys
import tempfile

import bpy


root = Path(sys.argv[sys.argv.index('--') + 1])
sys.path.insert(0, str(root / 'atelier/blender'))
from material_nodes import wire_material


def png(directory, name, colour_at=lambda _x, _y: (.2, .4, .6, .8), size=8):
    image = bpy.data.images.new(name, size, size, alpha=True)
    image.pixels = [channel for y in range(size) for x in range(size)
                    for channel in colour_at((x + .5) / size, (y + .5) / size)]
    path = directory / (name + '.png')
    image.filepath_raw = str(path)
    image.file_format = 'PNG'
    image.save()
    bpy.data.images.remove(image)
    return str(path)


def wire(name, master, maps, scalars=None, colors=None, **options):
    material = bpy.data.materials.new(name)
    surface = {'parent': master, 'blend_mode': options.pop('blend_mode', 'BLEND_Opaque')}
    result = wire_material(material, {
        'mi': name, 'surface': surface, 'maps': maps,
        'colors': [{'name': key, 'rgba': value} for key, value in (colors or {}).items()],
        'scalars': [{'name': key, 'value': value} for key, value in (scalars or {}).items()],
        **options,
    })
    return material, result


def image(material, param):
    return next(node for node in material.node_tree.nodes if node.type == 'TEX_IMAGE' and node.label == param)


def wrapper(material):
    output = next(node for node in material.node_tree.nodes if node.type == 'OUTPUT_MATERIAL')
    return output.inputs['Surface'].links[0].from_node


def surface_node(material):
    return next(node for node in wrapper(material).node_tree.nodes if node.type == 'BSDF_PRINCIPLED')


with tempfile.TemporaryDirectory(prefix='atelier-shader-families-') as temporary:
    maps_path = Path(temporary)

    def texture(param, role, file=None, uv=0):
        return {'param': param, 'role': role, 'path': png(maps_path, file or param), 'uv': uv}

    eye_maps = [texture('ScleraBaseColor', 'sclera'), texture('IrisBaseColor', 'iris'),
                texture('IrisHeight', 'iris_height'), texture('IrisBaseAO', 'iris_ao'),
                texture('Unmapped', None)]
    other_maps = [*eye_maps[:1], texture('IrisBaseColor', 'iris', 'OtherIris'), *eye_maps[2:]]
    eyes, result = wire('Fixture Eyes', 'M_Common_Eye', eye_maps,
                        {'IrisUVRadius': .12, 'PupilScale': .8, 'ScleraScale': 1.2, 'IrisRoughness': .4})
    other, _ = wire('Other Eyes', 'M_Common_Eye', other_maps, {'PupilScale': 1.2})
    sclera = image(eyes, 'ScleraBaseColor').inputs['Vector'].links[0]
    iris = image(eyes, 'IrisBaseColor').inputs['Vector'].links[0]
    other_iris = image(other, 'IrisBaseColor').inputs['Vector'].links[0]
    assert sclera.from_socket.name == 'Sclera UV' and iris.from_socket.name == 'Iris UV'
    assert iris.from_node.node_tree == other_iris.from_node.node_tree
    assert iris.from_node != other_iris.from_node
    iris.from_node.inputs['Pupil Scale'].default_value = .5
    assert abs(other_iris.from_node.inputs['Pupil Scale'].default_value - 1.2) < 1e-6
    assert image(eyes, 'IrisBaseColor').image != image(other, 'IrisBaseColor').image
    for param in ('IrisHeight', 'IrisBaseAO'):
        assert image(eyes, param).inputs['Vector'].links[0].from_socket == iris.from_socket
    assert wrapper(eyes).inputs['Iris Coverage'].is_linked
    assert wrapper(eyes).inputs['Texture · Unmapped'].is_linked
    assert result['auxiliary'] == ['Unmapped'] and result['shader_textures'] == 4

    overlay, _ = wire('Fixture Eye highlight', 'M_SimpleGlass_EyesHighLight', [texture('HighlightMask', 'highlight')],
                      {'TileX': 2, 'TileY': .5, 'RotateAngle': 90, 'Opacity_HighLight': .2},
                      blend_mode='BLEND_Translucent', hidden=True)
    uv = image(overlay, 'HighlightMask').inputs['Vector'].links[0].from_node
    assert uv.inputs['Tile X'].default_value == 2
    assert wrapper(overlay).inputs['Alpha'].default_value == 0
    assert surface_node(overlay).inputs['Alpha'].is_linked

    hair_maps = [texture('BaseColor', 'basecolor'), texture('ShadowColor(UV1)', 'ao', uv=1),
                 texture('AnisotropyBrightness', 'anisotropy', uv=1), texture('SpecularShift', 'anisotropy_rotation')]
    hair, result = wire('Fixture Hair', 'M_Common_Hair', hair_maps,
                        {'Anisotropy Direction': .2, 'SpecularShiftPower': .6, 'ExtraSpecularShift': .1},
                        {'Tangent': [1, 0, 0, 1]})
    assert image(hair, 'ShadowColor(UV1)').inputs['Vector'].links[0].from_node.uv_map == 'UVMap.001'
    assert surface_node(hair).inputs['Tangent'].is_linked
    assert surface_node(hair).inputs['Anisotropic Rotation'].is_linked and result['shader_textures'] == 4

    tint = [.2, .3, .8, 1]
    glass, _ = wire('Fixture Glass', 'M_Common_Glass', [], {'GlassOpacity': .25, 'GlassThickness': .5},
                    {'BaseColorTint': tint}, blend_mode='BLEND_Translucent')
    other_glass, _ = wire('Other Glass', 'M_Common_Glass', [], {'GlassOpacity': .8},
                          {'BaseColorTint': tint}, blend_mode='BLEND_Translucent', hidden=True)
    optical = surface_node(glass).inputs['Transmission Weight'].links[0].from_node
    assert optical.node_tree == surface_node(other_glass).inputs['Transmission Weight'].links[0].from_node.node_tree
    assert any(node.type == 'LAYER_WEIGHT' for node in optical.node_tree.nodes)
    assert wrapper(glass).inputs['Alpha'].default_value == 1 and wrapper(other_glass).inputs['Alpha'].default_value == 0
    assert abs(wrapper(glass).inputs['Value · GlassOpacity'].default_value - .25) < 1e-6

    # Render the base-colour output as emission to isolate the UV remapping from
    # lighting. The ring is too far out in the source texture for unscaled UVs.
    def iris_pixel(u, v):
        distance = ((u - .5) ** 2 + (v - .5) ** 2) ** .5
        return (0, 1, 0, 1) if .18 < distance < .4 else (0, 0, 0, 1)

    iris_path = png(maps_path, 'Render iris', iris_pixel, 64)
    sclera_path = png(maps_path, 'Render sclera', lambda _x, _y: (1, 1, 1, 1))
    render_mat, _ = wire('Eye render check', 'M_Common_Eye', [
        {'param': 'ScleraBaseColor', 'role': 'sclera', 'path': sclera_path},
        {'param': 'IrisBaseColor', 'role': 'iris', 'path': iris_path},
    ], {'IrisUVRadius': .12})
    surface = surface_node(render_mat)
    shader = wrapper(render_mat)
    graph = shader.node_tree
    graph.interface.new_socket(name='Base Colour', in_out='OUTPUT', socket_type='NodeSocketColor')
    graph_output = next(node for node in graph.nodes if node.type == 'GROUP_OUTPUT')
    graph.links.new(surface.inputs['Base Color'].links[0].from_socket, graph_output.inputs['Base Colour'])
    tree = render_mat.node_tree
    emission = tree.nodes.new('ShaderNodeEmission')
    tree.links.new(shader.outputs['Base Colour'], emission.inputs['Color'])
    output = next(node for node in tree.nodes if node.type == 'OUTPUT_MATERIAL')
    tree.links.new(emission.outputs[0], output.inputs['Surface'])

    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    bpy.ops.mesh.primitive_plane_add(size=2)
    bpy.context.object.data.materials.append(render_mat)
    bpy.ops.object.camera_add(location=(0, 0, 3))
    scene = bpy.context.scene
    scene.camera = bpy.context.object
    scene.camera.data.type = 'ORTHO'
    scene.camera.data.ortho_scale = 2
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 4
    scene.cycles.use_denoising = False
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = 4
    scene.render.resolution_x = scene.render.resolution_y = 64
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = 'Standard'
    scene.render.filepath = str(maps_path / 'appearance.png')
    eye_uv = image(render_mat, 'IrisBaseColor').inputs['Vector'].links[0].from_node.node_tree.name
    bpy.ops.file.pack_all()
    scene_path = str(maps_path / 'shader-families.blend')
    bpy.ops.wm.save_as_mainfile(filepath=scene_path)
    bpy.ops.wm.open_mainfile(filepath=scene_path)
    render_mat = bpy.data.materials['Eye render check']
    assert image(render_mat, 'IrisBaseColor').image.packed_file is not None
    assert image(render_mat, 'IrisBaseColor').inputs['Vector'].links[0].from_node.node_tree.name == eye_uv
    bpy.ops.render.render(write_still=True)
    rendered = bpy.data.images.load(bpy.context.scene.render.filepath)

    def pixel(x, y):
        offset = (y * 64 + x) * 4
        return tuple(rendered.pixels[offset:offset + 3])

    pupil, iris_ring, sclera = pixel(32, 32), pixel(36, 32), pixel(47, 32)
    assert max(pupil) < .15 and min(sclera) > .8, (pupil, sclera)
    assert iris_ring[1] > .7 and max(iris_ring[0], iris_ring[2]) < .15, iris_ring

print('ATELIER_SHADER_FAMILIES_NATIVE_OK')
