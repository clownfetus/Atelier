"""Resolve opt-in Model Studio forms from installed Hero Gallery show actors."""

import re

from atelier.handlers import gallery_scene, meshstudio
from atelier.unreal_refs import imported_package


_CONTENT_MOUNT = 'marvel/content/marvel/'
_COMPONENT_CLASS = 'SkeletalMeshComponent'
_COMPONENT_ASSETS = ('SkeletalMeshAsset_SoftPtr', 'SkeletalMeshAsset', 'SkinnedAsset', 'SkeletalMesh')
_DAREDEVIL_LOBBY_GEAR = re.compile(
    r'^Characters/1055/1055[0-9]{3}/Weapons/ShortStick_[LR]_Lobby/Meshes/SK_WP_[^/]+$', re.I,
)
_DEADPOOL_LOBBY_GEAR = re.compile(
    r'^Characters/1057/1057[0-9]{3}/Weapons/(DesertEagle|Katana)_([LR])(?:_Lobby)?/Meshes/SK_WP_[^/]+$', re.I,
)
_AURORA_LOBBY_SWORD = re.compile(
    r'Characters/1068/1068005/Weapons/Swords/Meshes/SK_WP_1068005_Sword', re.I,
)


def _component_mesh(document, data, installed):
    paths = set()
    imports = document.get('Imports', ())
    for field in _COMPONENT_ASSETS:
        value = data.get(field)
        if isinstance(value, (list, dict)):
            path = gallery_scene._game_path(gallery_scene._soft_package(value))
        elif gallery_scene._ref(value, imports, -1).get('ClassName') == 'SkeletalMesh':
            package = imported_package(document, value)
            path = package[1] if package else None
        else:
            path = None
        if path:
            paths.add(path.casefold())
    return installed.get(next(iter(paths))) if len(paths) == 1 else None


def actor_meshes(document, actor, installed):
    """Return a proved Mesh1 and supported direct rigged attachments for a ShowBP."""
    imports, exports = document.get('Imports', ()), document.get('Exports', ())

    def record(index, kind):
        entry = gallery_scene._ref(index, exports, 1)
        cls = gallery_scene._ref(entry.get('ClassIndex'), imports, -1)
        if cls.get('ObjectName') == kind:
            return gallery_scene._properties(entry.get('Data'))
        return {}

    class_name = actor.rsplit('/', 1)[-1] + '_C'
    defaults = [(index, entry) for index, entry in enumerate(exports, 1)
                if entry.get('ObjectName') == 'Default__' + class_name
                and gallery_scene._ref(entry.get('ClassIndex'), exports, 1).get('ObjectName') == class_name]
    if len(defaults) != 1:
        return []
    owner, default = defaults[0]
    fields = gallery_scene._properties(default.get('Data'))
    body_index = fields.get('Mesh1')
    body = gallery_scene._ref(body_index, exports, 1)
    if body.get('OuterIndex') != owner or body.get('ObjectName') != 'Mesh1':
        return []
    path = _component_mesh(document, record(body_index, _COMPONENT_CLASS), installed)
    if not path:
        return []
    result = [{'name': path.rsplit('/', 1)[-1], 'game_rel': path, 'kind': 'body'}]

    actor_class = gallery_scene._properties(gallery_scene._ref(default.get('ClassIndex'), exports, 1).get('Data'))
    script = record(actor_class.get('SimpleConstructionScript'), 'SimpleConstructionScript')
    candidates = [(record(index, 'SCS_Node'), None)
                  for index in gallery_scene._properties(script.get('AllNodes')).values()]
    for name, index in fields.items():
        if re.fullmatch(r'Weapon[1-9][0-9]*', name):
            candidates.append(({}, index))

    included = {path}
    for node, direct in candidates:
        component = record(direct if direct is not None else node.get('ComponentTemplate'), _COMPONENT_CLASS)
        if not component or component.get('bHiddenInGame') or component.get('bVisible') is False:
            continue
        if any(key in component for key in ('RelativeLocation', 'RelativeRotation', 'RelativeScale3D')):
            continue
        if direct is not None:
            if component.get('AttachParent') != body_index:
                continue
            socket = component.get('AttachSocketName')
        else:
            if node.get('ParentComponentOrVariableName') != 'Mesh1':
                continue
            socket = node.get('AttachToName')
        part = _component_mesh(document, component, installed)
        attachment = meshstudio.body_attachment(part) if part else None
        # A cooked parent reference gives the target, while the supported prop's
        # own rig identifies the origin to align with it.
        if not attachment or attachment['socket'] != socket or part in included:
            continue
        included.add(part)
        row = {'name': part.rsplit('/', 1)[-1], 'game_rel': part, 'kind': 'weapon',
               'auto_equip': True, 'attachment': attachment}
        if meshstudio.is_space_corsair_head(part):
            row['preview_label'] = 'Eddie Brock head'
        result.append(row)
    return result


def _deadpool_attachment(path):
    family, side = _DEADPOOL_LOBBY_GEAR.fullmatch(path).groups()
    # The actor follows the animated position bones for both guns and back swords.
    family = 'Katana' if family.casefold() == 'katana' else 'DesertEagle'
    return {'socket': f'{side.upper()}_{family}_Pos', 'anchor': 'Align' if family == 'Katana' else 'Root'}


def _held_weapon_forms(skin_id, includes_weapon, hand=None, attachment=None):
    from atelier.handlers.costume_components import installed_components

    # The show actor can replace Mesh1 while inheriting its equipped weapon.
    grouped = {}
    for part in installed_components(skin_id, lobby=True):
        path, kind = part['game_rel'], part['kind']
        if kind == 'body' or includes_weapon(path):
            mesh = {'name': path.rsplit('/', 1)[-1], 'game_rel': path, 'kind': kind}
            if kind == 'weapon':
                mesh['auto_equip'] = True
                if hand:
                    mesh['hand'] = hand
                if attachment:
                    mesh['attachment'] = attachment(path)
            grouped.setdefault(part['shape'], {}).setdefault(kind, {})[path] = mesh
    return [{'shape': shape, 'meshes': [*parts['body'].values(), *parts.get('weapon', {}).values()]}
            for shape, parts in sorted(grouped.items(), key=lambda item: int(item[0]))
            if len(parts.get('body', {})) == 1]


def installed_forms(skin_id):
    if not isinstance(skin_id, str) or not re.fullmatch(r'[0-9]{7}', skin_id):
        return []
    from atelier.handlers.costume_components import future_foundation_source

    skin_id = future_foundation_source(skin_id) or skin_id
    # The four ShowBPs share the equipped sword. Use the same handle as
    # Gameplay and the right-hand socket declared on the parent actor.
    if skin_id in ('1071001', '1071002', '1071004', '1071005') and (forms := _held_weapon_forms(
            skin_id, lambda path: path.casefold() == meshstudio.DRACULA_GREATSWORD,
            attachment=lambda _: {'socket': 'weapon_r', 'anchor': 'GreatSword_Handle'})):
        return forms
    if skin_id in ('1022001', '1022102') and (forms := _held_weapon_forms(
            skin_id, meshstudio.is_stock_cap_shield, attachment=meshstudio.body_attachment)):
        return forms
    if skin_id.startswith('1046') and (forms := _held_weapon_forms(skin_id, meshstudio.is_adam_staff)):
        return forms
    if skin_id.startswith('1058') and (forms := _held_weapon_forms(skin_id, meshstudio.is_gambit_pole)):
        return forms
    if skin_id.startswith('1054') and (forms := _held_weapon_forms(
            skin_id, meshstudio.is_phoenix_force, attachment=meshstudio.body_attachment)):
        return forms
    if skin_id.startswith('1042') and (forms := _held_weapon_forms(
            skin_id, meshstudio.is_peni_launcher, attachment=meshstudio.body_attachment)):
        for form in forms:
            if not meshstudio.is_peni_mech(form['meshes'][0]['game_rel']):
                form['meshes'] = form['meshes'][:1]
        return forms
    if skin_id.startswith('1045') and (forms := _held_weapon_forms(skin_id, meshstudio.is_namor_trident)):
        return forms
    if skin_id.startswith('1044') and (forms := _held_weapon_forms(skin_id, meshstudio.is_blade_dagger, hand='both')):
        return forms
    if skin_id.startswith('1059') and (forms := _held_weapon_forms(
            skin_id, meshstudio.is_elsa_gun, attachment=meshstudio.body_attachment)):
        return forms
    if skin_id.startswith('1043') and (forms := _held_weapon_forms(
            skin_id, meshstudio.star_lord_gun_side, attachment=meshstudio.body_attachment)):
        return forms
    if skin_id in ('1068003', '1068005') and (forms := _held_weapon_forms(
            skin_id, _AURORA_LOBBY_SWORD.fullmatch,
            # The inherited ShowBP construction node mounts the sword on Mesh1's left-hand bone.
            attachment=lambda _: {'socket': 'weapon_l', 'anchor': 'Root'})):
        return forms
    if skin_id in ('1037003', '1037005', '1037500') and (forms := _held_weapon_forms(
            skin_id, meshstudio.magneto_ring_attachment, attachment=meshstudio.magneto_ring_attachment)):
        for form in forms:
            for part in form['meshes']:
                if part['kind'] == 'weapon':
                    part['preview_label'] = 'Halo'
        return forms
    if skin_id.startswith('1066') and (forms := _held_weapon_forms(skin_id, meshstudio.is_hood_pistol)):
        return forms
    if skin_id.startswith('1014') and (forms := _held_weapon_forms(
            skin_id, meshstudio.is_punisher_rifle, attachment=meshstudio.body_attachment)):
        return forms
    if skin_id.startswith('1041') and (forms := _held_weapon_forms(
            skin_id, meshstudio.is_winter_soldier_pistol, attachment=meshstudio.body_attachment)):
        return forms
    if skin_id.startswith('1055') and (forms := _held_weapon_forms(skin_id, _DAREDEVIL_LOBBY_GEAR.fullmatch)):
        # The show actor attaches the extended props. Preview the same short
        # club pair as Gameplay and keep the actor's props selectable.
        clubs = [part for part in meshstudio.skin_meshes(skin_id)
                 if part.get('auto_equip') and meshstudio.is_daredevil_club(part['game_rel'])]
        for form in forms:
            for part in form['meshes']:
                if part['kind'] == 'weapon':
                    part['auto_equip'] = False
            form['meshes'].extend(dict(part) for part in clubs)
        return forms
    if skin_id.startswith('1057') and (forms := _held_weapon_forms(
            skin_id, _DEADPOOL_LOBBY_GEAR.fullmatch, attachment=_deadpool_attachment)):
        return forms
    if skin_id == '1033300':
        batons = {f'characters/1033/1033300/weapons/stick_{side}/meshes/sk_wp_1033300_stick_{side}' for side in 'lr'}
        if forms := _held_weapon_forms(skin_id, lambda path: path.casefold() in batons):
            return forms
    from atelier.index import prefix_entries

    root = gallery_scene._cache_root()

    def build():
        installed = {path[:-7].casefold(): path[:-7] for path, _, mount in
                     prefix_entries(f'Characters/{skin_id[:4]}/{skin_id}/')
                     if mount.casefold().rstrip('/') == _CONTENT_MOUNT.rstrip('/') and path.lower().endswith('.uasset')}
        actors = {key.split(':', 1)[1]: row['actor'] for key, row in gallery_scene.installed_skin_index(root).items()
                  if key.startswith(skin_id + ':') and row.get('actor')}
        local = {shape: installed[actor.casefold()] for shape, actor in actors.items() if actor.casefold() in installed}
        paths = tuple(dict.fromkeys(actor + '.uasset' for actor in local.values()))
        documents = gallery_scene._installed_documents(paths) if paths else {}
        if len(documents) < len(paths):
            raise RuntimeError('The installed lobby actors could not be read.')
        forms = []
        for shape, actor in local.items():
            meshes = actor_meshes(documents.get(actor + '.uasset', {}), actor, installed)
            if meshes:
                forms.append({'shape': shape, 'meshes': meshes})
        # Recolours may inherit Mesh1 from a different costume's show actor.
        # Their models live outside the selected skin folder.
        missing = actors.keys() - {form['shape'] for form in forms}
        if missing:
            from atelier.handlers.costume_components import installed_components

            components = installed_components(skin_id, lobby=True)
            for shape in sorted(missing, key=int):
                bodies = {part['game_rel'] for part in components
                          if part['kind'] == 'body' and part['shape'] == shape}
                if len(bodies) == 1:
                    path = bodies.pop()
                    forms.append({'shape': shape, 'meshes': [
                        {'name': path.rsplit('/', 1)[-1], 'game_rel': path, 'kind': 'body'}]})
        return sorted(forms, key=lambda form: int(form['shape']))

    # Older caches can hold an empty list for costumes without a gallery map.
    forms = gallery_scene._cached(root, f'installed-lobby-forms-v4:{skin_id}', build)
    if skin_id.startswith('1032') and forms and (pet := meshstudio.squirrel_companion(skin_id, lobby=True)):
        return [{**form, 'meshes': [*(part for part in form['meshes']
                                     if not meshstudio.is_squirrel_companion(part['game_rel'])), pet]}
                for form in forms]
    return forms


def selected_form(game_rel, shape):
    """Revalidate a client's selected shape, body and eligible props for export."""
    match = re.fullmatch(r'Characters/[0-9]{4}/([0-9]{7})/.+', game_rel, re.I)
    if isinstance(shape, str) and shape.isdecimal() and match:
        for form in installed_forms(match[1]):
            if form['shape'] == shape and form['meshes'][0]['game_rel'] == game_rel:
                return form['meshes']
    raise ValueError('The chosen body does not match an installed lobby form.')
