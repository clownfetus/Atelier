# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Match edited inputs across two forms using exact cooked slot identities."""
from collections import defaultdict
import re

from atelier import jobs
from atelier.handlers import costume_textures


def _key(row):
    # Keep the entire folder, rig, slot spelling and number. A similar material
    # name on a different weapon is never evidence that it is the same surface.
    return row['kind'], row['mesh'].removesuffix('_Lobby'), row['slot']


def _cell(slot, param, view, edits):
    path = slot['textures'].get(param) if param else slot['material']
    if not path:
        return None
    return dict(kind=slot['kind'], mesh=slot['mesh'], slot=slot['slot'], slotIndex=slot['slotIndex'],
                material=slot['material'], shape=slot.get('shape'), view=view,
                textureSlot=param, gameRel=path, fileType='texture' if param else 'material',
                edited=path in edits)


def _paired_slots(sides):
    """Pair exact slot names first, then the same positional material on a Lobby mesh."""
    groups = defaultdict(lambda: defaultdict(list))
    for side, result in sides.items():
        for row in result['slots']:
            copies = groups[_key(row)][side]
            if row not in copies:
                copies.append(row)
    # The default suit uses Equip_02 / Equip in Gameplay, but Equip04 /
    # Equip03 in Lobby. Accept only a unique, matching mesh, slot index and
    # complete package path with the authored Lobby directory removed.
    def positional(row):
        material = row['material'].replace('/Materials/Lobby/', '/Materials/')
        return _key(row)[:2] + (row['slotIndex'], material)

    remaining = defaultdict(lambda: defaultdict(list))
    for key, pair in groups.items():
        if len(pair) == 1:
            side, copies = next(iter(pair.items()))
            if len(copies) == 1:
                remaining[positional(copies[0])][side].append(key)
    for pair in remaining.values():
        if len(pair['gameplay']) == len(pair['lobby']) == 1:
            [a], [b] = pair['gameplay'], pair['lobby']
            groups[a]['lobby'] = groups.pop(b)['lobby']
    return groups


def compare(gameplay, lobby, edits):
    sides = {'gameplay':gameplay, 'lobby':lobby}
    groups = _paired_slots(sides)
    rows, covered = [], set()
    for (_, mesh, label), pair in sorted(groups.items()):
        all_slots = pair['gameplay'] + pair['lobby']
        params = {param for slot in all_slots for param, path in slot['textures'].items() if path in edits}
        if any(slot['material'] in edits for slot in all_slots):
            params.add(None)
        for param in sorted(params, key=lambda p: p or ''):
            entries = {}
            for side, slots in pair.items():
                entries[side] = [cell for slot in slots if (cell := _cell(slot, param, side, edits))]
                covered.update(cell['gameRel'] for cell in entries[side] if cell['edited'])
            a, b = entries['gameplay'], entries['lobby']
            if any(len(pair[side]) > 1 for side in sides):
                # Multiple authored shapes can have different overrides. Keep
                # all their exact links without selecting a default by position.
                status = 'unknown'
            elif not a or not b:
                other = 'gameplay' if not a else 'lobby'
                status = 'unknown' if sides[other]['partial'] else 'missing'
            elif a[0]['gameRel'] == b[0]['gameRel']:
                status = 'shared'
            else:
                status = 'separate'
            rows.append(dict(mesh=mesh, slot=label, parameter=param, status=status, **entries))
    return dict(rows=rows, covered=sorted(covered), unmatched=sorted(set(edits)-covered),
                partial=[side for side, result in sides.items() if result['partial']])


def _material_decisions(skin, rows):
    """Keep positional suggestions informational and recheck named surface pairs together."""
    from atelier import asset_evidence
    from atelier.handlers import material_pairing

    pending = []
    for row in rows:
        if row['parameter'] is not None:
            continue
        jobs.checkpoint()
        status = row['status']
        if status == 'separate':
            a, b = row['gameplay'][0], row['lobby'][0]
            if a['slot'] == b['slot'] and material_pairing.eligible(a['gameRel']):
                pending.append((row, (a, b)))
                continue
            row['status'] = status = 'unknown'
        reason = {'shared': 'One material affects both forms.',
                  'missing': 'The other form has no matching material.',
                  'unknown': 'A named surface could not be verified in both forms.'}[status]
        row['pair_decision'] = dict(action='block', code=status, reason=reason, target=None,
                                    inspectable=False, recovery='Check the visible sections in Model Studio.')

    if pending:
        forms = ('gameplay', 'lobby')
        stock = asset_evidence.recent_snapshot(skin, forms)
        if stock is None:
            stock = asset_evidence.snapshot(skin, forms, generation=asset_evidence.generation())
        decisions = material_pairing.check_coverage(stock, [cells for _, cells in pending])
        for (row, _), result in zip(pending, decisions, strict=True):
            row['pair_decision'] = result
            if not result['inspectable']:
                row['status'] = 'unknown'


def coverage(skin):
    from atelier.web.browse import all_imported
    if not isinstance(skin, str) or not re.fullmatch('[0-9]{7}', skin):
        raise ValueError('Choose a costume or enter its seven-digit ID.')
    edits = {row['game_rel'] for row in all_imported() if row['file_type'] in ('texture', 'material')}
    sides = []
    for i, side in enumerate(('gameplay', 'lobby')):
        jobs.checkpoint()
        jobs.progress('Checking ' + side.title() + ' surfaces…', i, 2, live_only=True)
        sides.append(costume_textures.find(skin, side, project_slots=True))
    result = compare(*sides, edits)
    issues = [dict(issue, view=view) for view, side in zip(('gameplay', 'lobby'), sides)
              for issue in side.get('issues', ())]
    if issues:
        result['issues'] = issues
    _material_decisions(skin, result['rows'])
    return dict(ok=True, skin_id=skin, **result)
