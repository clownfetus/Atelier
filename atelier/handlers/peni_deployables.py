# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Resolve Peni Parker's deployable models from the installed gameplay cues."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from atelier.handlers import gallery_scene
from atelier.inflight import key_lock
from atelier.unreal_refs import imported_package


_CUE = re.compile(
    r'Characters/1042/(1042\d{3})/Cues/(104241|104251)/Cue_Summoner_Loop_(\d{8})(?:_\d{3})*_BP\.uasset',
    re.I,
)
_COMPONENTS = {
    ('104241', '10424101'): ('Spider Nest', 'NestMesh'),
    ('104251', '10425102'): ('Spider Mine', 'Mesh'),
}
_MOUNT = 'marvel/content/marvel/'


def _extract_cues(root, paths):
    destination = root / 'peni-deployable-packages'
    with key_lock('peni-deployable-packages', destination):
        if not destination.is_dir():
            root.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix='peni-deployables-', dir=root) as temporary:
                gallery_scene._extract_packages(sorted(paths), Path(temporary))
                source = Path(temporary) / 'Marvel/Content/Marvel'
                if any(not (source / path).is_file() for path in paths):
                    raise RuntimeError('Peni Parker’s deployable cues could not be extracted.')
                try:
                    source.rename(destination)
                except OSError:
                    if not destination.is_dir():
                        raise
    return destination


def _cue_record(packages, cue, component):
    with TemporaryDirectory(prefix='atelier-deployable-json-') as temporary:
        document = gallery_scene._decode_package(packages / cue, Path(temporary))
    exports = document.get('Exports', ())
    class_name = Path(cue).stem + '_C'
    owner = next((i for i, export in enumerate(exports, 1)
                  if export.get('ObjectName') == 'Default__' + class_name), None)
    entry = next((export for export in exports if export.get('ObjectName') == component
                  and export.get('OuterIndex') == owner), None)
    if entry is None:
        raise RuntimeError(f'Could not read the deployable mesh component in {cue}.')
    fields = gallery_scene._properties(entry.get('Data'))
    package_path = lambda value: gallery_scene._game_path(gallery_scene._soft_package(value))
    overrides = fields.get('Materials_SoftPtr')
    parent = imported_package(document, entry.get('TemplateIndex'))
    return {
        'parent': parent[1] if parent else None,
        'mesh': package_path(fields.get('SkeletalMeshAsset_SoftPtr')),
        'materials': [package_path(item.get('Value')) for item in overrides] if overrides is not None else None,
    }


def installed_deployables(skin_id):
    """Return each gameplay deployable's installed mesh and ordered material overrides."""
    if not isinstance(skin_id, str) or not re.fullmatch(r'1042\d{3}', skin_id):
        return []
    from atelier.index import index_lookup, prefix_entries

    root = gallery_scene._cache_root()

    def build():
        cues, selected = {}, {}
        for path, _, mount in prefix_entries('Characters/1042/'):
            if mount.casefold() != _MOUNT or not (match := _CUE.fullmatch(path)):
                continue
            if not (role := _COMPONENTS.get((match[2], match[3]))):
                continue
            cues[path[:-7].casefold()] = path
            if match[1] == skin_id:
                if role in selected and selected[role].casefold() != path.casefold():
                    raise RuntimeError(f'Found more than one {role[0]} cue for costume {skin_id}.')
                selected[role] = path
        if not selected:
            return []

        packages = _extract_cues(root, cues.values())
        installed = index_lookup()

        def installed_path(path):
            if path is None:
                return None
            entry = installed.get(path.casefold() + '.uasset')
            if not entry or entry[2].casefold() != _MOUNT:
                raise RuntimeError(f'The deployable asset {path} is missing from the installed game.')
            return entry[0][:-7]

        result = []
        for role, component in _COMPONENTS.values():
            cue = selected.get((role, component))
            if not cue:
                continue
            seen, mesh, materials = set(), None, None
            while cue and cue not in seen:
                seen.add(cue)
                record = gallery_scene._cached(root, 'peni-deployable-cue-v1:' + cue,
                                               lambda: _cue_record(packages, cue, component))
                mesh = mesh or record['mesh']
                if materials is None:
                    materials = record['materials']
                if mesh and materials is not None:
                    break
                parent = record['parent']
                cue = cues.get(parent.casefold()) if parent else None
            folder = role.replace(' ', '')
            pattern = rf'Characters/1042/1042\d{{3}}/Weapons/{folder}/Meshes/SK_[^/]+_{folder}'
            if not mesh or not re.fullmatch(pattern, mesh, re.I):
                raise RuntimeError(f'Could not resolve the {role} mesh for costume {skin_id}.')
            result.append({'role': role, 'game_rel': installed_path(mesh),
                           'materials': [installed_path(path) for path in materials or ()]})
        return result

    return gallery_scene._cached(root, 'peni-deployables-v1:' + skin_id, build)
