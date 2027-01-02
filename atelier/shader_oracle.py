# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read-only shader identity for a specified stock mesh material permutation.

A successful lookup establishes membership in a cooked shader map. It cannot
by itself establish which variant a frame used or how a parameter affects a pixel.
"""
import json
from pathlib import Path
import re
import subprocess
import tempfile

from atelier import config, hostos, import_server, index, tools

LIBRARY = 'ShaderArchive-Marvel_Chunk0-PCD3D_SM6-PCD3D_SM6'
BASE_ARCHIVE = 'pakchunkShaderAsset-Windows.utoc'
_PIXEL = 3


class MissingMap(ValueError):
    """No matching map in this container. Other reader failures must propagate."""


def _hex(value, size):
    return (isinstance(value, str) and len(value) == size and value != '0' * size
            and re.fullmatch('[0-9a-f]+', value))


def _one(values, label):
    if len(values) != 1:
        raise ValueError(f'Expected one {label}, found {len(values)}')
    return values[0]


def _resource(material, package, quality):
    if (material.get('schema') != 1 or package.get('schema') != 1
            or not material.get('owner') or material['owner'] != package.get('package')
            or not _hex(material.get('package_id'), 16) or material['package_id'] != package.get('package_id')):
        raise ValueError('Material and package identities disagree')
    maps = package.get('map_hashes')
    if (not isinstance(maps, list) or not all(_hex(h, 40) for h in maps) or len(set(maps)) != len(maps)):
        raise ValueError('Invalid package shader map list')
    # Keep the cooked Num sentinel distinct. It does not prove a runtime quality setting.
    if quality not in ('Low', 'Medium', 'High', 'Epic', 'Num'):
        raise ValueError('Unknown cooked material quality')
    resource = _one([r for r in material['resources'] if r['quality'] == quality
                     and r['platform'] == 'SP_PCD3D_SM6' and r['feature'] == 'SM6'], 'SM6 resource')
    if not _hex(resource.get('map_hash'), 40) or maps and resource['map_hash'] not in maps:
        raise ValueError('The owning package does not reference this material shader map')
    if not maps and not resource.get('stages'):
        raise ValueError('The package omitted its map list and the stage table is incomplete')
    return resource


def resolve_pixel(material, package, archive, *, quality, vertex_factory, shader_type,
                  permutation, pipeline=None):
    """Join raw native evidence using exact UE hashed names and a map-local ordinal."""
    resource = _resource(material, package, quality)
    if (not _hex(vertex_factory, 16) or not _hex(shader_type, 16)
            or (pipeline is not None and not _hex(pipeline, 16))
            or type(permutation) is not int or permutation < 0):
        raise ValueError('Invalid shader selector')
    pixel = _one([p for p in resource['pixels'] if p['frequency'] == _PIXEL
                  and p['vertex_factory'] == vertex_factory and p['shader_type'] == shader_type
                  and p['permutation'] == permutation and p['pipeline'] == pipeline], 'mesh pixel shader')
    members = archive.get('shaders')
    ordinal = pixel.get('resource_index')
    if (archive.get('schema') != 1 or archive.get('library') != LIBRARY
            or archive.get('map_hash') != resource['map_hash']
            or type(archive.get('map_index')) is not int or archive['map_index'] < 0
            or not isinstance(members, list) or archive.get('count') != len(members)
            or type(ordinal) is not int or not 0 <= ordinal < len(members)):
        raise ValueError('Shader archive does not match the selected material resource')
    stages = resource.get('stages')
    if stages is not None and (
            not isinstance(stages, list) or len(stages) != len(members)
            or any(type(stage) is not int or stage != entry.get('frequency') or entry.get('resource_index') != i
                   or not _hex(entry.get('hash'), 40)
                   for i, (stage, entry) in enumerate(zip(stages, members)))
            or len({entry['hash'] for entry in members}) != len(members)):
        raise ValueError('The cooked stage table disagrees with the shader archive')
    member = members[ordinal]
    if (member.get('resource_index') != ordinal or member.get('frequency') != _PIXEL
            or not _hex(member.get('hash'), 40)
            or type(member.get('index')) is not int or member['index'] < 0
            or type(member.get('size')) is not int or member['size'] <= 0):
        raise ValueError('Invalid pixel shader archive entry')
    return {**pixel, **member, 'library': LIBRARY, 'map_hash': resource['map_hash'],
            'map_index': archive['map_index'], 'owner': material['owner'],
            'package_id': material['package_id'], 'quality': quality,
            'map_listed': bool(package['map_hashes']),
            'parameters': resource.get('parameters', []), 'preshaders': resource.get('preshaders')}


def _query(*args):
    if not hostos.IS_WINDOWS or not Path(tools.SHADER_RETOC).is_file():
        raise ValueError('Shader archive lookup requires the Windows Atelier shader reader')
    with tempfile.TemporaryDirectory(prefix='atelier-shader-') as temp:
        out = Path(temp) / 'result.json'
        result = hostos.run_exe([tools.SHADER_RETOC, *map(str, args), '--output', str(out)],
                                env=config.retoc_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        if (result.returncode and args[0] == 'shader-map' and result.stderr.strip().endswith(
                (b'Shader map not found in this library', b'Shader library not found'))):
            raise MissingMap('Map absent from this shader archive')
        if result.returncode or not out.is_file() or out.stat().st_size > 8 * 1024 * 1024:
            raise ValueError(f'Could not verify {args[0]} with the installed shader reader')
        data = json.loads(out.read_bytes())
        if not isinstance(data, dict) or data.get('schema') != 1:
            raise ValueError('Unexpected shader reader response')
        return data


def inspect_material(game_rel):
    """Return both independent views of the shader owner, even when no pass is known."""
    config.validate_game_rel(game_rel)
    source = import_server.source_version()
    material = import_server.shader_resources(game_rel)
    chain = material.get('chain')
    if not chain or chain[0] != game_rel or chain[-1] != material.get('owner'):
        raise ValueError('Shader owner does not match this material chain')
    owner = material['owner']
    config.validate_game_rel(owner)
    name = owner + '.uasset'
    container = material['container']
    if (len(config.validate_game_rel(container)) != 1 or not container.lower().endswith('.utoc')
            or index.index_lookup().get(name.lower()) != (name, container, 'Marvel/Content/Marvel/')):
        raise ValueError('The material reader and the game index disagree on the winning package')
    package = _query('package-shader-maps', Path(config.PAKS) / container, '--package', owner)
    if (package.get('package') != owner or package.get('package_id') != material['package_id']
            or source != import_server.source_version()):
        raise ValueError('The stock material package changed or could not be verified')
    return material, package


def archive_inputs(first=None):
    """Use the same mounted headers and group payloads for lookup and extraction.

    A patch often replaces the shader index but references unchanged compressed
    chunks in an older patch or the base library.
    """
    paks = Path(config.PAKS)
    patches = [Path(path).name for path in reversed(index._index_utocs())
               if Path(path).name.lower().endswith('_p.utoc')]
    names = [*patches, BASE_ARCHIVE]
    if first is not None:
        names = names[names.index(first):]
    return [paks / name for name in [*names, 'global.utoc']]


def _archive(map_hash):
    """Keep library-local indices paired with the archive that actually owns them."""
    sources = archive_inputs()
    for start, container in enumerate(sources[:-1]):
        try:
            archive = _query('shader-map', *sources[start:],
                             '--library', LIBRARY, '--map-hash', map_hash)
            return archive, container.name
        except MissingMap:
            continue
    raise MissingMap('No stock archive contains this material shader map')


def lookup_pixel(game_rel, *, quality, vertex_factory, shader_type, permutation, pipeline=None, include_depth=False):
    """Locate an exact shader without extracting its bytecode or starting a renderer."""
    source = import_server.source_version()
    material, package = inspect_material(game_rel)
    resource = _resource(material, package, quality)
    archive, shader_container = _archive(resource['map_hash'])
    if source != import_server.source_version():
        raise ValueError('The game changed during shader lookup')
    result = resolve_pixel(material, package, archive, quality=quality, vertex_factory=vertex_factory,
                           shader_type=shader_type, permutation=permutation, pipeline=pipeline)
    if include_depth:
        try:
            # FDepthOnlyPS is independent of the base pass, but must come from
            # the same permutation owner, vertex factory and exact shader map.
            depth = resolve_pixel(material, package, archive, quality=quality, vertex_factory=vertex_factory,
                                  shader_type='8c1d69d3d4b7a1ad', permutation=0)
        except ValueError:
            pass
        else:
            result['depth'] = {key: depth[key] for key in ('hash', 'size', 'index')}
    return dict(result, chain=material['chain'], container=material['container'], shader_container=shader_container)
