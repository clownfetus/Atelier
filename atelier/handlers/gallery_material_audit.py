# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read-only inventory of the inputs and preview coverage of installed lobby meshes."""

from collections import Counter, defaultdict
from functools import cache
import hashlib
import json
from pathlib import Path
import re
import struct


def lobby_meshes(hero_id, entries):
    """Find the installed lobby body meshes, including non-standard costume and form suffixes."""
    pattern = re.compile(rf'Characters/{re.escape(hero_id)}/({re.escape(hero_id)}[0-9]{{3}})/'
                         rf'Meshes/(?:[^/]+/)*SK_{re.escape(hero_id)}[0-9]?_[^/]*_Lobby\.uasset', re.I)
    found = {}
    for path, _, mount in entries:
        if mount.casefold() == 'marvel/content/marvel/' and (match := pattern.fullmatch(path)):
            found[path.casefold()] = (match[1], path[:-7])
    return sorted(found.values())


def _glb_document(path):
    with Path(path).open('rb') as stream:
        magic, version, size, length, chunk = struct.unpack('<4sIII4s', stream.read(20))
        if magic != b'glTF' or version != 2 or chunk != b'JSON' or not 0 < length <= size - 20:
            raise ValueError('The mesh has no readable glTF material table.')
        return json.loads(stream.read(length))


def used_materials(document):
    """Associate used glTF material indices with the actual primitive input layouts."""
    materials = document.get('materials', ())
    layouts = defaultdict(set)
    for mesh in document.get('meshes', ()):
        for primitive in mesh.get('primitives', ()):
            index = primitive.get('material')
            if isinstance(index, int) and 0 <= index < len(materials):
                attributes = primitive.get('attributes', {})
                layouts[index].add(tuple(sorted(name for name in attributes
                                                if name.startswith(('TEXCOORD_', 'COLOR_'))
                                                or name in ('NORMAL', 'TANGENT'))))
    used = {}
    for index in sorted(layouts):
        material = materials[index]
        slot = {'name': material.get('name', ''), 'geometry': [list(layout) for layout in sorted(layouts[index])],
                'gltf_base': 'baseColorTexture' in material.get('pbrMetallicRoughness', {})}
        extras = material.get('extras')
        cooked = extras.get('atelier_slot_index') if isinstance(extras, dict) else None
        if type(cooked) is int and cooked >= -1:
            slot['cooked_slot_index'] = cooked
        used[index] = slot
    return used


def collect_materials(meshes, log):
    """Read original material instances and follow the same cooked-slot binding as the viewer."""
    from atelier import import_server
    from atelier.handlers.material import read_material_original
    from atelier.handlers.material_preview import eye_emission, eye_material, preview_surface
    from atelier.handlers.meshmat import texture_role
    from atelier.handlers.meshstudio import preview_bindings
    from atelier.index import by_basename

    original = cache(read_material_original)

    @cache
    def read(path):
        params = preview_surface(original(path), original, by_basename)
        roles = {}
        for name, texture in params.get('textures', {}).items():
            if role := texture_role(name):
                roles.setdefault(role, texture)
        return {**params, 'texture_roles': roles, 'eye_preview': eye_material(params),
                'eye_emission': eye_emission(params)}

    rows, errors = [], []
    for skin, mesh in meshes:
        log(f'Reading {mesh}')
        try:
            slots = used_materials(_glb_document(import_server.mesh(mesh)))
            requests = [{'key': str(index), 'name': slot['name'], 'material_index': index,
                         **({'cooked_slot_index': slot['cooked_slot_index']} if 'cooked_slot_index' in slot else {})}
                        for index, slot in slots.items()]
            bindings = {int(binding['key']): binding for binding in preview_bindings(mesh, requests)}
        except (OSError, ValueError, RuntimeError, KeyError, struct.error) as error:
            errors.append({'skin': skin, 'mesh': mesh, 'error': str(error)})
            continue
        for index, slot in slots.items():
            binding = bindings.get(index, {})
            path = binding.get('game_rel')
            row = {'skin': skin, 'mesh': mesh, 'index': index, 'slot': slot['name'],
                   'geometry': slot['geometry'], 'material_path': path,
                   'cooked_slot_index': binding.get('slot_index'),
                   'gltf_base': slot['gltf_base'], 'material': {},
                   'empty_slot': binding.get('mapping_via') == 'empty',
                   'rim_shell': bool(re.search(r'(?:^|_)rim(?:light)?(?:_|$)', slot['name'], re.I))}
            if path:
                try:
                    row['material'] = read(path)
                except (OSError, ValueError, RuntimeError, KeyError) as error:
                    row['read_error'] = str(error)
            elif not row['rim_shell'] and not row['empty_slot']:
                row['read_error'] = binding.get('mapping_error') or 'The cooked slot has no resolved material.'
            rows.append(row)
    return rows, errors


_SEVERITY = {'missing': 3, 'unsupported': 2, 'review': 1, 'intentional': 0}


def check_rendered_bindings(rows, captures):
    """Compare planned bindings with the active materials in each representative render."""
    runtime = {capture['mesh']: capture.get('runtime', {}) for capture in captures}
    for row in rows:
        materials = runtime.get(row['mesh'], {}).get(f'{row["mesh"]}::{row["index"]}', ())
        visible = [material for material in materials if material.get('visible')]
        if not visible:
            continue
        expected = row['preview']['bindings']
        if ('authored iris emission' in row['preview'].get('features', ()) and
                not any(material.get('emission') for material in visible)):
            row['preview']['findings'].append({
                'code': 'render-iris-emission-unbound', 'level': 'missing',
                'label': 'The representative render did not bind its generated iris emission mask',
            })
        for role, texture in (('colour', 'colour'), ('emission', 'emission'), ('opacity', 'opacity_map'),
                              ('normal', 'normal'), ('orm', 'orm'), ('extra specular', 'extra_specular')):
            if role in expected and not any(material.get(texture) for material in visible):
                row['preview']['findings'].append({
                    'code': 'render-' + role.replace(' ', '-') + '-unbound', 'level': 'missing',
                    'label': f'The representative render did not bind its selected {role} texture',
                })
        for role in expected:
            if role.startswith('effect ') and not any(role[7:] in material.get('effects', ()) for material in visible):
                row['preview']['findings'].append({
                    'code': 'render-' + role[7:].lower() + '-unbound', 'level': 'missing',
                    'label': f'The representative render did not bind its selected {role} texture',
                })


def group_materials(rows):
    """Group by the resolved shader and input layout. Texture asset names never split a group."""
    groups = {}
    for row in rows:
        info, preview = row['material'], row['preview']
        surface = info.get('surface') or {}
        shader = (surface.get('shader_master_path') or surface.get('shader_master') or surface.get('parent_path')
                  or surface.get('parent') or ('Viewer rim shell' if row.get('rim_shell') else
                                               'Empty cooked slot' if row.get('empty_slot') else 'Unresolved shader'))
        inputs = sorted({(re.sub('[^a-z0-9]', '', name.casefold()),
                          info.get('texture_classes', {}).get(name) or 'texture')
                         for name, path in info.get('textures', {}).items() if path})
        geometry = sorted(tuple(layout) for layout in row['geometry'])
        alpha = preview.get('opacity')
        opacity = 'zero' if alpha == 0 else 'fractional' if isinstance(alpha, (int, float)) and alpha < 1 else 'full'
        blend = surface.get('blend_mode') or 'Unknown'
        flags = sorted(preview.get('features', ()))
        signature = [shader.casefold(), blend, bool(surface.get('two_sided')), inputs, geometry,
                     opacity, flags, sorted(preview['bindings'])]
        group_id = hashlib.sha256(json.dumps(signature).encode()).hexdigest()[:12]
        group = groups.setdefault(group_id, {
            'id': group_id, 'shader': shader, 'blend': blend, 'inputs': inputs,
            'geometry': geometry, 'opacity': opacity, 'features': flags, 'two_sided': signature[2],
            'bindings': sorted(preview['bindings']), 'members': [], 'findings': {}, 'priority': 0,
        })
        member = {name: row.get(name) for name in ('skin', 'mesh', 'index', 'slot', 'material_path', 'read_error', 'cooked_slot_index')}
        member['findings'] = [finding['code'] for finding in preview['findings']]
        if preview.get('unindexed_paths'):
            member['unindexed_paths'] = preview['unindexed_paths']
        group['members'].append(member)
        for finding in preview['findings']:
            total = group['findings'].setdefault(finding['code'], {**finding, 'count': 0})
            total['count'] += 1
            group['priority'] = max(group['priority'], _SEVERITY[finding['level']])
    for group in groups.values():
        group['members'].sort(key=lambda row: (row['skin'], row.get('mesh') or '', row['slot']))
        group['slot_count'] = len(group['members'])
        group['skins'] = sorted(Counter(member['skin'] for member in group['members']))
        group['findings'] = sorted(group['findings'].values(), key=lambda row: (-_SEVERITY[row['level']], row['code']))
    return sorted(groups.values(), key=lambda row: (-row['priority'], -row['slot_count'], row['shader'], row['id']))
