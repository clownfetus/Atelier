# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Discover authored idles and decode compatible bone tracks for the viewport."""
import hashlib
import json
import os
import re
import tempfile
import threading
from pathlib import Path

from atelier import config, hostos
from atelier.paths import pak_game_path

_decode_lock = threading.Lock()
_STANDING = re.compile(r"^(?:(?:lobby_)?(?:stand(?:ing)?_?idle|idle_?stand(?:ing)?)|idle_n)$", re.I)
_COSTUME_IDLE = re.compile(r"^(?:hover_?[il]dle|idle_?hover)$", re.I)
_SQUIRREL_IDLE = 'Characters/1032/1032001/Weapons/Animations/HeroDetails/WP_Lobby_Stand_Idle_Squirrel'
_SQUIRREL_DETAIL = re.compile(
    r'/(?:Weapons/(?:Animations/)?HeroDetails|Animations/Weapons/Squirrel)/WP_(?P<pose>[^/]+)_Squirrel$', re.I)
_SQUIRREL_EMOTE = re.compile(
    r'/Animations/Emotes/Weapons/WP_Squirrel_(?P<pose>(?:Emote_)?\d+)(?:_Lobby)?$', re.I)
_STAR_LORD_GUN_DETAILS = 'Characters/1043/1043001/Weapons/Gun/Animations/HeroDetails/'
_PUNISHER_RIFLE_DETAILS = 'Characters/1014/1014001/Weapons/Animations/HeroDetails/'
_WINTER_SOLDIER_PISTOL_DETAILS = 'Characters/1041/1041001/Weapons/BoltsGun/Animations/HeroDetails/'
_HOOD_DEMON_IDLE = 'Characters/1066/1066001/Weapons/FirearmsDevil/Animations/WP_106671_Idle'
_SPACE_CORSAIR_HEAD_IDLE = 'Characters/1035/1035301/Weapons/Head/Animations/WP_Lobby_Stand_Idle_Head'
_SPACE_CORSAIR_HEAD_DETAIL = re.compile(r'/Weapons/Head/Animations/WP_(?P<pose>[^/]+)_Head$', re.I)
_HULK_RIG_ALIASES = {'1011': '10110', '1012': '10111', '1013': '10112'}
# Use the authored preview idles for these bodies and their equipment.
_PREFERRED_PREVIEW_IDLES = {
    # Amethyst Abyss and its chromas share these two gameplay meshes. The
    # corresponding Lobby bodies use different skeletons and standing idles.
    'characters/1029/1029002/meshes/10290/sk_10290_1029002':
        'characters/1029/1029002/animations/10290/herodetails/hoveridle',
    'characters/1029/1029002/meshes/10291/sk_10291_1029002': 'characters/1029/1029001/animations/10291/idle_c',
    **{f'characters/1033/{skin}/meshes/sk_1033_{skin}': 'characters/1033/1033001/animations/idle_baton'
       for skin in ('1033300', '1033501')},
    **{f'characters/1053/1053304/meshes/sk_1053_1053304{suffix}':
       'characters/1053/1053304/animations/herodetails/hoverldle' for suffix in ('', '_lobby')},
    # Cherry Delight and its recolours use the same Hero Details skeleton.
    **{f'characters/1031/1031308/meshes/sk_1031_1031308{suffix}':
       'characters/1031/1031308/animations/herodetails/hoveridle' for suffix in ('', '_lobby')},
    **{f'characters/1031/{skin}/meshes/sk_lunasnow_{skin}{suffix}':
       'characters/1031/1031308/animations/herodetails/hoveridle'
       for skin in ('1031310', '1031311') for suffix in ('', '_lobby')},
    **{f'characters/1031/1031309/meshs/sk_1031_1031309{suffix}':
       'characters/1031/1031309/animations/herodetails/hoveridle' for suffix in ('', '_lobby')},
    **{f'characters/1048/1048304/mesh/sk_1048_1048304{suffix}':
       'characters/1048/1048304/animations/herodetails/hoveridle' for suffix in ('', '_lobby')},
    # These three Lady Loki bodies (including material-only variants resolved
    # to them) share the gameplay idle but own their full-body Lobby idles.
    **{f'characters/1016/{skin}/meshes/sk_1016_{skin}': 'characters/1016/1016502/animations/idle_n'
       for skin in ('1016002', '1016502', '1016504')},
    **{f'characters/1016/{skin}/meshes/sk_1016_{skin}_lobby': f'characters/1016/{skin}/animations/herodetails/hoveridle'
       for skin in ('1016002', '1016502', '1016504')},
}
_EXCLUDED_ANIM = re.compile(
    r"(?:^|_)(?:half|ao|aimoffset|additive|add|face|facial|mouth|lip|eye|blink|brow|"
    r"blendspace|bs|abp|montage|am|phys|ragdoll|rig|skel|slot|upper|lower|hand|finger|"
    r"camera|cam|cine|seq|ls|levelsequence|ctrl|control|test|temp|debug|ik|fk|retarget|poseasset)(?:_|$)",
    re.I,
)
_EXCLUDED_PATH = re.compile(r"/(?:aimoffset|additive|facial|face|weapon|weapons|camera|montage)/", re.I)
_CATEGORY_RULES = (
    ("lobby", re.compile(r"(?:lobby|mvp|victory|win|select|show|display|entrance|hero_?detail|pose|stand)", re.I)),
    ("emote", re.compile(r"(?:emote|dance|taunt|wave|sit|clap|bow|cheer|laugh|salute)", re.I)),
    ("combat", re.compile(r"(?:attack|atk|skill|ult|ability|melee|cast|fire|shoot|reload|run|sprint|jump|fly|dash|dodge|walk|crouch|turn|block|hit|ko|death)", re.I)),
)
CATEGORY_ORDER = {"idle": 0, "lobby": 1, "emote": 2, "combat": 3, "other": 4}
CATEGORY_LABELS = {
    "idle": "Standing idles",
    "lobby": "Lobby & MVP",
    "emote": "Emotes",
    "combat": "Combat & movement",
    "other": "Other poses",
}


def _classify_animation(name: str, path: str) -> str:
    if _STANDING.fullmatch(name):
        return "idle"
    haystack = f"{path}/{name}"
    for category, pattern in _CATEGORY_RULES:
        if pattern.search(haystack):
            return category
    return "other"


def _paired_animations(mesh_rel, include_all, idle_path, patterns):
    from atelier.index import prefix_entries

    hero, skin = mesh_rel.split('/')[1:3]
    result = []
    prefix = f'characters/{hero}/' if include_all else idle_path.rsplit('/', 1)[0] + '/'
    for path, *_ in prefix_entries(prefix.casefold()):
        if not path.lower().endswith('.uasset'):
            continue
        game_rel = path[:-7]
        idle = game_rel.casefold() == idle_path.casefold()
        if not include_all and not idle:
            continue
        pair = next((match for pattern in patterns if (match := pattern.search(game_rel))), None)
        if not pair:
            continue
        pose = pair['pose']
        result.append({
            'name': game_rel.rsplit('/', 1)[-1], 'game_rel': game_rel,
            'label': f'{pose} · {game_rel.split("/")[2]}',
            'category': 'idle' if idle else _classify_animation(pose, game_rel),
            'paired_pose': pose.casefold(), 'is_idle': idle,
            'is_lobby_idle': idle and 'lobby' in pose.casefold(),
        })
    return sorted(result, key=lambda entry: (
        not entry['is_idle'], entry['game_rel'].split('/')[2] != skin, entry['game_rel'].casefold()))


def _discover_animations(mesh_rel: str, *, include_all: bool = False, limit: int = 24):
    config.validate_game_rel(mesh_rel)
    from atelier.handlers.meshstudio import (
        is_hood_demon, is_punisher_rifle, is_space_corsair_head, is_squirrel_companion,
        is_winter_soldier_pistol, star_lord_gun_side,
    )
    if is_squirrel_companion(mesh_rel):
        return _paired_animations(mesh_rel, include_all, _SQUIRREL_IDLE, (_SQUIRREL_DETAIL, _SQUIRREL_EMOTE))
    if is_space_corsair_head(mesh_rel):
        return _paired_animations(mesh_rel, False, _SPACE_CORSAIR_HEAD_IDLE, (_SPACE_CORSAIR_HEAD_DETAIL,))
    if side := star_lord_gun_side(mesh_rel):
        number = '01' if side == 'R' else '02'
        pattern = re.compile(rf'/Weapons/Gun/Animations/HeroDetails/WP_(?P<pose>[^/]+)_Gun_{number}$', re.I)
        return _paired_animations(mesh_rel, include_all,
                                  _STAR_LORD_GUN_DETAILS + f'WP_Lobby_Stand_Idle_Gun_{number}', (pattern,))
    if is_punisher_rifle(mesh_rel):
        pattern = re.compile(r'/Weapons/Animations/HeroDetails/WP_(?P<pose>[^/]+)_ElectronGun$', re.I)
        return _paired_animations(mesh_rel, include_all,
                                  _PUNISHER_RIFLE_DETAILS + 'WP_Lobby_Stand_Idle_ElectronGun', (pattern,))
    if is_winter_soldier_pistol(mesh_rel):
        pattern = re.compile(r'/Weapons/(?:BoltsGun/)?Animations/HeroDetails/WP_(?P<pose>[^/]+)_BoltsGun$', re.I)
        return _paired_animations(mesh_rel, include_all,
                                  _WINTER_SOLDIER_PISTOL_DETAILS + 'WP_Lobby_Stand_Idle_BoltsGun', (pattern,))
    if is_hood_demon(mesh_rel):
        pattern = re.compile(r'/Weapons/FirearmsDevil/Animations/WP_106671_(?P<pose>Idle(?:Sky)?)$', re.I)
        return _paired_animations(mesh_rel, include_all, _HOOD_DEMON_IDLE, (pattern,))
    match = re.match(r"Characters/(\d{4})/(\d+)/(1042_Girl/|Weapons/PhoenixVFX/)?Mesh(?:es|s)?/(.+)$", mesh_rel, re.I)
    if not match:
        return []
    hero, skin, rig_dir, mesh_path = match.groups()
    nested_rig = rig_dir.casefold().strip('/').split('/') if rig_dir else []
    if nested_rig and {'1042_girl': '1042', 'weapons': '1054'}.get(nested_rig[0]) != hero:
        return []
    rig = mesh_path.split('/')[0].casefold() if '/' in mesh_path else hero
    # Older Hulk meshes use the original form IDs. Their shared idles now live
    # under the five-digit IDs for Banner, Hero Hulk and Monster Hulk.
    rig_alias = _HULK_RIG_ALIASES.get(rig) if hero == '1011' else None
    preferred_idle = _PREFERRED_PREVIEW_IDLES.get(mesh_rel.casefold())
    preferred_lobby = _PREFERRED_PREVIEW_IDLES.get(mesh_rel.casefold() + '_lobby')
    if hero == '1021' and re.fullmatch(r'SK_1021_1021\d{3}(?:_Lobby)?', mesh_path.rsplit('/', 1)[-1], re.I):
        # The normal gameplay idle parks the built-in bow beside the feet.
        preferred_idle = 'characters/1021/1021001/animations/herodetails/lobby_stand_idle'
    if hero == '1044' and re.fullmatch(r'SK_1044_1044\d{3}', mesh_path.rsplit('/', 1)[-1], re.I):
        # The standing pose keeps Blade's attached sword clear of his head.
        preferred_idle = 'characters/1044/1044001/animations/herodetails/lobby_stand_idle'
    if hero == '1042' and not nested_rig and re.fullmatch(r'SK_1042_1042\d{3}(?:_Lobby)?', mesh_path, re.I):
        # Badlands has a dedicated rig. The stock Lobby stance turns Matsuri
        # away from the front camera in both forms.
        preferred_idle = (f'characters/1042/{skin}/animations/herodetails/hoveridle' if skin in ('1042003', '1042305')
                          else 'characters/1042/1042001/animations/idle_c')
    if hero == '1060' and rig == '10601':
        preferred_idle = 'characters/1060/1060001/animations/10601/idle_fox'
    if hero == '1040':
        # Beach Dad's defensive actor uses the square mesh stored under 10402.
        transformed_rig = '10403' if (skin, rig) == ('1040303', '10402') else rig
        if transformed_rig in ('10401', '10403'):
            rig = transformed_rig
            preferred_idle = f'characters/1040/1040001/animations/{transformed_rig}/idle_c'
    from atelier.index import prefix_entries
    candidates = []
    seen = set()
    for path, *_ in prefix_entries(f"characters/{hero}/"):
        if not path.lower().endswith('.uasset'):
            continue
        name = os.path.basename(path)[:-7]
        relative = path.split('/')[3:]
        if [folder.casefold() for folder in relative[:len(nested_rig)]] != nested_rig:
            continue
        relative = relative[len(nested_rig):]
        if not relative or relative[0].lower() != 'animations':
            continue
        game_rel = path[:-7]
        key = game_rel.casefold()
        is_preferred = key in (preferred_idle, preferred_lobby)
        same_skin = path.lower().startswith(f"characters/{hero}/{skin}/")
        # A costume's Hero Details idle can use a rig distinct from the
        # hero's normal gameplay and lobby idles.
        costume_idle = (same_skin and len(relative) > 2 and relative[-2].casefold() == 'herodetails'
                        and bool(_COSTUME_IDLE.fullmatch(name)))
        is_idle = is_preferred or bool(_STANDING.fullmatch(name)) or costume_idle
        if not include_all and not is_idle:
            continue
        if not is_idle and (_EXCLUDED_ANIM.search(name) or _EXCLUDED_PATH.search(path.lower())):
            continue
        # Show the source explicitly: names alone do not establish skeleton compatibility.
        if key in seen:
            continue
        seen.add(key)
        clip_rig = relative[1].casefold() if len(relative) > 2 else ''
        rig_rank = 0 if clip_rig == rig else 1 if clip_rig == rig_alias else 2
        # Both forms prefer a full-body Lobby stance. A different numbered
        # rig's pose must not displace a transformation's own idle. The native
        # decoder still checks compatibility before a clip can play.
        lobby_clip = name.lower().startswith('lobby_') or relative[-2].lower() == 'herodetails'
        matching_form = rig_rank < 2 or (not clip_rig.isdigit() and rig != '10601')
        lobby_idle = is_idle and lobby_clip and matching_form
        category = "idle" if is_idle else _classify_animation(name, path)
        entry = {
            "name": name,
            "game_rel": game_rel,
            "label": f"{name} · {path.split('/')[2]}",
            "category": category,
            "is_idle": is_idle,
            "is_lobby_idle": lobby_idle,
            "_rank": (
                CATEGORY_ORDER.get(category, 9),
                not lobby_idle,
                not is_preferred,
                rig_rank,
                costume_idle,
                not same_skin,
                path.lower(),
            ),
        }
        candidates.append(entry)
    candidates.sort(key=lambda item: item.pop('_rank'))
    return candidates[:limit]


def idle_candidates(mesh_rel):
    return _discover_animations(mesh_rel, include_all=False, limit=24)


def animation_candidates(mesh_rel, *, labels=None):
    """Discover standing idles plus categorized full-body lobby, emote and combat clips."""
    candidates = _discover_animations(mesh_rel, include_all=True, limit=96)
    if not candidates:
        return candidates

    from atelier.handlers import asset_labels

    if labels is None:
        labels = asset_labels.get_labels()
    if not labels:
        return candidates
    result = []
    for candidate in candidates:
        metadata = labels.get(asset_labels.asset_key(candidate['game_rel']), {})
        kind = metadata.get('kind')
        asset_type = metadata.get('asset_type')
        if kind in ('emote', 'mvp') and asset_type in ('AnimMontage', 'LevelSequence'):
            continue
        title = metadata.get('label')
        if kind in ('emote', 'mvp') and asset_type == 'AnimSequence' and title:
            candidate['label'] = f"{title} · {candidate['label']}"
            if not candidate['is_idle']:
                candidate['category'] = 'lobby' if kind == 'mvp' or metadata.get('animation_group') == 'lobby' else 'emote'
        result.append(candidate)
    return result


def _decode_animation_file(mesh_rel, animation_rel, *, allowed_rels):
    config.validate_game_rel(mesh_rel)
    config.validate_game_rel(animation_rel)
    if animation_rel not in allowed_rels:
        raise ValueError("Choose a compatible animation listed for this character")
    from atelier.tools import NATIVE
    installed = hostos.installed_tool(NATIVE)
    tool = Path(installed or NATIVE)
    if not installed:
        raise RuntimeError("Animation decoder is missing from this build.")
    mapping_stamp = os.path.getmtime(config.USMAP) if os.path.isfile(config.USMAP) else 0
    identity = f"v2:{mesh_rel}:{animation_rel}:{tool.stat().st_mtime_ns}:{mapping_stamp}"
    target = Path(config.CACHE_3DVIEW) / 'animations' / (hashlib.sha256(identity.encode()).hexdigest() + '.json')
    with _decode_lock:
        if target.is_file():
            return json.loads(target.read_text(encoding='utf-8'))
        target.parent.mkdir(parents=True, exist_ok=True)
        from atelier.tools import _aes_hex
        handle, temporary = tempfile.mkstemp(prefix='.anim-', suffix='.json', dir=target.parent)
        os.close(handle)
        try:
            result = hostos.run_exe([str(tool), 'animation', '--paks', os.path.abspath(config.PAKS),
                '--aes', _aes_hex(), '--usmap', config.USMAP, '--mesh', pak_game_path(mesh_rel),
                '--animation', pak_game_path(animation_rel), '--out', temporary],
                capture_output=True, text=True, cwd=str(tool.parent), timeout=240)
            if result.returncode:
                raise RuntimeError((result.stderr or 'Animation decoding failed').strip()[-1200:])
            data = json.loads(Path(temporary).read_text(encoding='utf-8'))
            if data.get('version') != 2 or data.get('space') != 'atelier-gltf-local' or not data.get('tracks') or not 0 < data.get('duration', 0) <= 120:
                raise ValueError("Decoder returned an invalid animation clip")
            os.replace(temporary, target)
            return data
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)


def decode_idle(mesh_rel, animation_rel):
    config.validate_game_rel(mesh_rel)
    config.validate_game_rel(animation_rel)
    allowed = {item['game_rel'] for item in idle_candidates(mesh_rel)}
    return _decode_animation_file(mesh_rel, animation_rel, allowed_rels=allowed)


def decode_animation(mesh_rel, animation_rel):
    config.validate_game_rel(mesh_rel)
    config.validate_game_rel(animation_rel)
    allowed = {item['game_rel'] for item in animation_candidates(mesh_rel, labels={})}
    return _decode_animation_file(mesh_rel, animation_rel, allowed_rels=allowed)
