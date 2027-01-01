# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Audit installed Gallery meshes across the roster and sample shared shader families."""

import argparse
from collections import Counter, defaultdict
from functools import partial
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.audit_gallery_materials import _report_html, browser_session, missing_packages, render_samples
from atelier.handlers.gallery_material_audit import check_rendered_bindings, collect_materials, group_materials, lobby_meshes
from atelier.storage import atomic_json


def installed_roster(entries):
    packages = defaultdict(list)
    for entry in entries:
        match = re.match(r'Characters/(\d{4})/', entry[0], re.I)
        if match:
            packages[match[1]].append(entry)
    return {hero: [list(mesh) for mesh in meshes] for hero, entries in sorted(packages.items())
            if (meshes := lobby_meshes(hero, entries))}


def shader_families(groups):
    families = {}
    for group in groups:
        shader = group['shader']
        family = families.setdefault(shader.casefold(), {
            'shader': shader, 'group_ids': [], 'findings': Counter(), 'priorities': Counter(),
            'slots': 0, 'flagged_slots': 0, 'skins': set(), 'heroes': set(),
        })
        family['group_ids'].append(group['id'])
        family['slots'] += group['slot_count']
        family['priorities'][group['priority']] += 1
        flags = set()
        for finding in group['findings']:
            if finding['level'] != 'intentional':
                family['findings'][finding['code']] += finding['count']
                flags.add(finding['code'])
        for member in group['members']:
            skin = member['skin']
            family['skins'].add(skin)
            family['heroes'].add(skin[:4])
            family['flagged_slots'] += int(any(code in flags for code in member['findings']))
    for family in families.values():
        family['heroes'] = sorted(family['heroes'])
        family['skins'] = sorted(family['skins'])
    return sorted(families.values(), key=lambda family: (-max(family['priorities']), -family['flagged_slots'], family['shader']))


def representative_families(groups, limit, include=()):
    """Choose meshes by uncovered family findings, with exact signatures as a tie-breaker."""
    candidates = defaultdict(set)
    signature_for = defaultdict(set)
    diagnostic_weights = {}
    priority = {'missing': 3, 'unsupported': 2, 'review': 1}
    for group in groups:
        diagnoses = {finding['code']: priority[finding['level']] for finding in group['findings']
                     if finding['level'] in priority}
        family = group['shader'].casefold()
        for code, severity in diagnoses.items():
            key = family, code
            diagnostic_weights[key] = max(diagnostic_weights.get(key, 0), severity * severity)
        for member in group['members']:
            model = member['skin'], member['mesh']
            candidates[model].update((family, code) for code in member['findings'] if code in diagnoses)
            if group['priority'] and any(code in diagnoses for code in member['findings']):
                signature_for[model].add(group['id'])

    covered, signatures, selected, heroes = set(), set(), [], set()

    def select(options):
        model = min(options, key=lambda key: (
            -sum(diagnostic_weights[diagnosis] for diagnosis in candidates[key] - covered),
            -len(signature_for[key] - signatures), key[0][:4] in heroes, key,
        ))
        covered.update(candidates.pop(model))
        signatures.update(signature_for[model])
        selected.append(model)
        heroes.add(model[0][:4])

    for skin in include:
        options = [key for key in candidates if key[0] == skin]
        if options and len(selected) < limit:
            select(options)
    while len(selected) < limit:
        options = [key for key in candidates if candidates[key] - covered or signature_for[key] - signatures]
        if not options:
            break
        select(options)
    return selected


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _inventory(directory, hero, meshes, source, reuse):
    from atelier import import_server

    path = directory / f'{hero}.json'
    inventory = _read(path) if reuse and path.is_file() else {}
    if (inventory.get('hero'), inventory.get('source'), inventory.get('meshes')) == (hero, source, meshes) and not inventory.get('errors'):
        return inventory
    rows, errors = collect_materials(meshes, partial(print, flush=True))
    if import_server.source_version() != source:
        raise RuntimeError('The installed game changed during the audit.')
    inventory = {'hero': hero, 'source': source, 'meshes': meshes, 'rows': rows, 'errors': errors}
    atomic_json(str(path), inventory, ensure_ascii=False)
    return inventory


def _report(output, source, roster, rows, errors, render_limit, include, reference):
    catalogue = _read(ROOT / 'gui/catalogue.json')['entries']
    heroes = {hero: catalogue.get(hero, {}).get('name') or hero for hero in roster}
    names = {skin: f'{heroes[entry["hero"]]} · {entry["name"]}' for skin, entry in catalogue.items()
             if entry.get('kind') == 'skin' and entry.get('hero') in heroes}
    meshes = [pair for members in roster.values() for pair in members]
    for skin, _ in meshes:
        names.setdefault(skin, f'{heroes[skin[:4]]} · {skin}')

    with browser_session() as (page, base):
        page.goto(base + '/__audit')
        # Keep both hair sections from a mesh in one probe call, with small IPC frames.
        mesh_rows = defaultdict(list)
        for row in rows:
            mesh_rows[row['skin'][:4]].append(row)
        for chunk in mesh_rows.values():
            probes = page.evaluate("async rows => (await import('/__audit_probe.js')).probeMaterials(rows)", chunk)
            for row, preview in zip(chunk, probes, strict=True):
                row['preview'] = preview
        missing_packages(rows)
        groups = group_materials(rows)
        examples = representative_families(groups, render_limit, include)
        if reference:
            available = set(map(tuple, meshes))
            examples = [tuple(pair) for pair in reference['representatives'] if tuple(pair) in available][:render_limit]
        print(f'{len(roster)} heroes, {len(meshes)} meshes, {len(rows)} slots, {len(groups)} input groups, '
              f'{len(examples)} representative models', flush=True)
        atomic_json(str(output / 'plan.json'), {'hero_names': heroes, 'source': source, 'skin_names': names,
                    'representatives': examples, 'families': shader_families(groups), 'groups': groups}, ensure_ascii=False)
        captures = render_samples(page, base, examples, names, output)
        check_rendered_bindings(rows, captures)
        groups = group_materials(rows)

    return {'hero': 'all', 'hero_names': heroes, 'source': source, 'meshes': meshes, 'skin_names': names,
            'catalogue_without_mesh': sorted(set(names) - {skin for skin, _ in meshes}), 'slot_count': len(rows),
            'errors': errors, 'groups': groups, 'families': shader_families(groups), 'captures': captures,
            'representatives': examples}


def main():
    from atelier import import_server
    from atelier.index import prefix_entries

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path, help='Directory for HTML, JSON and screenshots')
    parser.add_argument('--inventory-dir', type=Path, help='Directory for per-hero inventory checkpoints')
    parser.add_argument('--reuse-inventory', action='store_true', help='Reuse verified installed-build checkpoints')
    parser.add_argument('--render-limit', type=int, default=12, help='Maximum number of models to sample, or 0 for bindings only')
    parser.add_argument('--include-skin', action='append', default=[], help='Give this installed skin a render slot')
    parser.add_argument('--same-renders-as', type=Path, help='Use the render plan from an earlier roster report')
    args = parser.parse_args()
    if args.render_limit < 0 or (args.same_renders_as and args.include_skin):
        parser.error('Use a nonnegative render limit and choose either explicit skins or an earlier render plan.')
    output = args.out.resolve()
    inventory_dir = (args.inventory_dir or output / 'inventory').resolve()
    inventory_dir.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)

    roster = installed_roster(prefix_entries('Characters/'))
    if not roster:
        parser.error('The installed game index contains no Gallery lobby meshes.')
    source = import_server.source_version()
    reference = _read(args.same_renders_as) if args.same_renders_as else None
    if reference and (reference.get('source') != source or 'representatives' not in reference):
        parser.error('The render plan must be a roster report for this installed game build.')
    rows, errors = [], []
    for position, (hero, meshes) in enumerate(roster.items(), 1):
        inventory = _inventory(inventory_dir, hero, meshes, source, args.reuse_inventory)
        rows.extend(inventory['rows'])
        errors.extend(inventory['errors'])
        print(f'Inventoried {position}/{len(roster)} heroes · {hero} · {len(inventory["rows"])} slots', flush=True)
    report = _report(output, source, roster, rows, errors, args.render_limit, args.include_skin, reference)
    if import_server.source_version() != source:
        raise RuntimeError('The installed game changed during the audit.')
    atomic_json(str(output / 'report.json'), report, indent=2, ensure_ascii=False)
    (output / 'report.html').write_text(_report_html(report), encoding='utf-8')
    print(output / 'report.html', flush=True)


if __name__ == '__main__':
    try:
        main()
    finally:
        from atelier import import_server
        import_server.shutdown()
