# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Model Studio discovery and exact glTF -> cooked material-slot identities.

Names in a decoded glTF are slot labels, not necessarily material asset names.
Resolve through the cooked mesh's import table before reading a material or
offering an export edit. Ambiguous labels remain viewable but cannot be hidden.
"""
import os
import re
import struct
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from atelier import config, jobs

MESH_SKIP = re.compile(r"skeleton|physics|collision|ctrlrig|shell|_lobby|lobby_|_vfx|vfxmesh|_lod|_deathcloth$", re.I)
_NON_PREVIEW_MESH = re.compile(r"(?:^|_)(?:pa|fa|1p|fpp|fpphands)(?:_|$)", re.I)
_PROP_PATH = re.compile(r"(?:^|/)(?:emote|mvp|bullet\w*|projectile\w*|turret\w*|effects?|vfx|summons?|minions?|pets?|demon)(?:/|$)", re.I)
# Some costumes use a singular Weapon directory at the costume root.
_WEAPON_PATH = re.compile(r"/weapons/|^Characters/\d{4}/\d{7}/weapon/", re.I)
# Capwolf stores its full human transformation mesh beside its shield in Weapons.
# This is a selectable body form, not equipment to attach over the current body.
_BODY_FORM_PATH = re.compile(r"/weapons?/caption/meshes/", re.I)
# These ability/body-part rigs live under Weapons but are not held equipment.
# Keep them selectable; attaching one automatically can dwarf the body and camera.
_OPTIONAL_WEAPON = re.compile(
    r"(?:^|_)(?:DevouringSymbiote(?:_Hand)?|SpikedTentacles|Head|Plane\d*|1061\d{3}_Claw(?:01)?|1032\d{3}_Arm)(?:_|$)",
    re.I,
)
# Weapons folders also contain summons, walls, portals and effects. Keep these
# available for replacement/inspection without putting one into a hand on open.
_HELD_WEAPON = re.compile(r"weapon|sword|blade|dagger|katana|gun|rifle|pistol|deserteagle|cannon|launcher|hammer|spear|trident|axe|shield|bow|staff|wand|pole|rod|baton|stick|nunchaku|scepter|sickle|claw|slingshot|(?:^|_)arm$", re.I)
_WEAPON_PROP = re.compile(r"container|floating|railgun|missile|projectile|bullet|tentacle|spear.?tie|spiderleg|(?:^|_)line(?:_|$)", re.I)
_GAMBIT_POLE = re.compile(
    r'^Characters/1058/1058[0-9]{3}/Weapons/Pole/Meshes/SK_WP_1058[0-9]{3}_Pole$', re.I,
)
BLADE_SHARED_DAGGER_SKINS = {'1044301', '1044302'}
_NAMOR_SHARED_TRIDENT_SKINS = frozenset({'1045500', '1045501', '1045502', '1045503'})

DRACULA_GREATSWORD = 'characters/1071/1071001/weapons/sword/meshes/sk_wp_1071001_sword'
_SHARED_SHOW_WEAPONS = {
    '1071002': DRACULA_GREATSWORD,
    '1067002': 'characters/1067/1067001/weapons/necrosword02/meshes/sk_wp_1067001_sword',
}
_PENI_LAUNCHER = re.compile(r'Characters/1042/(1042\d{3})/Weapons/Launcher_([LR])/Meshes/SK_WP_\1_Launcher_\2', re.I)
_DEADPOOL_STOCK_PISTOL_BODIES = frozenset(
    f'characters/1057/{skin}/meshes/sk_1057_{skin}' for skin in ('1057102', '1057301', '1057800')
)
_WIDOW_STOCK_BATONS = frozenset(
    f'characters/1033/1033001/weapons/stick_{side}/meshes/sk_wp_1033001_stick_{side}' for side in 'lr'
)
_WIDOW_WHITE_SUIT_BATONS = frozenset(
    f'characters/1033/1033800/weapons/stick_{side}/meshes/sk_wp_1033800_stick_{side}_anim' for side in 'lr'
)
_DAREDEVIL_CLUB = re.compile(
    r'^Characters/1055/(1055[0-9]{3})/Weapons/ShortStick_([LR])/Meshes/SK_WP_\1_ShortStick_\2(?:_Merged)?$', re.I,
)
_DAREDEVIL_SHARED_WEAPON_DYES = frozenset(f'105510{variant}' for variant in range(5))
_DAREDEVIL_STOCK_WEAPON_DYE = re.compile(
    r'^Characters/1055/1055001/Weapons/Nunchaku_L/Materials/(?:Lobby/)?MI_WP_1055001_Nunchaku_L_Weapons_(01|03)$',
    re.I,
)
_ELSA_GUN = re.compile(
    r'^Characters/1059/(1059\d{3})/Weapons/(ElephantGun|ShotGun)/Meshes/SK_WP_\1_\2(?:_Merged)?$', re.I,
)
_STAR_LORD_GUN = re.compile(
    r'Characters/1043/1043\d{3}/Weapons/Gun(?:_[LR])?/Meshes/SK_WP_(?:1043_)?1043\d{3}_Gun(?:_([LR]))?(?:_Lobby)?',
    re.I,
)
_PANTHER_SOVEREIGN_BODY = 'Characters/1026/1026301/Meshes/SK_1026_1026301'
_MAGNETO_RING = re.compile(
    r'Characters/1037/(?:1037001/Weapons/Ring/Meshes/SK_WP_1037001_Ring(?:_Lobby)?'
    r'|1037003/Weapon/Ring/Meshes/SK_WP_1037003_Ring)', re.I,
)
_NIGHTCRAWLER_SWORD = re.compile(
    r'Characters/1068/(106800[35])/Weapons/Swords/Meshes/SK_WP_\1_Sword', re.I,
)
_HOOD_PISTOL = re.compile(
    r'Characters/1066/(1066\d{3})/Weapons/Gun_([LR])/Meshes/SK_WP_\1_Gun_\2', re.I,
)
_HOOD_DEMON = re.compile(
    r'Characters/1066/(1066\d{3})/Weapons/FirearmsDevil/Meshes/SK_WP_\1_FirearmsDevil', re.I,
)
_HOOD_HUMAN = re.compile(r'Characters/1066/(1066\d{3})/Meshes/SK_1066_\1(?:_Lobby)?', re.I)
_HOOD_FOREARM_SLOTS = {
    'mi_wp_1066001_longgun_mesh_01': '01',
    'mi_wp_1066001_longgun_mesh_02': '02',
    'mi_wp_1066_1066300_weapon_03': '02',
    'mi_wp_1066_1066300_weapon_04': '05',
}
_PUNISHER_RIFLE = re.compile(
    r'Characters/1014/(1014\d{3})/Weapons/ElectronGun/Meshes/SK_(?:WP_)?\1_ElectronGun(?:_Lobby)?', re.I,
)
_WINTER_SOLDIER_PISTOL = re.compile(
    r'Characters/1041/(1041\d{3})/Weapons/BoltsGun/Meshes/SK_WP_\1_BoltsGun', re.I,
)
_THOR_SEPARATE_WEAPONS = re.compile(
    r'Characters/1039/1039\d{3}/Weapons/(Hammer|Spear)/Meshes/SK_WP_1039\d{3}_\1', re.I,
)
_BANNER_HANDGUN = re.compile(
    r'^Characters/1011/(1011\d{3})/Weapons/(?:10110/)?HandGun/(?:Meshes/)?SK_(?:WP_)?\1_HandGun$', re.I,
)
_PUNK_RAGE_HANDGUN = 'characters/1011/1011500/weapons/handgun/meshes/sk_1011500_handgun'
_FROZEN_DEMON_CHAIN = re.compile(
    r'^Characters/1029/1029301/Weapons/SwordChain/Meshes/(10290|10291)/SK_WP_\1_1029301_SwordChain$', re.I,
)
_EMMA_ABILITY_PART = re.compile(
    r'^Characters/1053/1053303/(?:Meshes/Body_VFX/SK_WP_1053303_Hand2|'
    r'Weapons/Lobby/Weapon/Meshes/SK_WP_1053303_Weapon2?)$', re.I,
)
_SPACE_CORSAIR_HEAD = re.compile(
    r'Characters/1035/1035303/Weapons/Head/Meshes/SK_WP_1035303_Head(?:_Inner)?', re.I,
)
_MANUAL_WEAPONS = {
    # Loki's standing actor keeps DaggerMesh hidden until Backstab.
    *(f'characters/1016/{skin}/weapons/dagger/meshes/sk_{skin}_dagger'
      for skin in ('1016001', '1016302', '1016501')),
    *(f'characters/1016/{skin}/weapons/dagger/meshes/sk_wp_{skin}_dagger'
      for skin in ('1016002', '1016300', '1016301', '1016500', '1016502', '1016504', '1016507')),
    # Doctor Strange's spell arms are only posed by the ability animation.
    'characters/1018/1018501/weapons/arm/meshes/sk_wp_1018501_arm',
    # Elsa's breath gun is a show effect; the two carried guns fit the artwork.
    'characters/1059/1059001/weapons/breathgun/meshes/sk_wp_1059001_breathgun',
    # Devil Dinosaur gains these cannons when Primal Punishment activates.
    *(f'characters/1062/1062001/weapons/gun_{side}/meshes/sk_wp_1062001_gun_{side}' for side in 'lr'),
    # Iron Samurai's MVP animation uses this separate polearm.
    'characters/1034/1034505/weapons/weapon/meshes/sk_wp_1034505_weapon',
    # Separate left-arm rig for the No Way Home lobby reveal.
    'characters/1036/1036800/weapons/arm/meshes/sk_wp_1036800_arm',
    # Black Panther's Spear Toss prop is used for the ability pose.
    'characters/1026/1026001/weapons/sk_wp_1026001_weapon/meshes/sk_wp_1026001_weapon',
    # Amethyst Abyss uses integrated swords on both forms. The detached
    # human sword and reveal shield are available for manual inspection.
    'characters/1029/1029002/weapons/weapon/meshes/sk_wp_1029002_weapon',
    'characters/1029/1029002/weapons/hovertofull/shield/meshes/sk_wp_1029002_shield',
    # Bed-Stuy's entrance uses a utility pole. The standing body has its bow.
    'characters/1021/1021302/weapons/hovertofull/utilitypole/meshes/sk_wp_1021302_utilitypole001',
    # Jingle Belle's slingshot belongs to the entrance alongside the gifts.
    'characters/1065/1065002/weapons/hovertofull/slingshot/meshes/sk_1065002_slingshot001',
    # The standing clip uses the left-hand sword. Sword02 is a combat prop.
    *(f'characters/1068/{skin}/weapons/sword02/meshes/sk_wp_{skin}_sword02' for skin in ('1068003', '1068005')),
    _PUNK_RAGE_HANDGUN + '_01',
    # Green Scar's gameplay actor equips Banner's handgun. Hulk's scene props are optional.
    *(f'characters/1011/1011501/weapons/10111/{prop}/meshes/sk_wp_1011501_{prop}'
      for prop in ('axe', 'hammer', 'shield', 'sword01')),
    # These wall variants are ability meshes, despite their weapon suffix.
    'characters/1027/1027303/weapons/ironwoodenwall/meshes/sk_eqpt_1027303_ironwoodenwall_weapon',
    'characters/1027/1027303/weapons/woodewall/meshes/sk_eqpt_1027303_woodewall_weapon_02',
    # Gorr's standing rigs already hold Necrosword01. The separate sword and
    # sickle belong to his abilities.
    'characters/1067/1067001/weapons/necrosword02/meshes/sk_wp_1067001_sword',
    'characters/1067/1067001/weapons/sickle/meshes/sk_wp_1067001_sickle',
    'characters/1067/1067300/weapons/necrosword02/meshes/sk_wp_1067300_sword',
    'characters/1067/1067300/weapons/sickle/meshes/sk_wp_1067300_sickle',
    # Magneto uses the detached cannon as an ability prop.
    'characters/1037/1037001/weapons/powerfulironccannon/meshes/sk_wp_1037001_powerfulironccannon',
    # The Doomsday standing actor inherits a hidden sword and wears the ring.
    'characters/1037/1037003/weapon/sword/meshes/sk_wp_1037003_sword',
    # Moon Knight holds the crescents integrated into his body mesh.
    'characters/1030/1030001/weapons/emotes/scepter/meshes/sk_wp_10305032100_scepter',
    'characters/1030/1030001/weapons/moonblade/meshes/sk_wp_1030001_moonblade',
    # Fear Itself's hammer belongs to its entrance and MVP animations.
    'characters/1051/1051504/weapons/weapon/meshes/sk_wp_1051504_weapon',
    # Galactic Wings animates this fragment mesh during its Lobby entrance.
    'characters/1020/1020300/weapons/weapon01/meshes/sk_wp_1020300_weapon01',
}


def is_stock_cap_shield(game_rel):
    return game_rel.casefold() == 'characters/1022/1022001/weapons/shield/meshes/wp_1022001_shield'


def is_nightcrawler_sword(game_rel):
    return bool(_NIGHTCRAWLER_SWORD.fullmatch(game_rel))


def body_attachment(game_rel):
    if is_nightcrawler_sword(game_rel):
        # Both tabs use the ShowBP standing clip with the same body socket.
        return {'socket': 'weapon_l', 'anchor': 'Root'}
    if is_stock_cap_shield(game_rel):
        # The stock ShowBP places the component here, above the left hand.
        return {'socket': 'wp_con_l_pos', 'anchor': 'Shield_Root'}
    if is_phoenix_force(game_rel) or is_squirrel_companion(game_rel):
        return {'socket': 'root', 'anchor': 'root'}
    if side := star_lord_gun_side(game_rel):
        # The clip animates the gun within its weapon root, which seats in the hand.
        return {'socket': f'weapon_{side.lower()}', 'anchor': 'Weapon_Root'}
    if is_punisher_rifle(game_rel):
        return {'socket': 'weapon_r', 'anchor': 'ElectronGun_Root'}
    if is_winter_soldier_pistol(game_rel):
        # The paired standing clip animates the gun around its authored grip.
        return {'socket': 'weapon_r', 'anchor': 'BoltsGun_Align'}
    if launcher := _PENI_LAUNCHER.fullmatch(game_rel):
        # The show actor mounts these to the mech's upper-arm armour bones.
        side = launcher[2].upper()
        return {'socket': f'{side}_Armor_C_pos', 'anchor': f'{side}_Sot_Armor_Root'}
    if chain := _FROZEN_DEMON_CHAIN.fullmatch(game_rel):
        # The costume actors attach the chain to the weapon already rigged on each body.
        rig = 'Magik' if chain[1] == '10290' else 'Darkchylde'
        return {'socket': 'Sword_WeaponHandle', 'anchor': f'{rig}_WP_301_Root'}
    gun = _ELSA_GUN.fullmatch(game_rel)
    if gun:
        # Match the inherited weapon components on 1059001_ShowBP.
        side = 'l' if gun[2].casefold() == 'elephantgun' else 'r'
        return {'socket': f'weapon_root_{side}', 'anchor': 'Root'}
    # The Spider-Oni mask's eye rig lives under Weapons. Its Mask origin is
    # authored for the body's identity head_Socket on both costume skeletons.
    if game_rel.casefold() == 'characters/1036/1036300/weapons/eye/meshes/sk_wp_1036300_eye':
        return {'socket': 'head', 'anchor': 'Mask'}
    if is_space_corsair_head(game_rel):
        # Both costume actors mount the Eddie Brock mesh at the head bone.
        return {'socket': 'head', 'anchor': 'Head_Root'}
    return None


def is_space_corsair_head(game_rel):
    return bool(_SPACE_CORSAIR_HEAD.fullmatch(game_rel))


def is_adam_staff(game_rel):
    return bool(re.fullmatch(r'Characters/1046/1046[0-9]{3}/Weapons/(?:Wand|Trident)/Meshes/SK_[^/]+',
                             game_rel, re.I))


def is_gambit_pole(game_rel):
    return bool(_GAMBIT_POLE.fullmatch(game_rel))


def is_phoenix_force(game_rel):
    return bool(re.fullmatch(
        r'Characters/1054/(1054\d{3})/Weapons/PhoenixVFX/Meshes/SK_WP_\1_PhoenixVFX_Lobby', game_rel, re.I))


def star_lord_gun_side(game_rel):
    match = _STAR_LORD_GUN.fullmatch(game_rel)
    return (match[1] or 'R').upper() if match else None


def magneto_ring_attachment(game_rel):
    if _MAGNETO_RING.fullmatch(game_rel):
        return {'socket': 'WP_Ring', 'anchor': 'Magneto_Ring_root'}
    return None


def is_hood_pistol(game_rel):
    return bool(_HOOD_PISTOL.fullmatch(game_rel))


def is_hood_demon(game_rel):
    return bool(_HOOD_DEMON.fullmatch(game_rel))


def _hood_forearm_material(skin_id, mesh, slot):
    if not _HOOD_HUMAN.fullmatch(mesh):
        return None
    slot = slot.casefold()
    number = _HOOD_FOREARM_SLOTS.get(slot)
    # Astral Oblivion reuses the second section for its own galaxy layer.
    if skin_id == '1066300' and slot == 'mi_wp_1066001_longgun_mesh_02':
        number = '04'
    return f'Characters/1066/{skin_id}/Materials/MI_WP_{skin_id}_LongGun_{number}' if number else None


def is_punisher_rifle(game_rel):
    return bool(_PUNISHER_RIFLE.fullmatch(game_rel))


def is_winter_soldier_pistol(game_rel):
    return bool(_WINTER_SOLDIER_PISTOL.fullmatch(game_rel))


def is_squirrel_companion(game_rel):
    return bool(re.fullmatch(
        r'Characters/1032/1032\d{3}/Weapons/(?:Squirrel|TippyToe)/Meshes/'
        r'SK_(?:WP_|SquirrelGirl_|1032_)1032\d{3}_Squirrel(?:_Lobby)?',
        game_rel, re.I))


def squirrel_companion(skin_id, *, lobby=False):
    from atelier.paths import skin_entries

    for source in dict.fromkeys((skin_id, '1032001')):
        paths = [path[:-7] for path, _ in skin_entries(source)
                 if path.lower().endswith('.uasset') and is_squirrel_companion(path[:-7])]
        if paths:
            # Lobby actors prefer the companion's show mesh when the costume has one.
            path = min(paths, key=lambda part: (part.casefold().endswith('_lobby') != lobby, part.casefold()))
            return {'name': path.rsplit('/', 1)[-1], 'game_rel': path, 'kind': 'weapon',
                    'auto_equip': True, 'attachment': body_attachment(path), 'preview_label': 'Tippy-Toe'}
    return None


def is_peni_mech(game_rel):
    return bool(re.fullmatch(r'Characters/1042/(1042\d{3})/Meshes/SK_1042_\1(?:_Lobby)?', game_rel, re.I))


def is_peni_launcher(game_rel):
    return bool(_PENI_LAUNCHER.fullmatch(game_rel))


def is_namor_trident(game_rel):
    return bool(re.fullmatch(
        r'Characters/1045/(1045\d{3})/Weapons/Trident/Meshes/SK_WP_\1_Trident(?:_Lobby)?$', game_rel, re.I))


def is_blade_dagger(game_rel):
    return bool(re.fullmatch(r'Characters/1044/(1044\d{3})/Weapons/Dagger/Meshes/SK_WP_\1_Dagger1?', game_rel, re.I))


def is_daredevil_club(game_rel):
    return bool(_DAREDEVIL_CLUB.fullmatch(game_rel))


def is_elsa_gun(game_rel):
    return bool(_ELSA_GUN.fullmatch(game_rel))


def _daredevil_club_pair(rows):
    pairs = {}
    for row in rows:
        if match := _DAREDEVIL_CLUB.fullmatch(row['game_rel']):
            pairs.setdefault(match[1], {}).setdefault(match[2].upper(), row)
    return next(([pair['L'], pair['R']] for pair in pairs.values() if pair.keys() == {'L', 'R'}), [])


def _equip_daredevil_clubs(skin_id, rows):
    from atelier.paths import skin_entries

    clubs = _daredevil_club_pair(rows)
    if not clubs and skin_id != '1055001':
        # Ignite and shared-model dyes can use the stock club geometry.
        stock = _indexed_meshes('1055001', skin_entries('1055001'))
        clubs = _daredevil_club_pair(stock)
        if skin_id == '1055104':
            rows.extend(part for part in stock if re.fullmatch(r'SK_WP_1055001_Nunchaku_[LR]', part['name'], re.I))
    club_paths = {part['game_rel'].casefold() for part in clubs}
    present = {row['game_rel'].casefold() for row in rows}
    rows.extend(part for part in clubs if part['game_rel'].casefold() not in present)
    for row in rows:
        if row['kind'] == 'weapon' and not row.get('attachment'):
            row['auto_equip'] = row['game_rel'].casefold() in club_paths


def _complete_peni_forms(skin_id, rows):
    from atelier.handlers.costume_components import installed_components
    from atelier.paths import skin_entries

    if not any(is_peni_mech(row['game_rel']) for row in rows):
        for part in installed_components(skin_id):
            path = part['game_rel']
            if part['kind'] != 'body' or not is_peni_mech(path):
                continue
            source = path.split('/')[2]
            inherited = _indexed_meshes(source, skin_entries(source))
            mech = next((row for row in inherited if path.casefold() == row['game_rel'].casefold()), None)
            if mech:
                existing = {row['game_rel'].casefold() for row in rows}
                launchers = [row for row in inherited if is_peni_launcher(row['game_rel'])
                             and row['game_rel'].casefold() not in existing]
                rows = [mech, *rows, *launchers]
                break
    for part in installed_components(skin_id, lobby=True):
        path = part['game_rel']
        if part['kind'] == 'body' and re.fullmatch(
            r'Characters/1042/(1042\d{3})/1042_Girl/Meshes/SK_1042_Girl_\1_Lobby', path, re.I
        ):
            # Use the pilot rig with its authored standing animation and
            # keep the original gameplay mesh available in the model picker.
            rows.append({'name': path.rsplit('/', 1)[-1], 'game_rel': path, 'kind': 'body'})
            break
    return rows


def skin_meshes(skin_id):
    from atelier.paths import skin_entries
    if not re.fullmatch(r"\d{7}", skin_id or ""):
        return []
    own = _indexed_meshes(skin_id, skin_entries(skin_id))
    if not any(row['kind'] == 'body' for row in own):
        if not own:
            from atelier.handlers.costume_components import future_foundation_source

            if source := future_foundation_source(skin_id):
                return skin_meshes(source)
        own = _shared_body_rows(skin_id, own)
    if skin_id.startswith('1032') and any(row['kind'] == 'body' for row in own):
        if pet := squirrel_companion(skin_id):
            own = [row for row in own if row['game_rel'].casefold() != pet['game_rel'].casefold()]
            own.append(pet)
    if skin_id.startswith('1042'):
        from atelier.handlers.peni_deployables import installed_deployables

        own = _complete_peni_forms(skin_id, own)
        try:
            deployables = installed_deployables(skin_id)
        except (OSError, ValueError, RuntimeError) as error:
            print(f'[skin_meshes] Could not read Peni Parker deployables for {skin_id}: {error}')
            deployables = []
        selected = {part['game_rel'].casefold() for part in deployables}
        own = [row for row in own if row['game_rel'].casefold() not in selected]
        own.extend({'name': part['game_rel'].rsplit('/', 1)[-1], 'game_rel': part['game_rel'],
                    'kind': 'deployable', 'preview_label': part['role']} for part in deployables)
    if skin_id.startswith('1054') and any(row['kind'] == 'body' for row in own):
        from atelier.handlers.costume_components import installed_components

        for part in installed_components(skin_id, lobby=True):
            path = part['game_rel']
            if part['shape'] == '0' and part['kind'] == 'weapon' and is_phoenix_force(path):
                own.append({'name': path.rsplit('/', 1)[-1], 'game_rel': path, 'kind': 'weapon',
                            'auto_equip': True, 'attachment': body_attachment(path)})
                break
    if (skin_id in ('1011100', '1011801') and any(row['kind'] == 'body' for row in own)
            and not any(_BANNER_HANDGUN.fullmatch(row['game_rel']) for row in own)):
        # These costumes inherit the stock Banner actor's handgun.
        own.extend(row for row in _indexed_meshes('1011001', skin_entries('1011001'))
                   if _BANNER_HANDGUN.fullmatch(row['game_rel']))
    if (skin_id.startswith('1046') and sum(row['kind'] == 'body' for row in own) == 1
            and not any(is_adam_staff(row['game_rel']) for row in own)):
        # These costumes inherit the stock wand in their show actor. Its Align
        # bone fits the same right-hand socket on the gameplay rigs.
        own.extend(row for row in _indexed_meshes('1046001', skin_entries('1046001'))
                   if is_adam_staff(row['game_rel']))
    if skin_id == '1043002' and any(row['kind'] == 'body' for row in own):
        from atelier.handlers.costume_components import installed_components

        # The Hero Details idle carries the blasters inherited by the show actor.
        sides = {star_lord_gun_side(row['game_rel']) for row in own}
        if not {'L', 'R'}.issubset(sides):
            guns = {(part['game_rel'] + '.uasset', '') for part in installed_components(skin_id, lobby=True)
                    if part['shape'] == '0' and part['kind'] == 'weapon'
                    and (side := star_lord_gun_side(part['game_rel'])) and side not in sides}
            own.extend(_indexed_meshes(skin_id, sorted(guns)))
    if skin_id in ('1022001', '1022102') and any(row['kind'] == 'body' for row in own):
        from atelier.handlers.costume_components import installed_components

        # This older rig uses WP_ without SK_. Only the resolved Shield
        # component is eligible, never every WP_ file under the character.
        for part in installed_components(skin_id):
            path = part['game_rel']
            if part['shape'] == '0' and part['kind'] == 'weapon' and is_stock_cap_shield(path):
                own.append({'name': path.rsplit('/', 1)[-1], 'game_rel': path, 'kind': 'weapon',
                            'auto_equip': True, 'attachment': body_attachment(path), 'preview_label': 'Shield'})
                break
    if skin_id in ('1037003', '1037005', '1037500') and any(row['kind'] == 'body' for row in own):
        from atelier.handlers.costume_components import installed_components

        for part in installed_components(skin_id):
            path = part['game_rel']
            if part['shape'] == '0' and part['kind'] == 'weapon' and (attachment := magneto_ring_attachment(path)):
                own = [row for row in own if row['game_rel'].casefold() != path.casefold()]
                own.append({'name': path.rsplit('/', 1)[-1], 'game_rel': path, 'kind': 'weapon',
                            'auto_equip': True, 'attachment': attachment, 'preview_label': 'Halo'})
                break
    if (skin_id.startswith('1058') and any(row['kind'] == 'body' for row in own)
            and not any(is_gambit_pole(row['game_rel']) for row in own)):
        from atelier.handlers.costume_components import installed_components

        # The standing clip comes from Hero Details. Its pole can be inherited
        # from the stock show actor or stored under a different costume folder.
        poles = {(part['game_rel'] + '.uasset', '') for part in installed_components(skin_id, lobby=True)
                 if part['kind'] == 'weapon' and part['shape'] == '0' and is_gambit_pole(part['game_rel'])}
        own.extend(_indexed_meshes(skin_id, sorted(poles)))
    if (skin_id in _NAMOR_SHARED_TRIDENT_SKINS and any(row['kind'] == 'body' for row in own)
            and not any(is_namor_trident(row['game_rel']) for row in own)):
        from atelier.handlers.costume_components import installed_components

        # These costumes declare the equipped trident on their show actor.
        tridents = {(part['game_rel'] + '.uasset', '') for part in installed_components(skin_id, lobby=True)
                    if part['shape'] == '0' and part['kind'] == 'weapon' and is_namor_trident(part['game_rel'])}
        own.extend(_indexed_meshes(skin_id, sorted(tridents)))
    if (skin_id in BLADE_SHARED_DAGGER_SKINS and sum(row['kind'] == 'body' for row in own) == 1
            and not any(row.get('auto_equip') for row in own)):
        from atelier.handlers.costume_components import installed_components

        # These bodies use the base dagger declared by their gameplay costume actor.
        daggers = {(part['game_rel'] + '.uasset', '') for part in installed_components(skin_id)
                   if part['kind'] == 'weapon' and is_blade_dagger(part['game_rel'])}
        own.extend(_indexed_meshes(skin_id, sorted(daggers)))
    shared_weapon = _SHARED_SHOW_WEAPONS.get(skin_id)
    if (shared_weapon and any(row['kind'] == 'body' for row in own)
            and not any(row['game_rel'].casefold() == shared_weapon for row in own)):
        from atelier.handlers.costume_components import installed_components

        # These costumes have their own body, but shape zero still references
        # the stock weapon. Reuse its normal equip policy (Gorr stays manual).
        try:
            parts = installed_components(skin_id, lobby=True)
        except (OSError, ValueError, RuntimeError) as error:
            print(f'[skin_meshes] Could not read shared equipment for {skin_id}: {error}')
        else:
            inherited = next((part['game_rel'] for part in parts
                              if part['kind'] == 'weapon' and part['shape'] == '0'
                              and part['game_rel'].casefold() == shared_weapon), None)
            if inherited:
                own.extend(_indexed_meshes(skin_id, [(inherited + '.uasset', '')]))
    if skin_id == '1033501' and any(row['kind'] == 'body' for row in own):
        from atelier.handlers.costume_components import installed_components

        # Mrs. Barnes inherits both batons from Widow's stock show actor.
        batons = {part['game_rel'] for part in installed_components(skin_id, lobby=True)
                  if part['kind'] == 'weapon' and part['game_rel'].casefold() in _WIDOW_STOCK_BATONS}
        own.extend(_indexed_meshes(skin_id, [(path + '.uasset', '') for path in sorted(batons)]))
    if skin_id == '1033800' and _WIDOW_WHITE_SUIT_BATONS.issubset(row['game_rel'].casefold() for row in own):
        for row in own:
            if row['name'].casefold() == 'sk_wp_1033800_electricrifle':
                row['auto_equip'] = False
    if skin_id.startswith('1055') and any(row['kind'] == 'body' for row in own):
        _equip_daredevil_clubs(skin_id, own)
    if (skin_id.startswith('1014') and any(row['kind'] == 'body' for row in own)
            and not any(is_punisher_rifle(row['game_rel']) for row in own)):
        from atelier.handlers.costume_components import installed_components

        rifle = next((part['game_rel'] for part in installed_components(skin_id, lobby=True)
                      if part['shape'] == '0' and is_punisher_rifle(part['game_rel'])), None)
        if rifle:
            own.append({'game_rel': rifle, 'name': rifle.rsplit('/', 1)[-1], 'kind': 'weapon',
                        'auto_equip': True, 'attachment': body_attachment(rifle)})
    if skin_id.startswith('1066') and any(row['kind'] == 'body' for row in own):
        from atelier.handlers.costume_components import installed_components

        # Costume actors can reuse the stock transformation with a different human body.
        if not any(is_hood_demon(row['game_rel']) for row in own):
            own.extend({'game_rel': path, 'name': path.rsplit('/', 1)[-1], 'kind': 'body'}
                       for path in dict.fromkeys(part['game_rel'] for part in installed_components(skin_id)
                                                 if part['kind'] == 'body' and is_hood_demon(part['game_rel'])))
        if not any(is_hood_pistol(row['game_rel']) for row in own):
            pistols = {(part['game_rel'] + '.uasset', '') for part in installed_components(skin_id, lobby=True)
                       if part['shape'] == '0' and is_hood_pistol(part['game_rel'])}
            own.extend(_indexed_meshes(skin_id, sorted(pistols)))
    if (skin_id.startswith('1057') and not any(row.get('auto_equip') for row in own)
            and any(row['game_rel'].casefold() in _DEADPOOL_STOCK_PISTOL_BODIES for row in own)):
        # These bodies embed their back swords and inherit the stock pistols.
        own.extend(row for row in _indexed_meshes('1057001', skin_entries('1057001'))
                   if re.fullmatch(r'SK_WP_1057001_DesertEagle_[LR]', row['name'], re.I))
    if skin_id.startswith('1044'):
        swords = [row for row in own if is_blade_dagger(row['game_rel'])]
        if swords:
            # Vampire King and Blade Knight use Dagger1 in their gameplay actors.
            primary = next((row for row in swords if row['name'].casefold().endswith('_dagger1')), swords[0])
            primary['hand'] = 'both'
            for row in own:
                if row['kind'] == 'weapon':
                    row['auto_equip'] = row is primary
    return own


def _shared_body_rows(skin_id, own):
    from atelier.paths import skin_entries
    from atelier.handlers.costume_components import installed_components

    bodies = {}
    for component in installed_components(skin_id):
        if component['kind'] == 'body':
            path = component['game_rel']
            bodies.setdefault(path, {'game_rel': path, 'name': path.rsplit('/', 1)[-1], 'kind': 'body'})
    if not bodies:
        return own
    if skin_id == '1026005' and set(bodies) == {'Characters/1026/1026001/Meshes/SK_1026_1026001'}:
        from atelier.index import index_lookup

        # Sublime Sovereign is a Colour of BaseSkinId 301 and its ShowBP uses
        # that body. The ChildBP's inherited stock mesh omits this palette swap.
        base = index_lookup().get(_PANTHER_SOVEREIGN_BODY.casefold() + '.uasset')
        if base and base[2].casefold() == 'marvel/content/marvel/':
            path = base[0][:-7]
            return [{'game_rel': path, 'name': path.rsplit('/', 1)[-1], 'kind': 'body'}, *own]
    source = next(iter(bodies)).split('/')[2]
    if not own and len(bodies) == 1 and re.fullmatch(r'\d{7}', source):
        # Apply the same equipment eligibility and socket rules as opening the confirmed source body.
        own = [row for row in _indexed_meshes(source, skin_entries(source)) if row['kind'] == 'weapon']
    return [*bodies.values(), *own]


def _indexed_meshes(skin_id, entries):
    result, seen = [], set()
    for path, _ in entries:
        name = os.path.basename(path)
        if not name.lower().startswith(("sk_", "sm_")) or not name.lower().endswith(".uasset"):
            continue
        name = name[:-7]
        if (MESH_SKIP.search(name) or _NON_PREVIEW_MESH.search(name) or '/fpphands/' in path.lower()
                or path.casefold() == 'characters/1041/1041306/animations/herodetails/weapons/sk_weapon1_root_norotate_001.uasset'):
            continue
        gr = path[:-7]
        # Glittering Goddess and Binary Fist store effect rigs beside their bodies.
        ability_effect = bool(_EMMA_ABILITY_PART.fullmatch(gr) or re.fullmatch(
            r'Characters/1052/1052301/Meshes/SK_1052301_11_00[1-3]', gr, re.I))
        weapon = ability_effect or bool(_WEAPON_PATH.search(path) and not _BODY_FORM_PATH.search(path)
                                       and not is_hood_demon(gr))
        # Emotes, animation helpers and cue geometry can sit beside Meshes,
        # outside Weapons. They must not become the character's default body.
        if not weapon and (re.search(r'/(?:slots?|animations|cues)/', path, re.I) or _PROP_PATH.search(path)):
            continue
        if weapon and (_PROP_PATH.search(path) or re.search(r"(?:^|_)(?:1p|bullet\w*|projectile\w*)(?:_|$)", name, re.I)):
            continue
        if gr.casefold() in seen:
            continue
        seen.add(gr.casefold())
        row = {'name': name, 'game_rel': gr, 'kind': 'weapon' if weapon else 'body'}
        if weapon:
            if is_peni_launcher(gr):
                row['body_form'] = '1042'
            if gr.casefold() == _PUNK_RAGE_HANDGUN:
                # Punk Rage predates the numbered form folder in Weapons.
                row['body_form'] = '1011'
            if chain := _FROZEN_DEMON_CHAIN.fullmatch(gr):
                row['body_form'] = chain[1]
            attachment = body_attachment(gr)
            row['auto_equip'] = bool(attachment or (
                not ability_effect and name.lower().startswith('sk_')
                and (_HELD_WEAPON.search(name) or is_adam_staff(gr))
                and gr.casefold() not in _MANUAL_WEAPONS
                # Thor already carries the costume hammer in the body rig.
                and not _THOR_SEPARATE_WEAPONS.fullmatch(gr)
                and not (_OPTIONAL_WEAPON.search(name) or _WEAPON_PROP.search(name))
            ))
            if attachment:
                row['attachment'] = attachment
            if is_space_corsair_head(gr):
                # The ChildBP uses the lower-detail Inner mesh for Gameplay.
                inner = name.casefold().endswith('_inner')
                row.update(auto_equip=inner, preview_label='Eddie Brock head' if inner else 'Eddie Brock head (Lobby)')
            if is_hood_pistol(gr):
                row['body_form'] = '1066'
            if gr.casefold().startswith('characters/1014/'):
                # The remaining equipment belongs to combat and ability poses.
                row['auto_equip'] = is_punisher_rifle(gr)
        result.append(row)
    canonical = f'Characters/{skin_id[:4]}/{skin_id}/Meshes/'.casefold()
    return sorted(result, key=lambda r: (r["kind"] == "weapon",
                  not r['game_rel'].casefold().startswith(canonical), r["game_rel"].casefold()))


def _cooked_materials(base):
    from atelier.handlers.mesh import skeletal_name_table, resolve_materials
    from atelier.handlers.meshsurvey import find_extras
    if not base or not os.path.isfile(base + '.uasset'):
        raise ValueError('The original mesh is unavailable; section export cannot be mapped.')
    jobs.checkpoint()
    # Slot identity needs the material header and package imports. Constructing
    # an editable Mesh scans every geometry buffer and streamed LOD for no gain.
    _, names = skeletal_name_table(Path(base + '.uasset').read_bytes(), os.path.basename(base))
    extras = find_extras(Path(base + '.uexp').read_bytes())
    return resolve_materials(extras['materials'], names)


def cooked_slots(game_rel):
    from atelier.handlers.texture import ensure_work_base
    from atelier.handlers.mesh import material_fnames
    from atelier.handlers.meshmat import resolve_mesh_materials
    config.validate_game_rel(game_rel)
    base = ensure_work_base(game_rel, prefer_exact=True)
    mesh = SimpleNamespace(materials=_cooked_materials(base))
    slots = resolve_mesh_materials(game_rel, mesh, base)
    # Spell each slot as the game and the native slot table do (MI_X_1, not MI_X), so a
    # section the viewport names can be hidden.
    names = material_fnames(mesh.materials)
    return [{**s, 'slot': names[i] if s['slot'] else s['slot'], "index": i} for i, s in enumerate(slots)]


def stock_slot_layout(game_rel, base, document):
    """Read fresh indexed bytes. Never substitute a same-named material or a GLB array index."""
    from atelier.handlers import mesh, mesh_lods, meshsurvey
    from atelier.unreal_refs import imported_package

    imports = document.get('Imports', [])
    asset_name = os.path.basename(game_rel)
    exports = [(i, row) for i, row in enumerate(document.get('Exports', []))
               if row.get('ObjectName') == asset_name and not row.get('OuterIndex')]
    if len(exports) != 1:
        raise ValueError('The mesh export could not be identified.')
    export_index, export = exports[0]
    cls = export.get('ClassIndex')
    if (type(cls) is not int or not -len(imports) <= cls < 0
            or imports[-cls-1].get('ObjectName') != 'SkeletalMesh' or 'RawExport' in export.get('$type', '')):
        raise ValueError('The package has no decoded skeletal mesh.')
    materials = _cooked_materials(base)
    names = mesh.material_fnames(materials)
    counts = Counter(name.casefold() for name in names)
    maps = mesh_lods.material_maps(document, asset_name)
    sections, hidden = mesh_lods.slot_sections(meshsurvey.probe(base, read_tails=False), maps, len(names))
    slots = []
    for i, (name, material) in enumerate(zip(names, materials)):
        ref = material['pkg_idx']
        package = imported_package(document, ref)
        entry = imports[-ref-1] if package else {}
        path = package[1] if package else ''
        proof = [f"{game_rel}.uexp@{material['pkg_off']}:Materials[{i}].MaterialInterface={ref}",
                 f'{game_rel}.uexp:Materials.Num={len(materials)}',
                 f'{game_rel}:Exports[{export_index}].LODInfo.LODMaterialMap']
        if package:
            proof.append(f"{game_rel}:Imports[{-ref-1}]={entry.get('ObjectName')}")
        problems = []
        if (not package or package[0].get('ClassName') != 'Package'
                or entry.get('ClassName') != 'MaterialInstanceConstant'
                or entry.get('ObjectName') != os.path.basename(path)):
            problems.append(('slot_import', 'The material import does not identify one material instance.'))
        if (not material.get('slot_name') or name.casefold() == 'none'
                or material.get('slot_name_number', 0) < 0 or counts[name.casefold()] != 1):
            problems.append(('slot_name', 'The named material slot is missing or repeated.'))
        levels = [row[0] for row in sections[i]]
        if i in hidden or 0 not in levels:
            problems.append(('slot_hidden', 'The slot has hidden or missing geometry.'))
        if len(levels) != len(set(levels)):
            problems.append(('slot_shared', 'Several sections use this slot at the same detail level.'))
        slots.append(dict(index=i, slot=name if material.get('slot_name') else '', mi=path,
                          via='imports' if package else 'empty' if ref == 0 else 'unknown',
                          proof=tuple(proof), sections=sections[i], problems=problems))
    return slots


def embedded_weapon_slots(body, weapons):
    """Complete body sections replaced by separately loaded held-weapon meshes.

    Require a weapon-labelled slot and every vertex in every use of that slot to
    be weighted to the held rig's own articulated weapon bones. A material shared
    with armour/skin is never sufficient evidence to suppress a section. This is
    presentation metadata for the portable Blender scene, not a project mod edit.
    """
    import numpy as np
    weapon_name=re.compile(r'weapon|sword|gun|blade|hammer|bow|staff|dagger|shield|pistol|spear|axe|cannon|launcher|rifle|katana|trident|wand|pole|rod|baton|stick|nunchaku|scepter|sickle|claw',re.I)
    names={bone['name'].casefold() for model in weapons for bone in model.bones
           if weapon_name.search(bone['name']) and not re.search(r'^root$|^pelvis$|^ik_|^weapon_[lr]$',bone['name'],re.I)}
    if not names:return set()
    lod=body.lods[0];indices,weights=body.skin_weights(lod)
    belongs=np.asarray([bone['name'].casefold() in names for bone in body.bones])
    decisions={}
    for section in lod['sections']:
        index=section['mat']
        if not weapon_name.search(body.materials[index]['slot_name']):continue
        lo=section['base_vertex'];hi=lo+section['num_verts']
        mapping=np.asarray(body.section_bonemap(section))
        influence=belongs[mapping[indices[lo:hi]]]
        total=weights[lo:hi].sum(axis=1);covered=(weights[lo:hi]*influence).sum(axis=1)
        duplicate=len(total)>0 and bool(np.all(total>.001) and np.all(covered/np.maximum(total,.001)>.999))
        decisions[index]=decisions.get(index,True) and duplicate
    return {index for index,duplicate in decisions.items() if duplicate}


def complete_mesh_source(game_rel):
    """Recover streamed LOD bulk data omitted by the legacy Windows extractor."""
    from atelier.handlers.texture import _ensure_work_base, extract_via_retoc
    from atelier.handlers.meshsurvey import probe
    from atelier import asset_cache
    from atelier.inflight import key_lock
    # Keep the probe and any repair within the same asset lock as extraction.
    with key_lock('work', game_rel):
        base = _ensure_work_base(game_rel)
        if not base:
            raise ValueError('Original mesh is unavailable')
        report = probe(base, read_tails=False, include_layout=True)
        if report['status'] == 'error':
            raise ValueError(report['error'])
        if any(r['blob'] == 'missing' for r in report.get('_layout', [])):
            jobs.progress('Reading every original mesh LOD…')
            extracted = extract_via_retoc([game_rel]).get(game_rel)
            if extracted:
                base, pak, prefix = extracted
                asset_cache.record(game_rel, base, pak, prefix)
            report = probe(base, read_tails=False, include_layout=True)
        if report['status'] != 'error' and any(r['blob'] == 'missing' for r in report.get('_layout', [])):
            _recover_streamed_bulk(game_rel, base, report)
            report = probe(base, read_tails=False, include_layout=True)
        if report['status'] == 'error' or not report.get('_layout') or any(r['blob'] == 'missing' for r in report['_layout']):
            raise ValueError('Streamed mesh LODs are unavailable. Editing and export need the complete original mesh.')
        return base


def _recover_streamed_bulk(game_rel, base, report):
    """A patch can reference a BulkData chunk that lives in a base container.

    UAssetTool's legacy extraction can omit it, and retoc cannot reconstruct some
    Rivals patch packages. Read that package's exact BulkData chunk using Atelier's
    existing IoStore reader. Validate resource sizes and every LOD before publishing
    an independent cache file. The game containers are read-only.
    """
    from atelier.handlers import mesh_toc
    from atelier.handlers.mesh import find_data_resource_map
    from atelier.handlers.meshsurvey import probe
    from atelier.index import index_lookup, _index_utocs
    import io_lib
    hit = index_lookup().get(game_rel.lower() + '.uasset')
    if not hit:
        return
    entry = mesh_toc._get_toc(hit[1])
    if not entry:
        return
    toc, _ = entry
    main = toc._dir.get(game_rel.lower())
    if main is None:
        return
    package = toc.chunk_ids[main][:8]
    identity = package + b'\x00\x00\x00\x02'
    uasset = Path(base + '.uasset').read_bytes()
    resources = len([r for r in report['_layout'] if r.get('data_resource') is not None])
    lengths = set()
    for offset in range(len(uasset)-4):
        if struct.unpack_from('<I', uasset, offset)[0] != resources:
            continue
        end = offset + 4 + resources*44
        if end > len(uasset) or not resources:
            continue
        start, size = struct.unpack_from('<q', uasset, end-40)[0], struct.unpack_from('<q', uasset, end-24)[0]
        total = start + size
        if total > 0 and find_data_resource_map(uasset, total) == offset:
            lengths.add(total)
    if len(lengths) != 1:
        raise ValueError('Streamed LOD resource sizes could not be validated')
    expected = lengths.pop()
    for path in reversed(_index_utocs()):
        jobs.checkpoint()
        candidate = toc if os.path.normcase(path) == os.path.normcase(toc.path) else io_lib.parse_toc(path)
        try:
            chunk = candidate.chunk_ids.index(identity)
        except ValueError:
            continue
        if candidate.offlen[chunk][1] != expected:
            continue
        data = io_lib.read_chunk(candidate, path[:-5] + '.ucas', chunk)
        if len(data) != expected:
            continue
        with tempfile.TemporaryDirectory(prefix='atelier-mesh-bulk-') as scratch:
            import shutil
            target = os.path.join(scratch, os.path.basename(base))
            for ext in ('.uasset', '.uexp'):
                shutil.copy2(base + ext, target + ext)
            Path(target + '.ubulk').write_bytes(data)
            checked = probe(target, read_tails=True, include_layout=True)
            if checked['status'] == 'error' or any(r['blob'] == 'missing' for r in checked.get('_layout', [])):
                continue
            jobs.checkpoint()
            descriptor, temporary = tempfile.mkstemp(prefix='.mesh-bulk-', dir=os.path.dirname(base))
            os.close(descriptor)
            try:
                Path(temporary).write_bytes(data)
                os.replace(temporary, base + '.ubulk')
            finally:
                Path(temporary).unlink(missing_ok=True)
        return


def preview_bindings(game_rel, requested):
    """Map each glTF material independently; array order is never an identity guess."""
    if not isinstance(requested, list) or len(requested) > 256:
        raise ValueError('Invalid model material list')
    if any(not isinstance(item, dict) or not isinstance(item.get('key'), str) or not isinstance(item.get('name'), str)
           for item in requested):
        raise ValueError('Invalid model material identity')
    from atelier import import_server
    native_slots, emitted = import_server.mesh_material_layout(game_rel) or (None, None)
    slots = native_slots or cooked_slots(game_rel)
    by_slot, by_asset = {}, {}
    for slot in slots:
        by_slot.setdefault(slot['slot'].casefold(), []).append(slot)
        if slot.get('mi'):
            by_asset.setdefault(os.path.basename(slot['mi']).casefold(), []).append(slot)

    # The native exporter emits the imported material's object name when it loads
    # and falls back to the slot label otherwise. A mesh slot emits one name. If
    # another emitted name can only come from that slot, it can settle a duplicate
    # label without relying on the order of primitives or the glTF material array.
    native_candidates, native_names = {}, {}
    name_counts = Counter(item['name'].casefold() for item in requested)
    index_counts = Counter(item['material_index'] for item in requested if type(item.get('material_index')) is int)
    if native_slots:
        for name in name_counts:
            possible = {slot['index']: slot for slot in (*by_slot.get(name, ()), *by_asset.get(name, ()))}
            native_candidates[name] = possible.values()
            if len(possible) == 1:
                index = next(iter(possible))
                native_names.setdefault(index, set()).add(name)

    out = []
    for item in requested:
        name = item['name']
        if 'cooked_slot_index' in item:
            # Renderer supplies the extra carried by this exact GLB material.
            # A stale or foreign GLB must not bind through the name heuristic.
            index, cooked = item.get('material_index'), item['cooked_slot_index']
            indexed = emitted is not None and type(index) is int and 0 <= index < len(emitted)
            entry = emitted[index] if indexed else None
            if indexed and entry is None and type(cooked) is int and cooked == -1:
                out.append({'key': item['key'], 'slot_name': name, 'mesh_game_rel': game_rel,
                            'game_rel': None, 'mapping_via': 'empty'})
                continue
            if not entry or type(cooked) is not int or entry['slot_index'] != cooked or entry['name'] != name:
                out.append({'key': item['key'], 'slot_name': name, 'mesh_game_rel': game_rel,
                            'mapping_error': 'The preview material identity does not match the exported mesh.'})
                continue
            candidates = [slots[cooked]]
        else:
            folded = name.casefold()
            candidates = by_slot.get(folded) or by_asset.get(folded, ())
            if native_slots and len(candidates) > 1 and name_counts[folded] == 1:
                remaining = [slot for slot in native_candidates[folded]
                             if native_names.get(slot['index'], {folded}) == {folded}]
                if len(remaining) == 1 and remaining[0] in candidates and remaining[0] in by_asset.get(folded, ()):
                    candidates = remaining
        # Repeated labels can only use the glTF index if the complete ordered list
        # matches every cooked slot. Otherwise an eye toggle would edit arbitrary geometry.
        if len(candidates) > 1 and len(requested) == len(slots) and all(
            r.get('material_index') == i and r.get('name', '').casefold() == s['slot'].casefold()
            for i, (r, s) in enumerate(zip(requested, slots))
        ):
            candidates = [slots[item['material_index']]]
        if len(candidates) > 1 and all(s.get('mi') for s in candidates) and len({s['mi'].casefold() for s in candidates}) == 1:
            # SharpGLTF merges material definitions shared by multiple cooked
            # slots. The material is unambiguous, but a single section is not.
            # Keep its textures/parameters without guessing a visibility target.
            out.append({'key': item['key'], 'mesh_game_rel': game_rel, 'slot_name': name,
                        'game_rel': candidates[0]['mi'], 'mapping_via': candidates[0]['via'],
                        'shared_slots': [{'slot_index': s['index'], 'slot_name': s['slot']} for s in candidates],
                        'gameplay_tags': sorted({tag for s in candidates for tag in s.get('gameplay_tags', [])}),
                        'visibility_warning': 'These parts share one preview material. Separate part visibility is unavailable.'})
            continue
        if len(candidates) != 1:
            unmatched = {"key": item['key'], "slot_name": name, "mesh_game_rel": game_rel,
                         "mapping_error": 'This section could not be matched uniquely to a cooked mesh slot.'}
            # A reviewed GLB can append a new FName beyond a complete stock table.
            # Never promote a cooked identity mismatch, ambiguity or reader failure.
            index = item.get('material_index')
            if (slots and not candidates and name_counts[name.casefold()] == 1
                    and ('material_index' not in item or
                         (type(index) is int and index >= len(slots) and index_counts[index] == 1))):
                unmatched['_missing_stock_slot'] = (len(slots), index)
            out.append(unmatched)
            continue
        slot = candidates[0]
        binding = {"key": item['key'], "mesh_game_rel": game_rel, "slot_index": slot['index'],
                   "slot_name": slot['slot'], "game_rel": slot['mi'], "mapping_via": slot['via'],
                   'gameplay_tags': list(slot.get('gameplay_tags', []))}
        # Native GLBs may reorder or rename a slot. Atelier's own saved hair
        # preview preserves both, so retain that distinction for its resolver.
        index = item.get('material_index')
        if name != slot['slot'] or ('material_index' in item and
                (type(index) is not int or index != slot['index'] or index_counts[index] != 1)):
            binding['_different_preview_slot'] = True
        out.append(binding)
    return out


_COSTUME_PACKAGE = re.compile(r'^Characters/(\d{4})/(\d{7})/', re.I)
_CLASSIC_CONTRAST_GLASS = 'characters/1050/1050312/materials/mi_1050312_equip_06'
_IRON_MAN_LOBBY_PODS = {
    'characters/1034/1034001/meshes/sk_1034_1034001_lobby': (
        ('1034001', '1034100'), {
            (14, 'm_hide_01', 'characters/common/materials/m_hide'): ('EnergyBeamEmitter', ''),
            (15, 'm_hide_02', 'characters/common/materials/m_hide'): ('FloatingGun', '_02'),
        },
    ),
    'characters/1034/1034500/meshes/sk_1034_1034500_lobby': (
        ('1034500',), {
            (8, 'mi_wp_1034500_energybeamemitter', 'characters/common/materials/mi_hide'): ('EnergyBeamEmitter', ''),
        },
    ),
}


def _component_materials(skin_id, mesh_owner, record, bindings, views):
    from atelier.handlers.costume_components import installed_components
    if not mesh_owner or not isinstance(skin_id, str) or not re.fullmatch(r'\d{7}', skin_id) or mesh_owner[1] != skin_id[:4]:
        return []
    if not any('slot_index' in b or b.get('shared_slots') for b in bindings):
        return []
    game_rel = record['game_rel']
    if skin_id.startswith('1042') and re.search(r'/Weapons/Spider(?:Nest|Mine)/Meshes/', game_rel, re.I):
        from atelier.handlers.peni_deployables import installed_deployables

        if 'deployables' not in views:
            views['deployables'] = installed_deployables(skin_id)
        return [part['materials'] for part in views['deployables'] if part['game_rel'].casefold() == game_rel.casefold()]
    shape = record.get('lobby_shape')
    lobby = shape is not None or bool(re.search(r'(?:/lobby/|_lobby(?:_|$))', game_rel, re.I))
    if not lobby and skin_id in _NAMOR_SHARED_TRIDENT_SKINS and is_namor_trident(game_rel):
        lobby, shape = True, '0'
    if not lobby and is_peni_launcher(game_rel):
        lobby, shape = True, '1'
    if lobby not in views:
        try:
            views[lobby] = installed_components(skin_id, lobby=lobby)
        except (OSError, ValueError, RuntimeError) as error:
            raise RuntimeError(f'Could not read costume {skin_id} material assignments. Reopen the preview to retry.') from error
    return [row['materials'] for row in views[lobby] if row['game_rel'].casefold() == game_rel.casefold()
            and (shape is None or row.get('shape') in (None, shape))]


def _apply_component_material(binding, arrays):
    """Apply UE's component override by cooked slot. Unset entries use the mesh material."""
    if binding.get('mapping_error'):
        return
    sections = binding.get('shared_slots') or [binding]
    indices = [section.get('slot_index') for section in sections]
    if not all(type(i) is int and i >= 0 for i in indices):
        return
    original = binding.get('game_rel')
    materials = {(slots[i] if i < len(slots) else None) or original
                 for slots in arrays for i in indices}
    if len(materials) != 1:
        binding['mapping_via'] = 'ambiguous'
        binding['material_warning'] = 'The cooked costume assigns different materials to this shared mesh or preview section.'
        return
    material = materials.pop()
    if material != original:
        binding.update(game_rel=material, material_set_override=True, mapping_via='component')


def _daredevil_weapon_material(skin_id, mesh, material, candidates):
    if skin_id not in _DAREDEVIL_SHARED_WEAPON_DYES:
        return None
    path = mesh['game_rel'].casefold()
    stock_weapons = 'characters/1055/1055001/weapons/'
    if not path.startswith(stock_weapons):
        return None
    slot = _DAREDEVIL_STOCK_WEAPON_DYE.fullmatch(material)
    if not slot:
        return None
    # The clubs and nunchaku share these cooked materials. The recolours drop
    # the stock rig's name from their material paths.
    matches = candidates.get(f'mi_#_weapons_{slot[1]}', ())
    if mesh.get('lobby_shape') is not None or '_lobby/' in path:
        lobby = [name for name in (*matches, *candidates.get(f'mi_wp_#_nunchaku_l_weapons_{slot[1]}', ()))
                 if '/materials/lobby/' in name.casefold()]
        if lobby:
            return lobby[0] if len(lobby) == 1 else None
    gameplay = [name for name in matches if '/weapons/' in name.casefold() and '/lobby/' not in name.casefold()]
    return gameplay[0] if len(gameplay) == 1 else None


def _iron_man_lobby_pod_material(skin_id, binding):
    # These Lobby overlays have the Gameplay pods' UVs and skin weights. Use
    # those textures for inspection while keeping the authored hide materials.
    skins, slots = _IRON_MAN_LOBBY_PODS.get((binding.get('mesh_game_rel') or '').casefold(), ((), {}))
    if skin_id not in skins or binding.get('mapping_error') or binding.get('shared_slots') or binding.get('mapping_via') == 'ambiguous':
        return None
    key = binding.get('slot_index'), (binding.get('slot_name') or '').casefold(), (binding.get('game_rel') or '').casefold()
    pod = slots.get(key)
    if not pod:
        return None
    from atelier.index import index_lookup

    weapon, suffix = pod
    source = f'Characters/1034/{skin_id}/Weapons/{weapon}/Materials/MI_{skin_id}_{weapon}_Weapon{suffix}.uasset'
    entry = index_lookup().get(source.casefold())
    return entry[0][:-7] if entry and entry[2].casefold().rstrip('/') == 'marvel/content/marvel' else None


def _preview_material_override(source, record, material):
    from atelier.index import index_lookup

    if material.casefold() == _CLASSIC_CONTRAST_GLASS:
        # The actor references a missing gameplay package. The shipped version
        # in Lobby uses the same material master and this costume's highlight map.
        packages = index_lookup()
        if _CLASSIC_CONTRAST_GLASS + '.uasset' not in packages:
            parent, leaf = _CLASSIC_CONTRAST_GLASS.rsplit('/', 1)
            fallback = packages.get(f'{parent}/lobby/{leaf}.uasset')
            return fallback[0][:-7] if fallback else None
        return None
    if not source:
        return None
    prefix = f'characters/{source[:4]}/{source}/materials/'
    if not material.casefold().startswith(prefix):
        return None
    parts = material[len(prefix):].casefold().split('/')
    leaf = parts[-1]
    subfolder = ''.join(part + '/' for part in parts[:-1] if part != 'lobby')
    lobby = record.get('lobby_shape') is not None or '/lobby/' in material.casefold()
    packages = index_lookup()
    folder = prefix + 'black/' + subfolder
    entry = packages.get(f'{folder}lobby/{leaf}.uasset') if lobby else None
    entry = entry or packages.get(f'{folder}{leaf}.uasset')
    return entry[0][:-7] if entry else None


def _afterglow_wrap(mesh, binding, arrays):
    """Keep Afterglow's optional wrap separate from the unused base outfit."""
    if (not arrays or binding.get('mapping_error') or binding.get('shared_slots')
            or binding.get('mapping_via') == 'ambiguous'
            or not re.fullmatch(r'Characters/1015/1015802/Meshes/SK_1015_1015802(?:_Lobby)?', mesh, re.I)):
        return
    lobby = mesh.casefold().endswith('_lobby')
    folder = 'Materials/Lobby' if lobby else 'Materials'
    equip = f'Characters/1015/1015803/{folder}/MI_1015803_Equip'
    if not all(len(row) >= 20 and row[11] == equip + '_02_02' and row[12] == equip + '_02_03'
               and row[15] == equip and not any(row[16:19]) for row in arrays):
        return
    # The flower and fringe share one section. The tan cloth occupies the next.
    wrap = {11: '02_02', 12: '02_03'}.get(binding.get('slot_index'))
    if (wrap and binding.get('slot_name') == 'MI_1015802_Equip_' + wrap
            and binding.get('game_rel') == equip + '_' + wrap):
        binding.update(preview_ability_weapon=True, preview_optional_wrap=True)
        return
    # The inherited white skirt and its accessories stay off when the wrap is shown.
    expected = {
        16: ('05_02', '06' if lobby else '07'),
        17: ('05_03', '05'),
        18: ('06_01', '07' if lobby else '06'),
    }.get(binding.get('slot_index'))
    if (expected and binding.get('slot_name') == 'MI_1015802_Equip_' + expected[0]
            and binding.get('game_rel') == f'Characters/1015/1015802/{folder}/MI_1015802_Equip_{expected[1]}'):
        binding['preview_hidden'] = True


def _stock_bindings(game_rel, *, cooked_defaults=()):
    """Use installed slot identities without opening or exporting a preview mesh."""
    from atelier import import_server

    slots = import_server.mesh_slots(game_rel)
    if not slots and cooked_defaults:
        from atelier.handlers.texture import cached_work_base

        # An existing work copy may disagree. Keep its normal freshness checks.
        if not cached_work_base(game_rel):
            slots = cooked_defaults
    if not slots:
        slots = cooked_slots(game_rel)
    return _slot_bindings(game_rel, slots)


def _slot_bindings(game_rel, slots):
    return [{'key': str(slot['index']), 'slot_index': slot['index'], 'slot_name': slot['slot'],
             'game_rel': slot.get('mi'), 'mesh_game_rel': game_rel, 'mapping_via': slot.get('via'),
             'gameplay_tags': list(slot.get('gameplay_tags') or ())}
            for slot in slots]


def material_bindings(skin_id, meshes, *, stock_slots=False, cooked_defaults=(), slot_reader=None):
    """Bind component overrides, mesh defaults and manually selected recolour materials."""
    from atelier.paths import skin_entries
    from atelier.handlers.meshvisibility import hidden_sections, is_saved
    from atelier.handlers.costume_components import future_foundation_source
    if not isinstance(meshes, list) or len(meshes) > 32:
        raise ValueError('Invalid model list')
    if cooked_defaults and (not stock_slots or len(meshes) != 1):
        raise ValueError('A checked slot table belongs to one installed mesh.')
    if slot_reader is not None and (not stock_slots or cooked_defaults):
        raise ValueError('Choose one installed slot reader.')
    for record in meshes:
        if not isinstance(record, dict):
            raise ValueError('Invalid model identity')
        config.validate_game_rel(record.get('game_rel', ''))
        requested = record.get('slots', [])
        if not isinstance(requested, list) or len(requested) > 256 or any(
            not isinstance(item, dict) or not isinstance(item.get('key'), str) or not isinstance(item.get('name'), str)
            for item in requested
        ):
            raise ValueError('Invalid model material identity')
    from atelier.handlers.texture import prefetch_exact
    try:
        from atelier import import_server
        if slot_reader is None and not cooked_defaults and not import_server.available():
            prefetch_exact([record['game_rel'] for record in meshes])
    except jobs.Cancelled:
        raise
    except Exception:
        pass  # Per-mesh extraction below retains the compatibility fallback.
    candidates = {}
    canon = lambda n: re.sub(r'\d{6,}', '#', n.casefold())
    for path, _ in skin_entries(skin_id) if skin_id else []:
        name = os.path.basename(path)
        if name.lower().startswith('mi_') and name.lower().endswith('.uasset'):
            candidates.setdefault(canon(name[:-7]), []).append(path[:-7])
    components_by_view = {}
    colour_source = future_foundation_source(skin_id)
    for record in meshes:
        gr = record['game_rel']
        config.validate_game_rel(gr)
        requested = record.get('slots', [])
        try:
            if slot_reader is not None:
                # Costume discovery supplies a bounded server-side reader. A miss
                # must stay unresolved, never trigger general-purpose extraction.
                bindings = _slot_bindings(gr, slot_reader(gr))
            elif cooked_defaults:
                bindings = _stock_bindings(gr, cooked_defaults=cooked_defaults)
            else:
                bindings = _stock_bindings(gr) if stock_slots else preview_bindings(gr, requested)
        except jobs.Cancelled:
            raise
        except Exception as exc:
            if stock_slots:
                yield {'key': 'unreadable', 'mesh_game_rel': gr, 'mapping_error': str(exc)}
                continue
            bindings = []
            for item in requested:
                matches = [] if 'cooked_slot_index' in item else candidates.get(canon(item['name']), [])
                bindings.append({'key': item['key'], 'slot_name': item['name'], 'mesh_game_rel': gr,
                                 'game_rel': matches[0] if len(matches) == 1 else None,
                                 'mapping_error': 'Cooked section mapping unavailable: ' + str(exc)})
        mesh_owner = _COSTUME_PACKAGE.match(gr)
        foreign_mesh = bool(mesh_owner and mesh_owner[2] != skin_id)
        component_arrays = _component_materials(skin_id, mesh_owner, record, bindings, components_by_view)
        saved = hidden_sections(gr)
        for binding in bindings:
            material = binding.get('game_rel')
            if component_arrays:
                _apply_component_material(binding, component_arrays)
            if not stock_slots and skin_id == '1015803':
                _afterglow_wrap(gr, binding, component_arrays)
            if (material and foreign_mesh and not any(component_arrays) and not binding.get('mapping_error')
                    and (weapon_dye := _daredevil_weapon_material(skin_id, record, material, candidates))):
                binding.update(game_rel=weapon_dye, material_set_override=True)
            elif not component_arrays and material and foreign_mesh:
                matches = candidates.get(canon(os.path.basename(material)), [])
                if skin_id == '1026005' and gr.casefold() == _PANTHER_SOVEREIGN_BODY.casefold():
                    # The palette ships exact Gameplay MIs for the shared body.
                    matches = [path for path in matches
                               if path.casefold().startswith('characters/1026/1026005/materials/mi_')]
                elif (len(matches) > 1 and record.get('lobby_shape') is None
                        and '/weapons/' in gr.casefold() and '/weapons/' in material.casefold()):
                    # Shared gameplay equipment can have a same-named lobby material on the costume.
                    matches = [path for path in matches if '/weapons/' in path.casefold()
                               and '/lobby/' not in path.casefold()] or matches
                if len(matches) == 1:
                    binding['game_rel'] = matches[0]
                    binding['material_set_override'] = True
                elif matches:
                    binding['mapping_via'] = 'ambiguous'
                    binding['material_warning'] = 'This recolour has ambiguous material variants; the mesh material was kept.'
            resolved = binding.get('game_rel')
            if resolved and not binding.get('mapping_error'):
                override = _preview_material_override(colour_source, record, resolved)
                if override:
                    binding.update(game_rel=override, material_set_override=True)
            if preview := _iron_man_lobby_pod_material(skin_id, binding):
                binding['preview_game_rel'] = preview
            if (skin_id in ('1046100', '1046102') and record.get('lobby_shape') is not None
                    and is_adam_staff(gr)
                    and (resolved or '').casefold() == 'characters/1046/1046001/weapons/wand/materials/mi_1046001_weapon'
                    and not binding.get('mapping_error') and not binding.get('shared_slots')
                    and binding.get('mapping_via') != 'ambiguous'):
                # The inherited Lobby wand retains the stock material. Its
                # Colour ID material also fits the inherited mesh.
                wand = f'Characters/1046/{skin_id}/Weapons/Materials/MI_{skin_id}_Weapon'
                if wand in candidates.get(canon(os.path.basename(wand)), ()):
                    binding['preview_game_rel'] = wand
            if (gr.casefold() == 'characters/1049/1049001/meshes/sk_1049_1049001'
                    and (resolved or '').casefold() == 'characters/1049/1049001/materials/mi_1049001_hair_1'
                    and (binding.get('slot_name') or '').casefold() == 'mi_1049001_equip_05'
                    and not binding.get('mapping_error') and not binding.get('shared_slots')):
                # The arm-hair cards use their own diffuse and mask. The
                # resolved scalp material wraps the wrong atlas over them.
                from atelier.index import index_lookup

                forearm_hair = 'Characters/1049/1049001/Materials/MI_1049001_Equip_05'
                if forearm_hair.casefold() + '.uasset' in index_lookup():
                    binding['preview_game_rel'] = forearm_hair
            if (skin_id == '1060100' and not binding.get('mapping_error') and not binding.get('shared_slots')
                    and re.fullmatch(r'Characters/1060/1060001/Meshes/10600/SK_10600_1060001(?:_Lobby)?', gr, re.I)
                    and re.fullmatch(r'Characters/1060/1060001/Materials/10600/(?:Lobby/)?MI_10600_1060001_Hair_02',
                                     resolved or '', re.I)):
                # The shared human mesh retains a stock hair card in both
                # forms. Its original UVs also fit Rosy Recon's hair paint.
                form = 'Lobby/' if gr.casefold().endswith('_lobby') else ''
                rosy = f'Characters/1060/1060100/Materials/10600/{form}MI_10600_1060100_Hair_02'
                if rosy in candidates.get(canon('MI_10600_1060100_Hair_02'), ()):
                    binding['preview_game_rel'] = rosy
            forearm = _hood_forearm_material(skin_id, gr, binding.get('slot_name') or '')
            if (forearm and not binding.get('mapping_error') and not binding.get('shared_slots')
                    and forearm in candidates.get(canon(os.path.basename(forearm)), ())):
                binding['preview_ability_weapon'] = True
                if (resolved or '').casefold().rsplit('/', 1)[-1] in ('m_hide', 'mi_hide'):
                    binding.update(preview_game_rel=forearm, token=None)
            if (gr.casefold() == 'characters/1014/1014501/meshes/sk_1014_1014501'
                    and (resolved or '').casefold() == 'characters/1014/1014501/materials/mi_1014501_equip'):
                # The Gameplay projector supplies no patterns until its effect is active.
                # Its Lobby instance supplies the standing visor's masks and colour.
                visor = 'Characters/1014/1014501/Materials/Lobby/MI_1014501_Equip'
                if visor in candidates.get(canon('MI_1014501_Equip'), ()):
                    binding['preview_game_rel'] = visor
            sections = binding.get('shared_slots') or [binding]
            binding['hidden'] = all(any(is_saved(s, section.get('slot_index'), section['slot_name']) for s in saved)
                                    for section in sections)
            yield binding
