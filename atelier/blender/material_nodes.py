# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Build inspectable Blender materials from Atelier's typed material manifest.

RivalsPorting's material-family/parameter mapping is the reference for the export
shape. These nodes are generated locally, with no addon or external shader-library
dependency. Every exported texture is linked to its named material-group input;
game-specific auxiliary inputs are explicitly recorded instead of disappearing.
The shared eye, hair and glass graphs adapt RivalsPorting's material-family
approach using Atelier's own nodes and the exported game parameters.
"""
import json
import math
import os
import re

import bpy

_images = {}


def load_image(path, colorspace):
    """Reuse an image by full path and colour space, including shared data maps.

    RivalsPorting caches imported textures rather than rebuilding each slot.
    A colour texture and a data texture must keep separate Blender datablocks.
    Validates cached StructRNA handles so persistent sessions (atelier_live_bridge)
    never hit ReferenceError after File -> New/Open or orphan purge.
    """
    key = (os.path.normcase(os.path.realpath(path)), colorspace)
    cached = _images.get(key)
    if cached is not None:
        try:
            name = getattr(cached, 'name', None)
            if name is None or not hasattr(bpy.data.images, '__contains__') or name in bpy.data.images:
                return cached
        except (ReferenceError, TypeError):
            pass
        _images.pop(key, None)
    image = bpy.data.images.load(path, check_existing=True)
    try:
        current_cs = image.colorspace_settings.name
    except (AttributeError, TypeError, ValueError):
        current_cs = None
    if image.users and current_cs is not None and current_cs != colorspace:
        image = image.copy()
    try:
        image.colorspace_settings.name = colorspace
    except (AttributeError, TypeError, ValueError):
        pass
    _images[key] = image
    return image


def _input(group, name, kind, default=None):
    socket=group.interface.new_socket(name=name,in_out='INPUT',socket_type=kind)
    if default is not None:socket.default_value=default
    return socket


def image_node(material,path,colorspace,x,y,label):
    image=load_image(path,colorspace)
    node=material.node_tree.nodes.new('ShaderNodeTexImage');node.image=image;node.label=label;node.location=(x,y)
    return node


def _set_input(tree, socket, value):
    if isinstance(value, bpy.types.NodeSocket):
        tree.links.new(value, socket)
    else:
        socket.default_value = value


class _ShaderGraph:
    def __init__(self, tree):
        self.tree = tree

    def node(self, kind, **fields):
        node = self.tree.nodes.new(kind)
        for name, value in fields.items():
            setattr(node, name, value)
        return node

    def set(self, socket, value):
        _set_input(self.tree, socket, value)

    def math(self, operation, *values):
        node = self.node('ShaderNodeMath', operation=operation)
        for index, value in enumerate(values):
            self.set(node.inputs[index], value)
        return node.outputs[0]

    def clamp(self, value, low=0.0, high=1.0):
        node = self.node('ShaderNodeClamp')
        self.set(node.inputs['Value'], value)
        self.set(node.inputs['Min'], low)
        self.set(node.inputs['Max'], high)
        return node.outputs[0]

    def vector(self, operation, a, b=None):
        node = self.node('ShaderNodeVectorMath', operation=operation)
        self.set(node.inputs[0], a)
        if b is not None:
            self.set(node.inputs['Scale'] if operation == 'SCALE' else node.inputs[1], b)
        return node.outputs['Value' if operation == 'LENGTH' else 'Vector']

    def xyz(self, x, y):
        node = self.node('ShaderNodeCombineXYZ')
        self.set(node.inputs['X'], x)
        self.set(node.inputs['Y'], y)
        return node.outputs[0]


_FLOAT, _VECTOR, _COLOUR = 'NodeSocketFloat', 'NodeSocketVector', 'NodeSocketColor'


def _shared_shader(tree, name, inputs, outputs, build):
    """Reuse graph topology in an open file without sharing material inputs."""
    key = 'Atelier · ' + name + ' v1'
    group = bpy.data.node_groups.get(key)
    if group is None or group.get('atelier_shader_graph') != key:
        group = next((item for item in bpy.data.node_groups
                      if item.get('atelier_shader_graph') == key), None)
    if group is None:
        group = bpy.data.node_groups.new(key, 'ShaderNodeTree')
        for socket, kind in inputs.items():
            _input(group, socket, kind)
        for socket, kind in outputs.items():
            group.interface.new_socket(name=socket, in_out='OUTPUT', socket_type=kind)
        source = group.nodes.new('NodeGroupInput')
        finish = group.nodes.new('NodeGroupOutput')
        for socket, result in build(_ShaderGraph(group), source.outputs).items():
            group.links.new(result, finish.inputs[socket])
        source.location = (-500, 100)
        finish.location = (620, 100)
        for index, node in enumerate(node for node in group.nodes if node not in (source, finish)):
            node.location = (-280 + index % 4 * 210, -(index // 4) * 175)
        group['atelier_shader_graph'] = key
    node = tree.nodes.new('ShaderNodeGroup')
    node.node_tree = group
    node.label = name
    return node


_EYE_UV_CONTROLS = {
    'Iris Radius': ('IrisUVRadius', .12),
    'Iris Border': ('IrisBorderWidth', 0.0),
    'Sclera Scale': ('ScleraScale', 1.0),
    'Pupil Scale': ('PupilScale', 1.0),
    'Pupil Shift X': ('PupilShiftX', 0.0),
    'Pupil Shift Y': ('PupilShiftY', 0.0),
}
_HIGHLIGHT_UV_CONTROLS = {
    'Tile X': ('TileX', 1.0), 'Tile Y': ('TileY', 1.0), 'Rotation': ('RotateAngle', 0.0),
}


def _eye_uv(graph, inputs):
    # Match Atelier's eye preview: fit the whole iris image inside the authored
    # circle. Sampling it with globe UVs would read only its dark central pupil.
    centre = (.5, .5, 0.0)
    uv = graph.vector('SUBTRACT', inputs['UV'], centre)
    radius = graph.clamp(inputs['Iris Radius'], 0.0, .5)
    feather = graph.math('MAXIMUM', graph.math('MINIMUM', inputs['Iris Border'], radius), 1 / 512)
    edge_distance = graph.math('SUBTRACT', radius, graph.vector('LENGTH', uv))
    coverage = graph.clamp(graph.math('ADD', graph.math('DIVIDE', edge_distance, feather), .5))
    coverage = graph.math('MULTIPLY', coverage, graph.math('GREATER_THAN', radius, 0))

    sclera_scale = graph.math('MAXIMUM', inputs['Sclera Scale'], .01)
    sclera = graph.vector('ADD', graph.vector('SCALE', uv, sclera_scale), centre)
    iris_scale = graph.math('MAXIMUM', graph.math('MULTIPLY', radius, 2), 1e-6)
    iris = graph.vector('SCALE', uv, graph.math('DIVIDE', 1, iris_scale))
    shift = graph.vector('SCALE', graph.xyz(inputs['Pupil Shift X'], inputs['Pupil Shift Y']), .5)
    iris = graph.vector('SUBTRACT', iris, shift)
    pupil = graph.clamp(inputs['Pupil Scale'], .05, 4.0)
    iris = graph.vector('ADD', graph.vector('SCALE', iris, graph.math('DIVIDE', 1, pupil)), centre)
    return {'Sclera UV': sclera, 'Iris UV': iris, 'Coverage': coverage}


def _highlight_uv(graph, inputs):
    centre = (.5, .5, 0.0)
    uv = graph.vector('SUBTRACT', inputs['UV'], centre)
    uv = graph.vector('MULTIPLY', uv, graph.xyz(inputs['Tile X'], inputs['Tile Y']))
    rotate = graph.node('ShaderNodeVectorRotate', rotation_type='Z_AXIS')
    graph.set(rotate.inputs['Vector'], uv)
    graph.set(rotate.inputs['Angle'], graph.math('MULTIPLY', inputs['Rotation'], math.pi / 180))
    return {'Highlight UV': graph.vector('ADD', rotate.outputs['Vector'], centre)}


def _texture_uv_group(tree, name, controls, values, input_uv, outputs, build, layout):
    node = _shared_shader(tree, name, {'UV': _VECTOR, **dict.fromkeys(controls, _FLOAT)}, outputs, build)
    node.location = layout
    tree.links.new(input_uv, node.inputs['UV'])
    for socket, (parameter, default) in controls.items():
        node.inputs[socket].default_value = values.get(parameter.casefold(), default)
    return node


def _hair_response(graph, inputs):
    shift = graph.math('MULTIPLY', graph.math('SUBTRACT', inputs['Shift Map'], .5), inputs['Shift Power'])
    noise = graph.math('MULTIPLY', graph.math('SUBTRACT', inputs['Noise'], .5), .12)
    rotation = graph.math('ADD', inputs['Direction'], inputs['Shift Offset'])
    rotation = graph.math('ADD', rotation, graph.math('ADD', shift, noise))
    # Rotation is measured in turns on the Blender Principled socket.
    rotation = graph.math('FRACT', rotation)
    tangent = inputs['Tangent']
    if_zero = graph.math('LESS_THAN', graph.vector('LENGTH', tangent), 1e-6)
    generated = graph.node('ShaderNodeTangent', direction_type='UV_MAP').outputs[0]
    tangent = graph.vector('NORMALIZE', graph.vector('ADD', tangent, graph.vector('SCALE', generated, if_zero)))
    return {'Weight': graph.clamp(inputs['Weight']), 'Rotation': rotation, 'Tangent': tangent}


def _glass_response(graph, inputs):
    facing = graph.node('ShaderNodeLayerWeight').outputs['Facing']
    exponent = graph.math('MAXIMUM', inputs['Fresnel Power'], .01)
    edge = graph.math('POWER', facing, exponent)
    difference = graph.math('SUBTRACT', inputs['Edge Opacity'], inputs['Face Opacity'])
    opacity = graph.math('ADD', inputs['Face Opacity'], graph.math('MULTIPLY', edge, difference))
    opacity = graph.clamp(graph.math('MULTIPLY', opacity, inputs['Opacity']))
    transmission = graph.clamp(graph.math('MULTIPLY', inputs['Thickness'], .5), 0.0, .9)
    return {'Opacity': opacity, 'Transmission': transmission}


def _decode_normal(graph, inputs):
    split = graph.node('ShaderNodeSeparateColor')
    graph.set(split.inputs['Color'], inputs['Map'])
    red, green = split.outputs[:2]
    x = graph.math('SUBTRACT', graph.math('MULTIPLY', red, 2), 1)
    y = graph.math('SUBTRACT', graph.math('MULTIPLY', green, 2), 1)
    xy_sq = graph.math('ADD', graph.math('MULTIPLY', x, x), graph.math('MULTIPLY', y, y))
    z = graph.math('SQRT', graph.math('MAXIMUM', 0, graph.math('SUBTRACT', 1, xy_sq)))
    combine = graph.node('ShaderNodeCombineColor')
    graph.set(combine.inputs[0], red)
    graph.set(combine.inputs[1], graph.math('SUBTRACT', 1, green))
    graph.set(combine.inputs[2], graph.math('ADD', graph.math('MULTIPLY', z, .5), .5))
    return {'Colour': combine.outputs['Color']}


def normal_builder(tree, texture, shader, y):
    decoded = _shared_shader(tree, 'DirectX normal', {'Map': _COLOUR}, {'Colour': _COLOUR}, _decode_normal)
    decoded.location.y = y
    tree.links.new(texture.outputs['Color'], decoded.inputs['Map'])
    node = tree.nodes.new('ShaderNodeNormalMap')
    tree.links.new(decoded.outputs['Colour'], node.inputs['Color'])
    tree.links.new(node.outputs['Normal'], shader.inputs['Normal'])
    return node


def _parameter_id(name):
    return re.sub(r'[^a-z0-9]', '', name.casefold())


def _material_layers(switches, textures):
    """Blend only explicitly selected layers with a cooked coverage texture."""
    counts = [int(match[1]) for name, enabled in switches.items() if enabled
              and (match := re.fullmatch(r'use([2-7])(?:layers|materials)', name))]
    maximum = max(counts, default=7 if switches.get('usemultiplematerialtextures') else 1)
    inputs = {_parameter_id(name): texture for name, texture in textures.items()}
    for number in range(2, maximum + 1):
        colour = inputs.get(f'diffusetexture{number}')
        mask = inputs.get(f'masktexture{number}')
        if colour and mask:
            yield mask, colour, inputs.get(f'normalstexture{number}'), inputs.get(f'emissivetexture{number}')


def wire_material(material, record, image_node=image_node, normal_builder=normal_builder):
    material.use_nodes=True
    tree=material.node_tree;tree.nodes.clear()
    output=tree.nodes.new('ShaderNodeOutputMaterial');output.location=(520,80)
    shader=tree.nodes.new('ShaderNodeGroup');shader.location=(120,80)
    group=bpy.data.node_groups.new('Atelier · '+material.name,'ShaderNodeTree')
    group.interface.new_socket(name='Surface',in_out='OUTPUT',socket_type='NodeSocketShader')
    source=group.nodes.new('NodeGroupInput');source.location=(-1100,80)
    finish=group.nodes.new('NodeGroupOutput');finish.location=(650,80)
    bsdf=group.nodes.new('ShaderNodeBsdfPrincipled');bsdf.location=(350,80)
    group.links.new(bsdf.outputs['BSDF'],finish.inputs['Surface'])
    shader.node_tree=group;tree.links.new(shader.outputs['Surface'],output.inputs['Surface'])
    colors={c['name']:c['rgba'] for c in record.get('colors',[])}
    scalars={s['name']:s['value'] for s in record.get('scalars',[])}
    switches = {_parameter_id(name): value for name, value in record.get('switches', {}).items()}
    scalar_values = {name.casefold(): value for name, value in scalars.items()}
    surface = record.get('surface', {})
    master = surface.get('shader_master') or surface.get('parent') or ''
    blend = surface.get('blend_mode', '')
    hair = bool(re.search(r'(?:^|_)hair(?:_|$)', master, re.I))
    eye_overlay = bool(re.search(r'eyes?_?highlight', master, re.I))
    glass = bool(re.search(r'glass|transcrystal', master, re.I)) and not eye_overlay
    maps = [mp for mp in record.get('maps', []) if mp.get('path') and os.path.isfile(mp['path'])]
    iris_map = next((mp for mp in maps if mp.get('role') == 'iris'), None)
    highlight_map = next((mp for mp in maps if mp.get('role') == 'highlight'), None)
    values={};textures={};used=set()
    # Atelier's own visibility control, first in the list. Game effects the app's preview
    # leaves out, and sections hidden for export, start at 0; 0 to 1 sets the surface's alpha.
    hidden=bool(record.get('hidden') or record.get('effect_hidden'))
    visibility=_input(group,'Alpha','NodeSocketFloat',0 if hidden else 1)
    visibility.min_value=0;visibility.max_value=1
    for name,rgba in colors.items():
        key='Colour · '+name;_input(group,key,'NodeSocketColor',tuple(rgba));values[name.casefold()]=source.outputs[key]
    uv_parameter_names = set()
    if iris_map is not None:
        uv_parameter_names.update(name.casefold() for name, _ in _EYE_UV_CONTROLS.values())
    if highlight_map is not None:
        uv_parameter_names.update(name.casefold() for name, _ in _HIGHLIGHT_UV_CONTROLS.values())
    for name,value in scalars.items():
        if name.casefold() in uv_parameter_names:
            continue
        key='Value · '+name;_input(group,key,'NodeSocketFloat',value);values[name.casefold()]=source.outputs[key]

    def scalar(*names, default=1):
        for name in names:
            if name.casefold() in values:return values[name.casefold()]
        node=group.nodes.new('ShaderNodeValue');node.outputs[0].default_value=default
        return node.outputs[0]

    def colour(*names,default=(1,1,1,1)):
        for name in names:
            if name.casefold() in values:return values[name.casefold()]
        node=group.nodes.new('ShaderNodeRGB');node.outputs[0].default_value=default
        return node.outputs[0]

    graph = _ShaderGraph(group)
    math = graph.math

    def mix(a,b,factor=1,mode='MULTIPLY'):
        node=group.nodes.new('ShaderNodeMixRGB');node.blend_type=mode
        for index,value in ((0,factor),(1,a),(2,b)):
            if isinstance(value,(int,float)):node.inputs[index].default_value=value
            else:group.links.new(value,node.inputs[index])
        return node.outputs[0]

    def separate(socket):
        node=group.nodes.new('ShaderNodeSeparateColor');group.links.new(socket,node.inputs['Color']);return node.outputs

    def texture(role):
        matches=[p for p in textures.values() if p['role']==role]
        if not matches:return None
        used.add(matches[0]['param']);return matches[0]

    uvs = {}
    eye_uv_nodes = {}

    def uv_channel(channel):
        if channel not in uvs:
            uv = tree.nodes.new('ShaderNodeUVMap' if channel else 'ShaderNodeTexCoord')
            if channel:
                # glTF's importer uses UVMap, UVMap.001, …
                uv.uv_map = 'UVMap.' + str(channel).zfill(3)
            uv.location = (-1260, -channel * 220)
            uvs[channel] = uv.outputs['UV']
        return uvs[channel]

    def eye_uv_node(channel):
        if channel not in eye_uv_nodes:
            eye_uv_nodes[channel] = _texture_uv_group(
                tree, 'Eye texture coordinates', _EYE_UV_CONTROLS, scalar_values, uv_channel(channel),
                {'Sclera UV': _VECTOR, 'Iris UV': _VECTOR, 'Coverage': _FLOAT}, _eye_uv,
                (-1020, -channel * 280),
            )
        return eye_uv_nodes[channel]

    if iris_map is not None:
        iris_uv = eye_uv_node(iris_map.get('uv') or 0)
        _input(group, 'Iris Coverage', _FLOAT)
        tree.links.new(iris_uv.outputs['Coverage'], shader.inputs['Iris Coverage'])
    if highlight_map is not None:
        highlight_uv = _texture_uv_group(
            tree, 'Eye highlight coordinates', _HIGHLIGHT_UV_CONTROLS, scalar_values,
            uv_channel(highlight_map.get('uv') or 0), {'Highlight UV': _VECTOR}, _highlight_uv, (-1020, -580),
        )

    for index,mp in enumerate(maps):
        param=mp['param'];role=mp.get('role');key='Texture · '+param;alpha=key+' · Alpha'
        _input(group,key,'NodeSocketColor');_input(group,alpha,'NodeSocketFloat',1)
        hair_shadow = hair and param.casefold() == 'shadowcolor(uv1)'
        layer_colour = re.fullmatch(r'(diffuse|emissive)texture[2-7]', _parameter_id(param))
        space = 'sRGB' if hair_shadow or layer_colour or role in ('basecolor','emissive','sclera','iris') else 'Non-Color'
        tex=image_node(material,mp['path'],space,-550,-index*220,param)
        tex.image.alpha_mode='CHANNEL_PACKED'
        tree.links.new(tex.outputs['Color'],shader.inputs[key]);tree.links.new(tex.outputs['Alpha'],shader.inputs[alpha])
        channel = mp.get('uv') or 0
        if iris_map is not None and role in ('sclera', 'iris', 'iris_height', 'iris_ao'):
            uv = eye_uv_node(channel)
            tree.links.new(uv.outputs['Sclera UV' if role == 'sclera' else 'Iris UV'], tex.inputs['Vector'])
            tex.extension = 'EXTEND'
        elif mp is highlight_map:
            tree.links.new(highlight_uv.outputs['Highlight UV'], tex.inputs['Vector'])
        elif channel:
            tree.links.new(uv_channel(channel), tex.inputs['Vector'])
        if role=='dye':tex.interpolation='Closest'
        textures[param]={'param':param,'role': 'hair_shadow' if hair_shadow else role,
                         'color':source.outputs[key],'alpha':source.outputs[alpha]}

    base=texture('basecolor');sclera=texture('sclera');iris=texture('iris')
    layers = []
    if base and not iris and not hair and not glass:
        for mask, layer_colour, layer_normal, layer_emissive in _material_layers(switches, textures):
            weight = graph.clamp(separate(mask['color'])[0])
            layers.append((weight, layer_colour, layer_normal, layer_emissive))
            used.add(mask['param'])
    tint_names = ('BaseColorTint', 'ColorFront', 'BaseTint', 'BaseColor', 'Tint') if glass else ('BaseTint', 'BaseColor', 'Tint')
    diffuse=base['color'] if base else sclera['color'] if sclera else colour(*tint_names)
    for weight, layer_colour, _, _ in layers:
        diffuse = mix(diffuse, layer_colour['color'], weight, 'MIX')
        used.add(layer_colour['param'])
    if base or sclera:
        diffuse = mix(diffuse, colour(*(('ScleraTint',) + tint_names if sclera else tint_names)))
    height = None
    if iris:
        mask = source.outputs['Iris Coverage']
        iris_colour = mix(iris['color'], scalar('IrisBrightness'))
        iris_ao=texture('iris_ao')
        if iris_ao:
            iris_colour = mix(iris_colour, iris_ao['color'])
        diffuse = mix(diffuse, iris_colour, mask, 'MIX')
        height=texture('iris_height')

    dye = texture('dye') if switches.get('usedyeing') is not False else None
    if dye:
        channels=separate(dye['color']);region=math('ROUND',math('MULTIPLY',dye['alpha'],7))
        use_gb = graph.clamp(scalar('UseDyeingGBChannel'))
        for number in range(1,8):
            prefix='Region '+str(number)+' - '
            if (prefix+'ColorA') not in colors:continue
            target=mix(colour(prefix+'ColorA'),colour(prefix+'ColorB',prefix+'ColorA'),channels[0],'MIX')
            for channel,name in ((1,'ColorGChannel'),(2,'ColorBChannel')):
                if prefix+name in colors:
                    target = mix(target, colour(prefix+name), math('MULTIPLY', channels[channel], use_gb), 'MIX')
            # Keep the source shading under the selected region tint. Raw mask,
            # diffuse and colour inputs remain editable in the graph.
            target=mix(diffuse,target)
            equal=group.nodes.new('ShaderNodeMath');equal.operation='COMPARE';equal.inputs[1].default_value=number;equal.inputs[2].default_value=.1
            group.links.new(region,equal.inputs[0]);diffuse=mix(diffuse,target,equal.outputs[0],'MIX')

    orm=texture('orm');ao=texture('ao')
    # Roughness comes from the ORM green channel as it is. The game's RoughnessPower stays
    # visible on the group but is not a roughness: it is 0 on most bodies, all skin and hair,
    # and multiplying or substituting it turned those surfaces into mirrors (BLENDER.md §3.27).
    if orm:
        channels=separate(orm['color']);diffuse=mix(diffuse,channels[0])
        group.links.new(channels[1],bsdf.inputs['Roughness'])
        group.links.new(math('MULTIPLY',channels[2],scalar('Metallic','Metailic')),bsdf.inputs['Metallic'])
    else:
        roughness = scalar('GlassRoughness', 'Roughness', default=.18) if glass else scalar('Roughness','ScleraRoughness',default=.6)
        if iris:
            iris_roughness = scalar('IrisRoughness', 'ScleraRoughness', 'Roughness', default=.6)
            roughness = mix(roughness, iris_roughness, mask, 'MIX')
        group.links.new(roughness,bsdf.inputs['Roughness'])
        metallic = scalar('GlassMetallic', 'Metallic', default=0) if glass else scalar('Metallic', default=0)
        group.links.new(metallic,bsdf.inputs['Metallic'])
    if ao:diffuse=mix(diffuse,ao['color'])
    hair_shadow = texture('hair_shadow')
    if hair_shadow:
        diffuse = mix(diffuse, hair_shadow['color'])
    if eye_overlay:
        diffuse = colour('FakeHighlight_Color', 'HighlightTint', 'BaseTint', 'BaseColor', 'Tint')
    group.links.new(diffuse,bsdf.inputs['Base Color'])
    normal=texture('normal')
    nmap = None
    if normal:
        # Reuse the established DirectX green flip and BC5 Z reconstruction.
        normal_colour = normal['color']
        for weight, _, layer_normal, _ in layers:
            if layer_normal:
                normal_colour = mix(normal_colour, layer_normal['color'], weight, 'MIX')
                used.add(layer_normal['param'])
        proxy=type('NormalInput',(),{'outputs':{'Color':normal_colour}})()
        nmap=normal_builder(group,proxy,bsdf,-250)
        if nmap:group.links.new(scalar('NormalIntensity'),nmap.inputs['Strength'])
    if height:
        bump = group.nodes.new('ShaderNodeBump')
        bump.inputs['Distance'].default_value = .001
        group.links.new(mask, bump.inputs['Strength'])
        group.links.new(height['color'], bump.inputs['Height'])
        if nmap:
            group.links.new(nmap.outputs['Normal'], bump.inputs['Normal'])
        group.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    emissive=texture('emissive')
    # EmissiveColor tints the emissive mask, as in the game and the 3D preview. Without a mask
    # nothing glows: many bodies set the tint to white, which lit the whole surface (§3.30).
    has_emission = emissive or any(layer_emissive for _, _, _, layer_emissive in layers)
    emission = emissive['color'] if emissive else colour(default=(0, 0, 0, 1))
    for weight, _, _, layer_emissive in layers:
        if layer_emissive:
            emission = mix(emission, layer_emissive['color'], weight, 'MIX')
            used.add(layer_emissive['param'])
    if has_emission:
        emission = mix(emission, colour('EmissiveColor', 'EmissionColor'))

    def edge(power):
        facing = graph.node('ShaderNodeLayerWeight').outputs['Facing']
        return math('POWER', facing, math('MAXIMUM', power, .001))

    if (has_emission and switches.get('useemissivefresnel')
            and any(name in values for name in ('emissivefresnelpower', 'emissive fres ex'))):
        falloff = edge(scalar('EmissiveFresnelPower', 'Emissive Fres EX'))
        inverted = switches.get('invertemissivefresnel')
        if inverted is True:
            falloff = math('SUBTRACT', 1, falloff)
        elif inverted is None and any(name in values for name in ('invertemissivefresnel', 'invert emissive fresnel')):
            falloff = mix(falloff, math('SUBTRACT', 1, falloff),
                          graph.clamp(scalar('Invert Emissive Fresnel', 'InvertEmissiveFresnel')), 'MIX')
        emission = mix(emission, falloff)
    strength = scalar('EmissiveStrength', 'GlowStrength')
    if ('backrimcolor' in values and scalar_values.get('backfresnelpower', 0) > 0
            and scalar_values.get('backrimrange', 0) > 0 and switches.get('usebackrim') is not False):
        coverage = math('MULTIPLY', edge(scalar('BackFresnelPower')), graph.clamp(scalar('BackRimRange')))
        rim = mix(colour('BackRimColor'), coverage)
        emission = mix(mix(emission, strength), rim, mode='ADD')
        strength = None
    group.links.new(emission,bsdf.inputs.get('Emission Color') or bsdf.inputs.get('Emission'))
    if strength is not None:
        group.links.new(strength, bsdf.inputs['Emission Strength'])
    else:
        bsdf.inputs['Emission Strength'].default_value = 1
    opacity=texture('opacity');alpha=None
    if glass:
        optics = _shared_shader(group, 'Glass response', {
            'Opacity': _FLOAT, 'Face Opacity': _FLOAT, 'Edge Opacity': _FLOAT,
            'Fresnel Power': _FLOAT, 'Thickness': _FLOAT,
        }, {'Opacity': _FLOAT, 'Transmission': _FLOAT}, _glass_response)
        face = math('SUBTRACT', 1, scalar('Inner Transparency', 'InnerTransparency', 'Fresnel Inner Transparency', default=.42))
        edge = math('SUBTRACT', 1, scalar('Outer Transparency', 'OuterTransparency', 'Fresnel Outer Transparency', default=0))
        for name, value in {
            'Opacity': scalar('GlassOpacity', 'OpacityMultiplier', 'Opacity', 'Window Tint Amount', default=surface.get('opacity', 1)),
            'Face Opacity': face,
            'Edge Opacity': edge,
            'Fresnel Power': scalar('Fresnel Exponent', 'FresnelExponentTransparency', 'Exponent', default=3),
            'Thickness': scalar('GlassThickness', 'Glass thickness', default=1),
        }.items():
            group.links.new(value, optics.inputs[name])
        alpha = optics.outputs['Opacity']
        if opacity:
            alpha = math('MULTIPLY', alpha, opacity['color'])
        elif base and re.search('translucent|masked|additive', blend, re.I):
            alpha = math('MULTIPLY', alpha, base['alpha'])
        group.links.new(optics.outputs['Transmission'], bsdf.inputs['Transmission Weight'])
        group.links.new(scalar('GlassIOR', 'IOR', default=1.45), bsdf.inputs['IOR'])
    elif opacity or re.search('translucent|masked|additive',blend,re.I):
        alpha=opacity['color'] if opacity else base['alpha'] if base else scalar(default=1)
        alpha=math('MULTIPLY',alpha,scalar('OpacityMultiplier','Opacity',default=surface.get('opacity',1)))
        if re.search('masked',blend,re.I):alpha=math('GREATER_THAN',alpha,surface.get('mask_clip',.3333))
    specular=texture('specular')
    specular_socket = bsdf.inputs.get('Specular IOR Level') or bsdf.inputs.get('Specular')
    if specular:
        group.links.new(specular['color'], specular_socket)
    elif glass:
        group.links.new(scalar('GlassSpecular', 'Specular', default=.5), specular_socket)
    anisotropy=texture('anisotropy');shift=texture('anisotropy_rotation')
    anisotropy_socket = bsdf.inputs.get('Anisotropic') or bsdf.inputs.get('Anisotropic IOR Level')
    if hair:
        noise = texture('anisotropy_noise')
        sheen = _shared_shader(group, 'Hair reflection', {
            'Weight': _FLOAT, 'Direction': _FLOAT, 'Shift Map': _FLOAT, 'Shift Power': _FLOAT,
            'Shift Offset': _FLOAT, 'Noise': _FLOAT, 'Tangent': _VECTOR,
        }, {'Weight': _FLOAT, 'Rotation': _FLOAT, 'Tangent': _VECTOR}, _hair_response)
        for name, value in {
            'Weight': anisotropy['color'] if anisotropy else scalar('AnisotropyMaxWeight', default=.35),
            'Direction': scalar('Anisotropy Direction', 'AnisotropyDirection', default=0),
            'Shift Map': shift['color'] if shift else .5,
            'Shift Power': scalar('SpecularShiftPower', default=1),
            'Shift Offset': scalar('ExtraSpecularShift', default=0),
            'Noise': noise['color'] if noise else .5,
            'Tangent': values.get('tangent', (0.0, 0.0, 0.0)),
        }.items():
            _set_input(group, sheen.inputs[name], value)
        group.links.new(sheen.outputs['Tangent'], bsdf.inputs['Tangent'])
        group.links.new(sheen.outputs['Rotation'], bsdf.inputs['Anisotropic Rotation'])
        group.links.new(sheen.outputs['Weight'], anisotropy_socket)
    else:
        if anisotropy and anisotropy_socket:
            group.links.new(anisotropy['color'], anisotropy_socket)
        if shift and bsdf.inputs.get('Anisotropic Rotation'):group.links.new(shift['color'],bsdf.inputs['Anisotropic Rotation'])
    highlight=texture('highlight')
    if highlight:
        highlight_mask = math('MULTIPLY', highlight['color'], scalar('HighlightIntensity'))
        if eye_overlay:
            alpha = math('MULTIPLY', highlight_mask, scalar('Opacity_HighLight', 'OpacityHighlight', 'Opacity', default=1))
        elif glass:
            alpha = math('MAXIMUM', alpha, math('MINIMUM', highlight_mask, 1))
        else:
            alpha = highlight_mask
    group.links.new(source.outputs['Alpha'] if alpha is None else math('MULTIPLY',alpha,source.outputs['Alpha']),bsdf.inputs['Alpha'])
    material.use_backface_culling=not surface.get('two_sided',False)
    if hasattr(material,'surface_render_method'):material.surface_render_method='DITHERED'
    elif hasattr(material,'blend_method'):material.blend_method='HASHED' if hidden or re.search('translucent|masked',blend,re.I) else 'OPAQUE'
    if glass and hasattr(material, 'use_raytrace_refraction'):
        material.use_raytrace_refraction = True
    # The group node existed before its inputs, so each input started at Blender's type
    # default (black, 0); only the group's own default held the material's value.
    # Carry each value onto the node the material renders with.
    inputs={socket.identifier:socket for socket in shader.inputs}
    for item in group.interface.items_tree:
        socket=inputs.get(getattr(item,'identifier',None))
        if getattr(item,'in_out',None)=='INPUT' and socket is not None and not socket.is_linked and hasattr(item,'default_value'):
            socket.default_value=item.default_value
    auxiliary=[name for name in textures if name not in used]
    material['atelier_material']=record.get('mi') or ''
    material['atelier_parent']=surface.get('parent','')
    material['atelier_gameplay_tags']=json.dumps(record.get('gameplay_tags', []))
    material['atelier_static_switches']=json.dumps(record.get('switches', {}))
    material['atelier_auxiliary_parameters']=json.dumps(auxiliary)
    # Keep internal nodes readable in columns, and expose all source values in
    # one named group instead of disconnected image nodes scattered around a BSDF.
    for index,node in enumerate(n for n in group.nodes if n not in (source,finish,bsdf)):
        node.location=(-850+(index%5)*210,-220-(index//5)*180)
    return {'material':material.name,'textures':len(textures),'connected_textures':len(textures),
            'shader_textures':len(used),'auxiliary':auxiliary,'parent':surface.get('parent',''),
            'hidden':bool(record.get('hidden')),'presentation_only_hidden':bool(record.get('presentation_only_hidden')),
            'effect_hidden':record.get('effect_hidden') or ''}
