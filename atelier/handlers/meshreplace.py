# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Stage model replacements on the game's skeleton and validate every cooked LOD."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile

from atelier import config, jobs
from atelier.storage import atomic_json, publish_project_files

MODEL_EXTENSIONS={'.blend','.fbx','.glb','.psk','.pskx','.uasset','.zip'}
COMPANIONS={'.uexp','.ubulk','.json','.png'}
IMPORT_DEFAULTS={'keep_skeleton':True,'keep_weights':True,'keep_morphs':True}
_NAMED_COSTUME_BODY = re.compile(r'Characters/(\d{4})/(\d{7})/Meshes/(SK_\1_\2(?:_Lobby)?)', re.I)


def _slot_choices(value, *, donors=False):
    if not isinstance(value, dict) or len(value) > 128:
        raise ValueError('Choose at most 128 named material slots.')
    result = {}
    for source, target in value.items():
        if any(not isinstance(name, str) or not name.strip() or len(name) > 480 or
               not name.isprintable() for name in (source, target)):
            raise ValueError('Choose valid material slot names.')
        if donors:
            target = target.removeprefix('/Game/Marvel/').removesuffix('.uasset')
            config.validate_game_rel(target)
            if not target.rsplit('/', 1)[-1].startswith('MI_'):
                raise ValueError('Choose an installed material instance.')
        result[source] = target
    return result


def validate_material_donors(donors, slots, imported):
    if not donors:
        return {}
    from atelier.handlers.material import _material_path
    used = {name for row in imported for name in row['targets']}
    for slot, path in donors.items():
        if slot not in slots or slot not in used:
            raise ValueError('Donor materials can only be linked to slots used by imported faces.')
        if _material_path(path) != path:
            raise ValueError('Select the donor material’s exact Library path.')
    return donors


def import_options(options=None):
    options = dict(options) if isinstance(options, dict) else options
    if options is not None:
        if not isinstance(options,dict):raise ValueError('Invalid model import options')
        for key,value in options.items():
            if key in ('material_slot_map', 'material_donors'):
                options[key] = _slot_choices(value, donors=key=='material_donors')
            elif key=='source_units':
                if value not in ('auto','metres','centimetres'):raise ValueError('Choose valid PSK units')
            elif key in ('normal_encoding','pbr_layout','ao_channel'):
                from atelier.handlers.meshtextures import CHOICES
                if value not in CHOICES[key]:raise ValueError('Choose valid texture packing options')
            elif key in ('scale','rotate_x','rotate_y','rotate_z','offset_x','offset_y','offset_z'):
                limit=1000 if key=='scale' else 360 if key.startswith('rotate_') else 10000
                if type(value) not in (int,float) or not math.isfinite(value) or abs(value)>limit or key=='scale' and value<.001:
                    raise ValueError('Choose a valid model scale, rotation or offset')
            elif key not in {*IMPORT_DEFAULTS,'keep_parts','repair_weights','fit_weapon','ao_invert'} or type(value) is not bool:
                raise ValueError('Invalid model import option: '+str(key))
    return {**IMPORT_DEFAULTS,**(options or {})}


def digest(path):
    if not Path(path).is_file():return None
    with open(path,'rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def target_base(game_rel):
    config.validate_game_rel(game_rel)
    from atelier.web.browse import project_file_type
    if project_file_type(game_rel) != 'mesh':
        raise ValueError('Choose a mesh asset')
    return config.project_base(game_rel)


def add(game_rel):
    base=target_base(game_rel);path=Path(base+'.mesh.json')
    if not path.exists():atomic_json(str(path),{'version':1,'game_rel':game_rel,'state':'original'})
    return {'ok':True,'game_rel':game_rel,'state':json.loads(path.read_text(encoding='utf-8'))['state']}


def donor_previews(decoded, donors):
    from atelier.handlers import mesh
    from atelier.handlers.material import _base_colour_slot, _material_export, _original_document
    source_keys = mesh.material_slot_names(decoded.materials)
    preview_names = mesh.material_fnames(decoded.materials)
    material_previews = []
    for slot, donor_path in donors.items():
        doc = _original_document(donor_path)
        _material_export(doc, donor_path)
        base_colour = _base_colour_slot(doc)
        name = preview_names[source_keys.index(slot)]
        if preview_names.count(name) == 1:
            material_previews.append({'slot':name, 'texture':base_colour[1]['game_rel'] if base_colour else None})
    return material_previews


def prepare(game_rel,source,options=None,companions=(),*,review=False):
    from atelier.handlers import meshedit,mesh,mesh_gltf,meshsurvey
    if Path(source).suffix.lower()=='.zip':
        from atelier.handlers.meshtextures import unpack_archive
        jobs.progress('Reading the model and textures from the ZIP…')
        with tempfile.TemporaryDirectory(prefix='atelier-model-archive-') as unpacked:
            model,files=unpack_archive(source,unpacked)
            result=prepare(game_rel,model,options,[*files,*companions],review=review)
            result['archive_name']=Path(source).name
            return result
    base=target_base(game_rel);root=config.get_import_root()
    # Keep the stored legacy rig-options schema stable; coverage is an import
    # choice, enabled for a new replacement even when an older caller omits it.
    options={'keep_parts':True,'repair_weights':True,'fit_weapon':'/weapons/' in game_rel.lower(),**import_options(options)}
    suffixes=('.blend','.mesh.glb','.mesh.json')
    before={suffix:digest(base+suffix) for suffix in suffixes}
    source=Path(source)
    if source.suffix.lower() not in MODEL_EXTENSIONS:raise ValueError('Choose a model ZIP, BLEND, FBX, GLB, PSK or cooked Unreal mesh files')
    jobs.progress('Reading the original character skeleton…')
    original=meshedit._resolve_base(game_rel)
    report=meshsurvey.probe(original)
    if any(lod.get('blob')=='missing' for lod in report.get('lods',[])):
        from atelier.handlers.meshstudio import complete_mesh_source
        original=complete_mesh_source(game_rel)
        report=meshsurvey.probe(original)
    if report['status']!='ok':raise ValueError(meshsurvey.verdict_text(report))
    with tempfile.TemporaryDirectory(prefix='atelier-model-replacement-') as temporary:
        work=Path(temporary)
        from atelier.handlers import meshtextures
        bundle=meshtextures.prepare(game_rel,source,companions,options,work/'bundle',original)
        if source.suffix.lower()=='.uasset':
            if not source.with_suffix('.uexp').is_file():raise ValueError('Select the cooked .uasset and its matching .uexp together; include .ubulk when present')
            donor=mesh.Mesh(str(source.with_suffix('')))
            imported=work/'source.glb';mesh.export_glb(donor,0,str(imported))
        else:imported=source
        template=work/'template.blend'
        # Measure ActorX units against cooked parent-local translations directly,
        # independently of Blender's object transforms and editing armature.
        reference=work/'reference-bones.json'
        bones=mesh.Mesh(original).bones if source.suffix.lower() in ('.psk','.pskx') else []
        atomic_json(str(reference),{bone['name']:(bones[bone['parent']]['name'],
            sum(value*value for value in bone['translation'])**.5/100)
            for bone in bones if bone['parent']>=0})
        jobs.progress('Preparing the default skeleton and material slots…')
        meshedit.extract_blend(game_rel,base_path=original,blend_path=str(template),with_materials=False)
        candidate=work/(Path(base).name+'.blend');summary=work/'report.json'
        jobs.progress('Applying the character skeleton and transferring weights…')
        source_info = {}
        if imported.suffix.lower() == '.glb' and mesh_gltf.is_preview_source(imported):
            source_info['preview_basis'] = True
            # Names such as SK_Body are reused across assets. The canonical
            # costume name identifies the body and distinguishes its Lobby form.
            target = _NAMED_COSTUME_BODY.fullmatch(game_rel)
            if target and mesh_gltf.is_preview_source(imported, mesh_name=target[3]):
                source_info['material_slots'] = mesh.material_slot_names(mesh.Mesh(original).materials)
        meshedit._run_blender('replacement_to_blend.py', [
            str(template), str(imported), str(candidate), str(summary), json.dumps(options), str(reference),
            json.dumps(source_info),
        ], 'REPLACEMENT')
        info=json.loads(summary.read_text(encoding='utf-8'))
        jobs.checkpoint();jobs.progress('Validating every LOD and the Unreal package…')
        validation=work/'validation'
        donors=validate_material_donors(options.get('material_donors',{}),info.get('materials',[]),info.get('imported_slots',[]))
        rebuilt=meshedit.stage_mesh(game_rel,str(validation),blend_path=str(candidate),base_path=original,
                                   preserve_parts=info.get('preserved_parts',[]),material_donors=donors)
        info['material_donors']=donors
        if donors:
            info['material_previews'] = donor_previews(mesh.Mesh(str(Path(rebuilt['uasset']).with_suffix(''))), donors)
        info['lods']=len(rebuilt['applied'])
        info['morph_targets']=max((lod.get('morph_targets',0) for lod in rebuilt['applied']),default=0)
        info['morph_vertices']=sum(lod.get('morph_vertices',0) for lod in rebuilt['applied'])
        info['repaired_weight_vertices']=rebuilt['applied'][0].get('repaired_weight_vertices',0) if rebuilt['applied'] else 0
        info['options']=options
        info['material_bundle']=bundle['summary'] if bundle else None
        info['warnings']=[meshsurvey.WARNINGS.get(w,w) for w in report.get('warnings',[]) if w!='morphs']
        if info.get('source_scale',{} ) and info['source_scale']['detected'] and info['source_scale']['matching_bones']<4:
            info['warnings'].append('PSK units could not be confirmed from matching bones. Review the size in 3D or choose metres or centimetres explicitly')
        preview=work/(Path(base).name+'.mesh.glb')
        # Parse the rebuilt cooked result before publication. The preview therefore
        # uses the exact original skeleton and geometry that the mod will contain.
        verified=mesh.Mesh(str(Path(rebuilt['uasset']).with_suffix('')))
        cooked_report=meshsurvey.probe(str(Path(rebuilt['uasset']).with_suffix('')))
        if cooked_report['status']!='ok':raise ValueError(meshsurvey.verdict_text(cooked_report))
        expected=mesh.Mesh(original).bones
        info['skeleton_preserved']=verified.bones==expected
        info['rig_bones']=len(expected)
        if options['keep_skeleton'] and not info['skeleton_preserved']:raise ValueError('The rebuilt model changed the original skeleton')
        if [(b['name'],b['parent']) for b in verified.bones]!=[(b['name'],b['parent']) for b in expected]:raise ValueError('The replacement skeleton is incompatible with this character')
        mesh.export_glb(verified,0,str(preview),with_morphs=options['keep_morphs'],for_preview=True)
        if bundle:
            jobs.progress('Connecting the imported textures in Blender…')
            meshedit._run_blender('wire_import_materials.py',[str(candidate),str(bundle['manifest'])],'IMPORT_MATERIALS')
        record=work/(Path(base).name+'.mesh.json')
        atomic_json(str(record),{'version':1,'game_rel':game_rel,'state':'replacement',
            'source_name':source.name,'source_format':source.suffix.lower(),'options':options,'validation':info,
            'bundle':bundle['record'] if bundle else None,'blend_sha256':digest(candidate),
            'material_donors':donors})
        changes=[{'path':os.path.relpath(base+suffix,root).replace('\\','/'),'before':before[suffix],'source':str(path)}
                 for suffix,path in zip(suffixes,(candidate,preview,record))]
        if bundle:changes.extend(bundle['changes'])
        if review:
            from atelier.handlers.meshfit_preview import remember
            jobs.checkpoint()
            token=remember(root,game_rel,str(preview),str(candidate),changes,info)
            return {'ok':True,'game_rel':game_rel,'state':'fit-preview','fit_token':token,'validation':info}
        jobs.checkpoint();jobs.begin_publication('Saving the validated replacement…')
        publish_project_files(root,changes)
    return {'ok':True,'game_rel':game_rel,'state':'replacement','validation':info}


def stage_original(game_rel,stage):
    """An added, unchanged mesh can share the mod with other edits without Blender."""
    from atelier.handlers import meshedit
    from atelier.paths import pak_game_path
    source=meshedit._resolve_base(game_rel)
    destination=Path(stage,*pak_game_path(game_rel).split('/'))
    destination.parent.mkdir(parents=True,exist_ok=True)
    for extension in ('.uasset','.uexp','.ubulk'):
        if Path(source+extension).is_file():shutil.copy2(source+extension,str(destination)+extension)
    return {'applied':[],'uasset':str(destination)+'.uasset','unchanged':True}


def is_original(game_rel):
    base=target_base(game_rel)
    try: record=json.loads(Path(base+'.mesh.json').read_text(encoding='utf-8'))
    except (OSError,ValueError): return False
    return record.get('state')=='original' and (not Path(base+'.blend').exists() or
        record.get('original_blend_sha256')==digest(base+'.blend'))


def revert(game_rel):
    from atelier.handlers import meshedit,mesh,hair_swap
    base=target_base(game_rel);root=config.get_import_root()
    swap = hair_swap.saved(game_rel)
    old_preview = None
    if swap:
        hair_swap._check_project(game_rel)
        old_preview = digest(base+'.mesh.glb')
        if old_preview and old_preview != swap.get('preview_sha256'):
            raise ValueError('The saved hair preview has changed. Move the changed GLB aside before restoring.')
    suffixes=('.blend','.mesh.glb','.mesh.json') if Path(base+'.blend').is_file() else ('.mesh.json',)
    before={suffix:digest(base+suffix) for suffix in suffixes}
    with tempfile.TemporaryDirectory(prefix='atelier-model-original-') as temporary:
        work=Path(temporary);record={'version':1,'game_rel':game_rel,'state':'original'}
        if '.blend' in suffixes:
            jobs.progress('Restoring the original model and skeleton…')
            candidate=work/'original.blend'
            original=meshedit._resolve_base(game_rel)
            meshedit.extract_blend(game_rel,base_path=original,blend_path=str(candidate),with_materials=False)
            preview=work/'original.mesh.glb'
            mesh.export_glb(mesh.Mesh(original),0,str(preview),with_morphs=True,for_preview=True)
            record['original_blend_sha256']=digest(candidate)
            files=(candidate,preview,work/'original.mesh.json')
        else: files=(work/'original.mesh.json',)
        atomic_json(str(files[-1]),record)
        jobs.checkpoint();jobs.begin_publication('Restoring the original model…')
        changes = [{'path':os.path.relpath(base+suffix,root),'before':before[suffix],'source':str(path)}
                   for suffix,path in zip(suffixes,files)]
        if old_preview:
            changes.append({'path':os.path.relpath(base+'.mesh.glb',root),'before':old_preview,'remove':True})
        publish_project_files(root,changes)
    return {'ok':True,'game_rel':game_rel,'state':'original'}


def preview(game_rel):
    from atelier.handlers import meshedit,mesh
    base=target_base(game_rel);blend=Path(base+'.blend');target=Path(base+'.mesh.glb')
    if not blend.is_file():
        from atelier.added_assets import source_base
        original = source_base(game_rel)
        if not original:
            return None
        if not mesh.is_current_preview(target):
            descriptor, temporary = tempfile.mkstemp(suffix='.glb', prefix='.added-mesh-preview-', dir=target.parent)
            os.close(descriptor)
            try:
                mesh.export_glb(mesh.Mesh(original), 0, temporary, for_preview=True)
                os.replace(temporary, target)
            finally:
                Path(temporary).unlink(missing_ok=True)
        return str(target)
    if not mesh.is_current_preview(target) or target.stat().st_mtime_ns<blend.stat().st_mtime_ns:
        descriptor,temporary=tempfile.mkstemp(suffix='.glb',prefix='.mesh-preview-',dir=target.parent);os.close(descriptor)
        try:
            output=meshedit._run_blender('blend_to_glb.py',[str(blend),temporary,'1','preview'],'GLB')
            options=import_options(json.loads(next((line[len('ATELIER_IMPORT_OPTIONS '):] for line in output.splitlines() if line.startswith('ATELIER_IMPORT_OPTIONS ')),'{}')))
            original=mesh.Mesh(meshedit._resolve_base(game_rel))
            if not options['keep_skeleton']:original.apply_skeleton_from_glb(temporary)
            original.rebuild_lod(0,mesh.glb_to_sections(original,0,temporary),keep_morphs=options['keep_morphs'])
            mesh.export_glb(original,0,temporary,with_morphs=options['keep_morphs'],for_preview=True)
            os.replace(temporary,target)
        finally:Path(temporary).unlink(missing_ok=True)
    return str(target)
