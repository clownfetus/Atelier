# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Portable Blender export with materials, packed textures and held weapons.

The standalone scene is a porting artifact. Ordinary Edit in Blender files retain
their per-mesh, linked-image round trip. Neither route needs a Blender addon.
RivalsPorting's typed parameters and material families informed the manifest and
shader mapping; all graph construction here uses Atelier's bundled Python.
"""
import json
import os
import shutil
import time
from pathlib import Path
import re
import tempfile

import numpy as np

from atelier import config, jobs
from atelier.storage import publish_files
from atelier.handlers import mesh, mesh_sockets, meshedit, meshstudio, meshreplace, meshmat


def destination(game_rel):
    config.validate_game_rel(game_rel)
    project=os.path.basename(config.get_import_root()) or 'Unassigned'
    directory=Path(config.ASSETS)/'blender'/project
    return directory/(os.path.basename(game_rel)+'.blend')


def _bones(model):
    worlds,_=mesh._bone_world_matrices(model.bones)
    return {bone['name']:world for bone,world in zip(model.bones,worlds)}


def attachment_transform(body, weapon, hand='auto', *, attachment=None):
    body_bones,weapon_bones=_bones(body),_bones(weapon)
    if attachment:
        socket, anchor = attachment['socket'], attachment['anchor']
        if socket not in body_bones or anchor not in weapon_bones:
            raise ValueError(f'No compatible {socket} attachment on this model')
        return body_bones[socket] @ np.linalg.inv(weapon_bones[anchor]), socket
    weapon_joint=lambda name: bool(re.search(r'weapon|sword|gun|blade|hammer|bow|staff|dagger|shield|pistol|spear|axe|cannon|launcher|rifle|katana|trident|wand|pole|rod|baton|stick|nunchaku|scepter|sickle|claw',name,re.I)
                                  and not re.search(r'^root$|^pelvis$|^ik_|^weapon_[lr]$',name,re.I))
    candidates=[name for name in weapon_bones if name in body_bones and weapon_joint(name)]
    left_label = r'^SK_WP_1022\d{3}_Shield(?:_Lobby)?$|(?:^|_)(?:l|left)(?:_|$)|(?:cannon|launcher|gun|pistol|rifle|sword|katana|axe|stick|nunchaku)L(?:_|$)'
    side = 'l' if hand == 'left' or (hand == 'auto' and re.search(left_label, os.path.basename(weapon.base), re.I)) else 'r'
    socket='weapon_'+side
    alignment=next((name for name in weapon_bones if re.fullmatch(r'align(?:ment)?',name,re.I)),None)
    if alignment and any(re.match(r'hand_[lr]_cannon',name,re.I) for name in weapon_bones) and 'hand_'+side in body_bones:
        socket='hand_'+side
    grip=next((name for name in weapon_bones if re.search(r'handle|grip',name,re.I)),None)
    authored_grip=next((bone['name'] for bone in weapon.bones if weapon_joint(bone['name']) and
                       (bone['parent']<0 or not weapon_joint(weapon.bones[bone['parent']]['name']))),None)
    source_socket='weapon_'+side
    grip=grip or (source_socket if source_socket in weapon_bones else None) or alignment or authored_grip or (candidates[0] if candidates else None)
    grip=grip or next((bone['name'] for bone in weapon.bones if bone['parent']<0),None)
    if socket not in body_bones:
        if hand=='auto' and candidates:
            anchor=candidates[0]
            return body_bones[anchor]@np.linalg.inv(weapon_bones[anchor]),anchor
        raise ValueError('No '+socket+' socket exists on this body')
    return body_bones[socket]@np.linalg.inv(weapon_bones[grip] if grip else np.eye(4)),socket


def _selection(game_rel, weapons, *, unique, lobby_shape=None):
    config.validate_game_rel(game_rel)
    if weapons is None:
        weapons = []
    if not isinstance(weapons, list) or len(weapons) > 16:
        raise ValueError('Invalid weapon selection')
    if lobby_shape is None:
        skin = re.search(r'Characters/\d{4}/(\d{7})/', game_rel, re.I)
        rows = meshstudio.skin_meshes(skin[1]) if skin else []
    else:
        from atelier.handlers.lobby_forms import selected_form

        rows = selected_form(game_rel, lobby_shape)
    allowed = {row['game_rel']: row.get('attachment') for row in rows if row['kind'] == 'weapon'}
    selected, seen = [], set()
    for record in weapons:
        if (not isinstance(record, dict) or record.get('game_rel') not in allowed or
                record.get('hand', 'auto') not in ('auto', 'left', 'right', 'both')):
            raise ValueError('Choose a weapon belonging to this skin')
        path = record['game_rel']
        fixed = allowed[path] or meshstudio.body_attachment(path)
        pair = (path, 'auto' if fixed else record.get('hand', 'auto'))
        if pair not in seen or not (unique or fixed):
            selection = {'game_rel': pair[0], 'hand': pair[1]}
            if fixed:
                selection['attachment'] = fixed
            selected.append(selection)
            seen.add(pair)
    return selected


def _edited_source(game_rel, original, work, index):
    """Rebuild a saved edit in private staging, with its graft metadata."""
    from atelier.handlers import hair_swap
    if hair_swap.saved(game_rel):
        return meshedit.stage_mesh(game_rel, str(work / f'edited-{index}'))['uasset'][:-7]
    edited = Path(config.project_base(game_rel) + '.blend')
    if not edited.is_file() or meshreplace.is_original(game_rel):
        return original
    isolated = work / f'edited-source-{index}' / edited.name
    isolated.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(edited, isolated)
    graft = edited.with_suffix(edited.suffix + '.graft.json')
    if graft.is_file():
        shutil.copy2(graft, isolated.with_suffix(isolated.suffix + '.graft.json'))
    staged = meshedit.stage_mesh(game_rel, str(work / f'edited-{index}'),
                                 blend_path=str(isolated), base_path=original)
    return staged['uasset'][:-7]


def _stage_scene(game_rel, selected, stage, *, strict):
    from atelier.handlers.meshsurvey import WARNINGS, probe

    models, sources, prepared = {}, {}, {}
    records = [{'game_rel': game_rel, 'body': True}, *selected]
    for index, path in enumerate(dict.fromkeys(record['game_rel'] for record in records)):
        jobs.checkpoint()
        jobs.progress('Reading Blender mesh · ' + os.path.basename(path))
        original = meshstudio.complete_mesh_source(path)
        if path == game_rel:
            body_original = original
        source = _edited_source(path, original, stage, index)
        models[path], sources[path] = mesh.Mesh(source), source

    body = models[game_rel]
    attachments = {record['game_rel']: record.get('attachment') or meshstudio.body_attachment(record['game_rel'])
                   for record in selected}
    weapons = [models[path] for path, attachment in attachments.items() if not attachment]
    duplicates = meshstudio.embedded_weapon_slots(body, weapons) if weapons else set()
    warnings = []
    for index, (path, model) in enumerate(models.items()):
        jobs.checkpoint()
        jobs.progress('Preparing Blender materials · ' + os.path.basename(path))
        glb = stage / f'{index}.glb'
        mat_path = stage / f'{index}.materials.json'
        try:
            manifest = meshmat.build_manifest(path, model, work_base=sources[path],
                                              root=str(stage / 'textures'))
        except jobs.Cancelled:
            raise
        except Exception as error:
            issue = os.path.basename(path) + ': material preparation failed: ' + str(error)
            manifest = {'mesh': path, 'slots': {}, 'warnings': [issue], 'incomplete': [issue]}
        if strict and manifest.get('incomplete'):
            raise ValueError('Blender export could not read every material and texture: ' +
                             '; '.join(manifest['incomplete']))
        warnings.extend(manifest.get('warnings', ()))
        if strict:
            warnings.extend(WARNINGS.get(warning, warning) for warning in probe(sources[path])['warnings'])
        if path == game_rel and duplicates:
            slot_names = mesh.material_slot_names(model.materials)
            for index_to_hide in duplicates:
                row = manifest['slots'].get(slot_names[index_to_hide])
                if row is not None and not row.get('hidden'):
                    row['hidden'] = True
                    row['presentation_only_hidden'] = True
        mat_path.write_text(json.dumps(manifest), encoding='utf-8')
        mesh.export_glb(model, 0, str(glb))
        prepared[path] = {'glb': str(glb), 'materials': str(mat_path)}

    parts = []
    sockets = mesh_sockets.load_weapon_sockets(game_rel, body_original, body.bones) if weapons else {}
    body_bones = _bones(body) if sockets else {}
    for record in records:
        path = record['game_rel']
        attachment = attachments.get(path)
        hand_choice = record.get('hand', 'auto')
        hands = ('right', 'left') if hand_choice == 'both' else (hand_choice,)
        for hand in hands:
            transform, anchor = ((np.eye(4), 'body') if record.get('body')
                                 else attachment_transform(body, models[path], hand, attachment=attachment))
            name = os.path.basename(path) + ((' · ' + hand) if len(hands) > 1 else '')
            part = {'game_rel': path, 'name': name, **prepared[path], 'anchor': anchor}
            if anchor in sockets:
                socket = sockets[anchor]
                offset = socket.world @ np.linalg.inv(body_bones[anchor])
                transform = offset @ transform
                part.update(socket=socket.name, socket_offset=offset.tolist())
            parts.append({**part, 'transform': transform.tolist()})
    return parts, warnings


def export(game_rel, weapons=None, *, lobby_shape=None):
    selected = _selection(game_rel, weapons, unique=False, lobby_shape=lobby_shape)
    target = destination(game_rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.prepare-', dir=target.parent) as temporary:
        scratch = Path(temporary)
        parts, warnings = _stage_scene(game_rel, selected, scratch, strict=True)
        scene = scratch / 'scene.blend'
        audit = scratch / 'scene.json'
        manifest = scratch / 'assembly.json'
        manifest.write_text(json.dumps({'parts': parts, 'output': str(scene), 'report': str(audit)}),
                            encoding='utf-8')
        jobs.progress('Packing Blender scene and checking every texture connection…')
        meshedit._run_blender('assemble_studio.py', [str(manifest)], 'PORT')
        report = json.loads(audit.read_text(encoding='utf-8'))
        warnings.extend(report.get('warnings', ()))
        report['parts'] = [{key: value for key, value in part.items() if key not in ('glb', 'materials')}
                           for part in parts]
        materials = [row for part in report['materials'] for row in part['materials']]
        warnings.insert(0, 'Deformation bones and weights are included. Game physics and animation controls are not recreated in Blender.')
        if any(row.get('auxiliary') for row in materials):
            warnings.append('Game-specific shader effects are retained as named auxiliary inputs; their animation is not reproduced.')

        # Publish the scene and its audit together, keeping the prior complete pair on failure.
        published_scene = scratch / target.name
        os.replace(scene, published_scene)
        published_report = published_scene.with_suffix('.materials.json')
        published_report.write_text(json.dumps(report, indent=2), encoding='utf-8')
        jobs.checkpoint()
        jobs.begin_publication('Saving Blender scene…')
        publish_files([str(published_scene), str(published_report)], str(target.parent))
    return {'ok': True, 'blend': str(target), 'meshes': len(report['meshes']),
            'textures': len(report['images']), 'materials': len(materials),
            'warnings': list(dict.fromkeys(warnings)), 'material_report': report}


def send_to_blender(game_rel, weapons=None, *, lobby_shape=None):
    """Stage a scene for the resident add-on, and wait for Blender's receipt."""
    from atelier import blender_bridge

    selected = _selection(game_rel, weapons, unique=True, lobby_shape=lobby_shape)
    root = blender_bridge.bridge_root()
    blender_bridge.require_current_addon(blender_bridge.receiver_status(root))
    job_id = blender_bridge.new_job_id()
    stage = root / 'staging' / job_id
    stage.mkdir(parents=True, exist_ok=False)
    submitted = False
    started = time.perf_counter()
    try:
        parts, warnings = _stage_scene(game_rel, selected, stage, strict=False)
        jobs.checkpoint()
        jobs.progress('Sending model to running Blender…')
        receiver = blender_bridge.submit(root, job_id, parts)
        submitted = True
        ack = blender_bridge.await_receipt(root, job_id, receiver=receiver, checkpoint=jobs.checkpoint)
        warnings.extend(ack.get('warnings', []))
        return {'ok': True, 'meshes': ack.get('meshes', 0), 'live': True,
                'warnings': list(dict.fromkeys(warnings)),
                'seconds': round(time.perf_counter() - started, 3),
                'note': 'Save your Blender file to keep these imported edits.'}
    finally:
        if submitted:
            (root / 'requests' / (job_id + '.json')).unlink(missing_ok=True)
        # Once claimed, Blender owns staging until its import ends.
        if not (root / 'requests' / (job_id + '.processing')).exists():
            shutil.rmtree(stage, ignore_errors=True)
