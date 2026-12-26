"""Pair a material by installed surface and exact authored inputs.

Only the stock reader attests to actors, slots and sections. A project or model
selection can veto that evidence, never supply it. The pure decision below is
shared by editor discovery, proposed changes, publication and Review mod.
"""
import re

from atelier import config
from atelier.asset_records import PairContext, PairDecision, Snapshot

_FORMS = ('gameplay', 'lobby')
_MOUNT = 'Marvel/Content/Marvel/'
_MASTER = 'Characters/Common/Materials/M_Common_Body'
_TINT = ('vector', 'BaseTint', 'GlobalParameter', -1)
_SEPARATE = 'Save Gameplay alone or inspect the Lobby material separately.'
_REFRESH = 'Refresh the game index and check both forms again.'


def _costume(path):
    parts = config.validate_game_rel(path)
    if ('\\' not in path and len(parts) >= 4 and parts[0] == 'Characters'
            and re.fullmatch('[0-9]{7}', parts[2]) and parts[1] == parts[2][:4]):
        return parts[2]
    return None


def eligible(game_rel):
    """Cheap discovery filter only. Never infer a destination from the path."""
    try:
        parts = game_rel.split('/')
        return bool(_costume(game_rel) and {'Material', 'Materials'}.intersection(parts[3:-1])
                    and parts[-1].startswith('MI_') and '.' not in parts[-1]
                    and all(p.casefold() != 'lobby' for p in parts))
    except (AttributeError, ValueError):
        return False


class _Blocked(Exception):
    def __init__(self, code, reason, recovery=_SEPARATE, target=None):
        self.decision = PairDecision('block', code, reason, target, recovery)


def _package(stock, path):
    """Require a single exact main-content winner and a current reverse record."""
    assets = [a for a in stock.assets if a.path.casefold() == path.casefold()]
    refs = [r for r in stock.references if r.path.casefold() == path.casefold()]
    if len(assets) != 1 or len(refs) != 1:
        raise _Blocked('package', 'A required package or its users could not be identified.', _REFRESH)
    asset, ref = assets[0], refs[0]
    config.validate_game_rel(path)
    if (asset.path != path or asset.mount != _MOUNT or asset.ext != '.uasset' or '\\' in path
            or len(config.validate_game_rel(asset.container)) != 1 or not asset.container.lower().endswith('.utoc')
            or not re.fullmatch('[0-9a-f]{64}', asset.digest) or not re.fullmatch('[0-9a-f]{16}', asset.package_id)
            or any(a is not asset and a.package_id == asset.package_id for a in stock.assets)):
        raise _Blocked('identity', 'The installed package identity is uncertain.', _REFRESH)
    if (ref.path != path or ref.generation != stock.generation or ref.outcome != 'complete' or ref.issues
            or any(i.path == path for i in stock.issues)):
        raise _Blocked('references', 'The installed package or its users could not be verified.', _REFRESH)
    return asset, ref.importers


def _visible(stock, row):
    """One named, visible imported body slot with unambiguous LOD use."""
    if (row.confidence != 'verified' or not row.proof or row.via != 'imports'
            or row.kind != 'body' or row.component != ('Mesh' if row.form == 'gameplay' else 'Mesh1')
            or not row.shape or not row.slot or row.slot.casefold() == 'none'
            or type(row.slot_index) is not int or row.slot_index < 0 or row.material != row.default
            or any(_costume(p) != stock.skin_id for p in (row.actor, row.mesh, row.material))):
        raise _Blocked('binding', 'The installed actor, material or visible slot is unverified.')
    levels = set()
    for lod, section, original, effective in row.sections:
        if (lod in levels or effective != row.slot_index
                or any(type(i) is not int or i < 0 for i in (lod, section, original, effective))):
            raise _Blocked('section', 'The same slot does not identify a unique surface at each detail level.')
        levels.add(lod)
    if 0 not in levels:
        raise _Blocked('section', 'The original surface has no visible section.')
    for other in stock.bindings:
        if other is row:
            continue
        if row.material in (other.default, other.material):
            raise _Blocked('uses', 'More than one surface uses this material.')
        if other.mesh == row.mesh and (
                other.slot_index == row.slot_index or other.slot.casefold() == row.slot.casefold()
                or {s[:2] for s in row.sections}.intersection(s[:2] for s in other.sections)):
            raise _Blocked('ambiguous', 'The installed slot or its geometry is shared between parts.')


def _surface(stock, source, context):
    if (stock.outcome != 'complete' or sorted(stock.forms) != list(_FORMS)
            or not re.fullmatch('[0-9a-f]{64}', stock.generation)):
        raise _Blocked('incomplete', 'Both installed forms could not be checked.', _REFRESH)
    if not eligible(source) or _costume(source) != stock.skin_id:
        raise _Blocked('source', 'Choose a Gameplay material from this costume.')
    if context.issues:
        error = context.issues[0]
        raise _Blocked(error.code, error.reason, error.recovery)
    sources = [r for r in stock.bindings if r.form == 'gameplay' and r.material == source]
    if len(sources) != 1:
        raise _Blocked('source', 'This material does not identify one installed Gameplay surface.')
    a = sources[0]
    if ((context.mesh and context.mesh != a.mesh) or (context.shape and context.shape != a.shape)
            or (context.slot_index is not None and (type(context.slot_index) is not int
                                                    or context.slot_index != a.slot_index))):
        raise _Blocked('selection', 'The selected section no longer matches this Gameplay material.',
                       'Select the visible section again.')
    # Slot numbers and section numbers can change across forms. The named
    # surface is only a candidate until *both* occurrences pass every check.
    targets = [r for r in stock.bindings if r.form == 'lobby' and r.kind == a.kind
               and r.slot == a.slot and r.mesh.removesuffix('_Lobby') == a.mesh and r.shape == a.shape]
    if len(targets) != 1:
        raise _Blocked('counterpart', 'There is no unique Lobby surface with this slot and shape.')
    b = targets[0]
    if a.material == b.material:
        raise _Blocked('shared', 'Both forms use one material. Editing it can affect both forms.',
                       'Check the shared material before saving once.')
    if a.mesh == b.mesh or a.actor == b.actor or a.material.casefold() == b.material.casefold():
        raise _Blocked('alias', 'The two forms do not identify distinct packages.')
    for row in (a, b):
        _visible(stock, row)
        _package(stock, row.actor)
        _, users = _package(stock, row.material)
        _, mesh_users = _package(stock, row.mesh)
        if users != (row.mesh,) or any(_costume(p) != stock.skin_id for p in mesh_users):
            raise _Blocked('users', 'Another or unknown package may use the material or its mesh.',
                           'Check the affected users before editing one form.')
    return a, b


def resolve_pair(snapshot: Snapshot, source: str, context: PairContext, changed_keys) -> PairDecision:
    """No I/O or project reads. An allowed result alone is never a write ticket."""
    try:
        a, b = _surface(snapshot, source, context)
        for row in (a, b):
            if (row.material, row.mesh) not in context.owners:
                raise _Blocked('ownership', 'The material or mesh has unverified users.', _REFRESH)
        inputs = []
        for row in (a, b):
            records = [i for i in context.inputs if i.path == row.material]
            if len(records) != 1 or not records[0].proof:
                raise _Blocked('input', 'An original material could not be verified.', _REFRESH)
            inputs.append(records[0])
        left, right = inputs
        if left.master != _MASTER or right.master != _MASTER:
            raise _Blocked('master', 'The surfaces match, but their shader inputs cannot be transferred.',
                           target=b.material)
        if not left.base_colour or left.base_colour != right.base_colour:
            raise _Blocked('texture', 'The surfaces do not have the same verified BaseColor texture.',
                           target=b.material)
        for path in (_MASTER, left.base_colour):
            _, users = _package(snapshot, path)
            if a.material not in users or b.material not in users:
                raise _Blocked('inputs', 'The installed imports do not confirm the material inputs.', _REFRESH)
        for record in inputs:
            if [key for key in record.parameters if key[1].casefold() == 'basetint'] != [_TINT]:
                raise _Blocked('parameter', 'BaseTint is missing, repeated or assigned to a different layer.',
                               target=b.material)
        if any(key != _TINT for key in changed_keys):
            raise _Blocked('unsupported', 'Only the RGB channels of BaseTint can be verified for both forms.',
                           target=b.material)
        return PairDecision('allow', 'verified', 'Both forms use the same named surface and BaseTint inputs.',
                            b.material)
    except _Blocked as error:
        return error.decision
    except (AttributeError, IndexError, TypeError, ValueError):
        return PairDecision('block', 'invalid', 'The surface evidence is incomplete.', recovery=_REFRESH)
