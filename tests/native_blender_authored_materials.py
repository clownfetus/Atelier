# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Native tests for cooked material switches, layers, and authored Fresnel controls."""
from pathlib import Path
import sys
import tempfile

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'atelier/blender'))
from material_nodes import wire_material


def wire(name, **record):
    material = bpy.data.materials.new(name)
    report = wire_material(material, record)
    group = next(node.node_tree for node in material.node_tree.nodes if node.type == 'GROUP')
    surface = next(node for node in group.nodes if node.type == 'BSDF_PRINCIPLED')
    return material, report, group, surface


def input_reaches(socket, label, visited=None):
    visited = set() if visited is None else visited
    for link in socket.links:
        source = link.from_socket
        if source.name == label and source.node.type == 'GROUP_INPUT':
            return True
        if source in visited:
            continue
        visited.add(source)
        if any(input_reaches(value, label, visited) for value in source.node.inputs):
            return True
    return False


with tempfile.TemporaryDirectory(prefix='atelier-authored-materials-') as directory:
    png = Path(directory) / 'fixture.png'
    image = bpy.data.images.new('Material fixture', 8, 8, alpha=True)
    image.pixels = [.3, .6, .8, 1 / 7] * 64
    image.filepath_raw = str(png)
    image.file_format = 'PNG'
    image.save()

    def texture(param, role=None):
        return {'param': param, 'role': role, 'path': str(png)}

    maps = [texture('Diffuse', 'basecolor'), texture('Diffuse_Texture_2'), texture('MaskTexture_2'),
            texture('Diffuse_Texture_3'), texture('MaskTexture_3')]
    _, active, _, surface = wire('Two authored layers', maps=maps, switches={'Use 2 Layers': True})
    assert input_reaches(surface.inputs['Base Color'], 'Texture · Diffuse_Texture_2')
    assert input_reaches(surface.inputs['Base Color'], 'Texture · MaskTexture_2')
    assert not input_reaches(surface.inputs['Base Color'], 'Texture · Diffuse_Texture_3')
    assert 'Diffuse_Texture_2' not in active['auxiliary'] and 'Diffuse_Texture_3' in active['auxiliary']
    _, inactive, _, surface = wire('Disabled layers', maps=maps, switches={'Use 2 Layers': False})
    assert not input_reaches(surface.inputs['Base Color'], 'Texture · Diffuse_Texture_2')
    assert 'Diffuse_Texture_2' in inactive['auxiliary']

    dye = {'maps': [texture('BaseColor', 'basecolor'), texture('DyeingTexture', 'dye')],
           'colors': [{'name': 'Region 1 - ' + key, 'rgba': colour} for key, colour in (
               ('ColorA', (1, 0, 0, 1)), ('ColorGChannel', (0, 1, 0, 1)), ('ColorBChannel', (0, 0, 1, 1)),
           )], 'scalars': [{'name': 'UseDyeingGBChannel', 'value': 0.0}]}
    _, _, _, surface = wire('ID mask enabled', **dye, switches={'UseDyeing': True})
    assert input_reaches(surface.inputs['Base Color'], 'Texture · DyeingTexture · Alpha')
    assert input_reaches(surface.inputs['Base Color'], 'Value · UseDyeingGBChannel')
    _, inactive, _, surface = wire('ID mask disabled', **dye, switches={'UseDyeing': False})
    assert not input_reaches(surface.inputs['Base Color'], 'Texture · DyeingTexture · Alpha')
    assert 'DyeingTexture' in inactive['auxiliary']

    rim = {'colors': [{'name': 'BackRimColor', 'rgba': (.1, .3, .2, 0)}],
           'scalars': [{'name': 'BackFresnelPower', 'value': 3}, {'name': 'BackRimRange', 'value': .8}],
           'surface': {'parent': 'M_Common_Body'}}
    _, _, _, surface = wire('Authored rim', **rim)
    for control in ('Colour · BackRimColor', 'Value · BackFresnelPower', 'Value · BackRimRange'):
        assert input_reaches(surface.inputs['Emission Color'], control)

    settings = {'maps': [texture('Emissive', 'emissive')],
                'scalars': [{'name': 'EmissiveFresnelPower', 'value': 2}]}
    _, _, _, surface = wire('Emissive falloff', **settings, switches={'UseEmissiveFresnel': True})
    assert input_reaches(surface.inputs['Emission Color'], 'Value · EmissiveFresnelPower')
    _, _, _, surface = wire('Emissive falloff disabled', **settings, switches={'UseEmissiveFresnel': False})
    assert not input_reaches(surface.inputs['Emission Color'], 'Value · EmissiveFresnelPower')

print('ATELIER_AUTHORED_MATERIALS_NATIVE_OK', bpy.app.version_string)
