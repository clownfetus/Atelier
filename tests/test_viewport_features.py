# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Original comparisons, capture validation and idle discovery use disposable data."""
import atexit
from io import BytesIO
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='atelier-viewer-tests-')
os.environ['ATELIER_DATA_DIR'] = _data.name
from atelier.web import routes as R
from atelier.handlers import animation as A, dye as D
from atelier.web.showcase import capture_frames, encode_turntable


def cleanup():
    R.shutdown(5)
    _data.cleanup()


atexit.register(cleanup)


def png(color, size=(20,20)):
    buffer = BytesIO()
    Image.new('RGB',size,color).save(buffer,'PNG')
    return buffer.getvalue()


class Showcase(unittest.TestCase):
    def test_turntable_preserves_transparent_backdrop_alpha(self):
        frames=[]
        for color in ((255,0,0,0),(0,255,0,128)):
            output=BytesIO(); Image.new('RGBA',(20,20),color).save(output,'PNG');frames.append(BytesIO(output.getvalue()))
        with Image.open(BytesIO(encode_turntable(frames))) as image:
            self.assertEqual(image.convert('RGBA').getpixel((0,0))[3],0)
            image.seek(1)
            self.assertEqual(image.convert('RGBA').getpixel((0,0))[3],128)

    def test_roundtrip_is_animated_and_keeps_frame_dimensions(self):
        frames = [png('red'),png('blue')]
        payload = b'ATC1'+struct.pack('<I',2)+b''.join(struct.pack('<I',len(f))+f for f in frames)
        encoded = encode_turntable(capture_frames(BytesIO(payload)))
        with Image.open(BytesIO(encoded)) as image:
            self.assertEqual(image.n_frames,2)
            self.assertEqual(image.size,(20,20))

    def test_rejects_truncated_oversized_and_mismatched_frames(self):
        for payload in (b'',b'ATC1'+struct.pack('<I',49),b'ATC1'+struct.pack('<II',2,100)+b'x'):
            with self.assertRaises(ValueError): capture_frames(BytesIO(payload))
        for frames in ([png('red')],[png('red'),png('blue',(30,20))],[png('red',(1025,1)),png('blue',(1025,1))]):
            with self.assertRaises(ValueError): encode_turntable([BytesIO(frame) for frame in frames])


class OriginalComparisons(unittest.TestCase):
    def test_saved_texture_precedes_native_reader_and_original_bypasses_the_edit(self):
        from atelier import import_server
        with tempfile.TemporaryDirectory() as workspace:
            root=Path(workspace);edited=root/'edited.png';edited.write_bytes(png('red'))
            native=root/'native.png';native.write_bytes(png('blue'))
            with patch.object(R,'_import_base',return_value=str(edited.with_suffix(''))), \
                 patch.object(import_server,'available',return_value=True), \
                 patch.object(import_server,'texture',return_value=str(native)) as read:
                self.assertEqual(R._texture_png('Characters/Test/Body'),str(edited))
                read.assert_not_called()
                self.assertEqual(R._texture_png('Characters/Test/Body',original=True),str(native))
                read.assert_called_once()

    def test_original_texture_ignores_project_png_without_replacing_it(self):
        with tempfile.TemporaryDirectory() as workspace:
            root=Path(workspace); edited=root/'edited.png'; edited.write_bytes(png('red'))
            original=root/'cache'/'Body.png'; original.parent.mkdir(); original.write_bytes(png('blue'))
            before=edited.read_bytes()
            with patch.object(R,'_import_base',return_value=str(edited.with_suffix(''))), patch.object(R,'project_base',return_value=str(original.with_suffix(''))):
                self.assertEqual(R._texture_png('Characters/Test/Body'),str(edited))
                self.assertEqual(R._texture_png('Characters/Test/Body',original=True),str(original))
            self.assertEqual(edited.read_bytes(),before)

    def test_original_dye_uses_original_params_and_texture_inputs(self):
        info={'textures':{'DyeingTexture':'Mask','BaseColor':'Diffuse'},'colors':[{'name':'Region 1 - ColorA','rgba':[1,0,0,1]}]}
        with tempfile.TemporaryDirectory() as workspace, patch.object(D.M,'read_material_original',return_value=info), patch.object(D.M,'read_material',side_effect=AssertionError('Project material read')), patch.object(D,'_tex_image',return_value=Image.new('RGBA',(8,8),(255,255,255,36))) as images:
            target=Path(workspace)/'original.png'
            D.dye_preview('Characters/Test/MI_Body',original=True,size=8,out_path=str(target))
            self.assertTrue(target.is_file())
            self.assertTrue(all(call.kwargs.get('original') for call in images.call_args_list))


class MaterialLoading(unittest.TestCase):
    def preview(self, prefetch_error=None, textures=False, concurrent=False):
        from atelier import config
        from atelier.handlers import meshstudio, texture
        project = Path(config.project_dir('Preview batch fixture'))
        project.mkdir(parents=True, exist_ok=True)
        bindings = [
            {'key': 'body::0', 'slot_name': 'Body', 'game_rel': 'Characters/Test/MI_Body'},
            {'key': 'body::1', 'slot_name': 'Hair', 'game_rel': 'Characters/Test/MI_Hair'},
            {'key': 'body::2', 'slot_name': 'Unmapped', 'game_rel': None},
        ]
        seen = []
        barrier = threading.Barrier(2) if concurrent else None
        def prefetch(paths):
            self.assertEqual(config.get_import_root(), str(project))
            seen.append(('prefetch', paths))
            if prefetch_error:
                raise prefetch_error
        def read(path, cache_only=False):
            self.assertTrue(cache_only)
            self.assertEqual(config.get_import_root(), str(project))
            seen.append(('read', path))
            if barrier:
                barrier.wait(timeout=5)
            maps = {}
            if textures:
                maps = {'BaseColor': 'Characters/Test/T_Diffuse', 'Normal': 'Characters/Test/T_UnusedNormal'}
                if path.endswith('MI_Body'):
                    maps['Opacity'] = 'Characters/Test/T_Opacity'
                else:
                    maps.update(DyeingTexture='Characters/Test/T_Mask', Emissive='Characters/Test/T_Emissive')
            return {'colors': [{'name': 'Tint', 'rgba': [1, 0, 0, 1]}], 'textures': maps, 'scalars': []}
        body = json.dumps({'skin_id': '1029100', 'meshes': [{'game_rel': 'Characters/Test/SK_Body'}]}).encode()
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO='/api/skin_materials', REQUEST_METHOD='POST',
                   CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(body)),
                   HTTP_X_ATELIER_PROJECT='Preview%20batch%20fixture', **{'wsgi.input': BytesIO(body)})
        statuses = []
        with patch.object(meshstudio, 'material_bindings', return_value=iter(bindings)), \
             patch.object(texture, 'prefetch_exact', side_effect=prefetch), \
             patch.object(R, 'read_material', side_effect=read):
            response = R.app(env, lambda status, headers, exc_info=None: statuses.append(status))
            try:
                result = json.loads(b''.join(response))
            finally:
                if hasattr(response, 'close'):
                    response.close()
        self.assertTrue(statuses[0].startswith('200'), statuses)
        self.assertTrue(result['ok'])
        self.assertEqual(list(result['materials']), ['body::0', 'body::1', 'body::2'])
        self.assertEqual(result['materials']['body::0']['colors'][0]['rgba'], [1, 0, 0, 1])
        self.assertEqual(result['materials']['body::2']['colors'], [])
        self.assertFalse(list(project.iterdir()), 'Preview must not add project edits')
        return seen

    def test_cold_preview_prefetches_before_reading_parameters_in_the_originating_project(self):
        seen = self.preview()
        self.assertEqual(seen[0], ('prefetch', ['Characters/Test/MI_Body', 'Characters/Test/MI_Hair', None]))
        self.assertCountEqual([row[1] for row in seen[1:]], ['Characters/Test/MI_Body', 'Characters/Test/MI_Hair'])

    def test_conversions_overlap_and_retain_the_request_project(self):
        self.preview(concurrent=True)

    def test_prefetches_only_viewport_texture_channels_and_shared_dye_inputs_once(self):
        seen = self.preview(textures=True)
        self.assertEqual(seen[-1], ('prefetch', ['Characters/Test/T_Diffuse', 'Characters/Test/T_Opacity',
                                               'Characters/Test/T_Emissive', 'Characters/Test/T_Mask']))

    def test_failed_batch_falls_back_to_individual_material_reads(self):
        seen = self.preview(OSError('Fixture native extractor unavailable'))
        self.assertEqual(len([row for row in seen if row[0] == 'read']), 2)

    def test_iron_man_keeps_dissolved_ability_materials_off_only_on_the_body(self):
        from atelier.handlers import meshstudio

        stock = 'Characters/1034/1034001'
        skin = 'Characters/1034/1034300'
        body = skin + '/Meshes/SK_1034_1034300'
        weapon = skin + '/Weapons/FloatingGun/Meshes/SK_WP_1034300_FloatingGun_01'
        parent = stock + '/Weapons/FloatingGun/Materials/MI_1034001_FloatingGun_Weapon_02'
        dormant = skin + '/Weapons/Railgun/Materials/MI_1034300_Railgun_Weapon_02'
        active = skin + '/Weapons/Railgun/Materials/MI_Active'
        lookalike = skin + '/Materials/MI_Lookalike'
        masked = {'blend_mode': 'BLEND_Masked', 'opacity': 1}
        master = {'parent': 'M_1034001_Weapon01', 'parent_path': stock + '/Materials/M_1034001_Weapon01'}
        derived = {**masked, 'parent': parent.rsplit('/', 1)[-1], 'parent_path': parent}
        records = {
            parent: {'surface': {**masked, **master}, 'scalars': [{'name': 'DissolveProcess', 'value': 1}]},
            dormant: {'surface': derived},
            active: {'surface': derived, 'scalars': [{'name': 'DissolveProcess', 'value': 0}]},
            lookalike: {'surface': {**masked, **master, 'parent_path': 'Other/M_1034001_Weapon01'},
                        'scalars': [{'name': 'DissolveProcess', 'value': 1}]},
        }
        bindings = [
            {'key': key, 'mesh_game_rel': mesh, 'game_rel': material, 'slot_index': i, 'hidden': key == 'saved'}
            for i, (key, mesh, material) in enumerate((('idle', body, dormant), ('prop', weapon, dormant),
                                                       ('active', body, active), ('custom', body, lookalike),
                                                       ('saved', body, dormant)))
        ]
        data = json.dumps({'skin_id': '1034300', 'meshes': [{'game_rel': path} for path in (body, weapon)]}).encode()
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO='/api/skin_materials', REQUEST_METHOD='POST',
                   CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(data)), **{'wsgi.input': BytesIO(data)})
        with patch.object(meshstudio, 'material_bindings', return_value=bindings), \
                patch.object(R.import_server, 'available', return_value=True), \
                patch.object(R, 'read_material', side_effect=lambda path, **_: records[path]):
            response = R.app(env, lambda status, headers, exc_info=None: self.assertTrue(status.startswith('200')))
            try:
                surfaces = json.loads(b''.join(response))['materials']
            finally:
                if hasattr(response, 'close'):
                    response.close()
        for binding in bindings:
            key = binding['key']
            result = surfaces[key]
            self.assertEqual({key: result.get(key) for key in binding}, binding)
            self.assertEqual(result.get('preview_ability_weapon', False), key in ('idle', 'saved'))
            self.assertEqual(result['surface']['opacity'], 1)
            self.assertNotIn('preview_omitted', result['surface'])
        self.assertEqual(records[dormant]['surface']['opacity'], 1)

    def test_iron_man_lobby_reads_textured_preview_source_and_keeps_hidden_material_identity(self):
        from atelier import config
        from atelier.handlers import meshstudio

        Path(config.project_dir('Preview batch fixture')).mkdir(parents=True, exist_ok=True)
        stock = 'Characters/1034/1034001'
        body = stock + '/Meshes/SK_1034_1034001_Lobby'
        source = stock + '/Weapons/EnergyBeamEmitter/Materials/MI_1034001_EnergyBeamEmitter_Weapon'
        diffuse = stock + '/Weapons/EnergyBeamEmitter/Textures/T_1034001_EnergyBeamEmitter_Weapon_D'
        binding = {'key': 'body::14', 'mesh_game_rel': body, 'game_rel': 'Characters/Common/Materials/M_Hide',
                   'slot_index': 14, 'slot_name': 'M_Hide_01', 'hidden': True, 'preview_game_rel': source}
        params = {'surface': {'parent': 'M_1034001_Weapon01', 'parent_path': stock + '/Materials/M_1034001_Weapon01',
                              'blend_mode': 'BLEND_Masked', 'opacity': 1},
                  'scalars': [{'name': 'DissolveProcess', 'value': 1}], 'textures': {'BaseColor': diffuse}}
        data = json.dumps({'skin_id': '1034001', 'meshes': [{'game_rel': body, 'lobby_shape': '0'}]}).encode()
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO='/api/skin_materials', REQUEST_METHOD='POST',
                   CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(data)),
                   HTTP_X_ATELIER_PROJECT='Preview%20batch%20fixture', **{'wsgi.input': BytesIO(data)})
        with patch.object(meshstudio, 'material_bindings', return_value=[binding]), \
                patch.object(R.import_server, 'available', return_value=True), \
                patch.object(R.import_server, 'source_version', return_value='fixture'), \
                patch.object(R._custom_tex, 'assignments', return_value={
                    'BaseColor': {'name': 'T_ProjectPod_D', 'file': 'project-pod.png'},
                }) as assignments, \
                patch.object(R, 'read_material', return_value=params) as read:
            response = R.app(env, lambda status, headers, exc_info=None: self.assertTrue(status.startswith('200')))
            material = json.loads(b''.join(response))['materials']['body::14']
        read.assert_called_once_with(source, cache_only=True)
        assignments.assert_called_once_with(source)
        self.assertEqual({key: material.get(key) for key in binding}, binding)
        self.assertNotIn('material_error', material, material.get('material_error'))
        self.assertEqual(material['texture_roles']['basecolor'], diffuse)
        self.assertIn('project-pod.png', material['texture_urls']['basecolor'])
        self.assertIs(material['preview_ability_weapon'], True)
        self.assertFalse(material.get('preview_hidden'))
        self.assertIsNone(material['token'])


class IdleDiscovery(unittest.TestCase):
    mesh='Characters/1029/1029100/Meshes/10291/SK_Test'

    def test_candidates_prefer_matching_rig_and_exclude_halfbody_and_aimoffset(self):
        entries=[(p,'pak','Marvel/Content/Marvel/') for p in [
            'Characters/1029/1029001/Animations/10290/HeroDetails/Lobby_Stand_Idle.uasset',
            'Characters/1029/1029001/Animations/10291/HeroDetails/Lobby_Half_Idle.uasset',
            'Characters/1029/1029001/Animations/10291/HeroDetails/Lobby_Stand_Idle_AO.uasset',
            'Characters/1029/1029001/Animations/10291/HeroDetails/Lobby_Stand_Idle.uasset',
            'Characters/1035/1035001/Animations/10351/HeroDetails/Lobby_Stand_Idle.uasset']]
        with patch('atelier.index.ensure_index',return_value=entries):
            candidates=A.idle_candidates(self.mesh)
        self.assertEqual(len(candidates),2)
        self.assertIn('/Animations/10291/',candidates[0]['game_rel'])

    def test_own_hero_details_idle_is_a_fallback_when_standing_rigs_differ(self):
        mesh = 'Characters/1056/1056501/Meshes/SK_1056_1056501_Lobby'
        root = 'Characters/1056'
        normal = f'{root}/1056001/Animations/HeroDetails/Lobby_Stand_Idle'
        hover = f'{root}/1056501/Animations/HeroDetails/HoverIdle'
        other = f'{root}/1056502/Animations/HeroDetails/HoverIdle'
        entries = [(path + '.uasset', 'pak', 'Marvel/Content/Marvel/') for path in (normal, hover, other)]
        with patch('atelier.index.ensure_index', return_value=entries):
            self.assertEqual([item['game_rel'] for item in A.idle_candidates(mesh)], [normal, hover])
            listing = {item['game_rel']: item['is_idle'] for item in A.animation_candidates(mesh, labels={})}
            self.assertEqual(listing, {normal: True, hover: True, other: False})

    def test_decoder_rejects_unlisted_and_invalid_paths_before_running_native_tools(self):
        with patch.object(A,'idle_candidates',return_value=[]), patch.object(A.hostos,'run_exe') as run:
            with self.assertRaises(ValueError): A.decode_idle(self.mesh,'Characters/1035/Idle')
            with self.assertRaises(ValueError): A.decode_idle(self.mesh,'../outside')
            run.assert_not_called()

    def test_flat_mesh_folders_discover_body_idle_without_weapon_or_partial_clips(self):
        entries=[(p,'pak','Marvel/Content/Marvel/') for p in [
            'Characters/1057/1057001/Animations/HeroDetails/Lobby_Stand_Idle.uasset',
            'Characters/1057/1057001/Animations/HeroDetails/Lobby_Half_Idle.uasset',
            'Characters/1057/1057001/Weapons/Animations/Lobby_Stand_Idle.uasset']]
        with patch('atelier.index.ensure_index',return_value=entries):
            for name in ('SK_1057_1057001','SK_1057_1057001_Lobby'):
                candidates=A.idle_candidates('Characters/1057/1057001/Meshes/'+name)
                self.assertEqual(len(candidates),1)
                self.assertIn('/Animations/HeroDetails/',candidates[0]['game_rel'])

    def test_deadpool_prefers_the_standing_clip_that_keeps_the_katanas_on_his_back(self):
        root = 'Characters/1057/1057001/Animations/'
        standing = root + 'HeroDetails/Lobby_Stand_Idle'
        gameplay = root + 'Idle_N'
        entries = [(path + '.uasset', 'pak', 'Marvel/Content/Marvel/') for path in (gameplay, standing)]
        with patch('atelier.index.ensure_index', return_value=entries):
            for skin in ('1057001', '1057002'):
                mesh = f'Characters/1057/{skin}/Meshes/SK_1057_{skin}'
                self.assertEqual([item['game_rel'] for item in A.idle_candidates(mesh)], [standing, gameplay])

    def test_white_fox_uses_the_authored_fox_idle_only_on_the_transformed_rig(self):
        normal = 'Characters/1060/1060001/Animations/HeroDetails/Lobby_Stand_Idle'
        fox = 'Characters/1060/1060001/Animations/10601/Idle_Fox'
        entries = [(path + '.uasset', 'pak', 'Marvel/Content/Marvel/') for path in (normal, fox)]
        with patch('atelier.index.ensure_index', return_value=entries):
            body = A.idle_candidates('Characters/1060/1060501/Meshes/10600/SK_10600_1060501')
            transformed = A.idle_candidates('Characters/1060/1060501/Meshes/10601/SK_10601_1060501')
        self.assertEqual([row['game_rel'] for row in body], [normal])
        self.assertEqual(transformed[0]['game_rel'], fox)

    def test_both_meshes_prefer_the_full_body_lobby_idle_and_keep_gameplay_available(self):
        entries=[(p,'pak','Marvel/Content/Marvel/') for p in [
            'Characters/1024/1024001/Animations/HeroDetails/Lobby_Stand_Idle.uasset',
            'Characters/1024/1024001/Animations/Idle_N.uasset',
            'Characters/1024/1024001/Animations/Idle_C.uasset',
            'Characters/1024/1024001/Animations/AimOffset/Idle_N_AO_CC.uasset',
            'Characters/1024/1024001/Weapons/Animations/Idle_N.uasset']]
        with patch('atelier.index.ensure_index',return_value=entries):
            body=A.idle_candidates('Characters/1024/1024503/Meshes/SK_1024_1024503')
            lobby=A.idle_candidates('Characters/1024/1024503/Meshes/SK_1024_1024503_Lobby')
        self.assertEqual(len(body),2)
        for choices in (body, lobby):
            self.assertEqual([row['name'] for row in choices], ['Lobby_Stand_Idle', 'Idle_N'])
            self.assertEqual([row['is_lobby_idle'] for row in choices], [True, False])


class WorkbenchMotion(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1]

    def _run_node(self, script):
        import subprocess
        result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def _spring_harness(self):
        springs = json.dumps(str(self.ROOT / 'gui/motion/springs.js'))
        return (
            "const fs=require('fs'),vm=require('vm'),assert=require('assert');"
            "const state={mode:'full',palette:'studio',hidden:false,reduced:false,forced:false};"
            "const w={AtelierMotion:{},"
            "AtelierMotionPolicy:{mode:()=>state.mode,allows:t=>t<=(state.mode==='full'?3:state.mode==='calm'?1:0),query:()=>({get matches(){return state.reduced||state.forced;},addEventListener(){}})},"
            "matchMedia:q=>({get matches(){return q.includes('forced')?state.forced:state.reduced;},addEventListener(){}}),"
            "document:{get hidden(){return state.hidden;},documentElement:{dataset:{get palette(){return state.palette;},set palette(v){state.palette=v;},get motionMode(){return state.mode;},set motionMode(v){state.mode=v;}}},addEventListener(){},querySelectorAll:()=>[]},"
            "addEventListener(){},MutationObserver:class{observe(){}}};"
            "w.window=w;vm.createContext(w);"
            f"vm.runInContext(fs.readFileSync({springs},'utf8'),w);"
        )

    def test_model_arrival_spring_behavior(self):
        vp_path = json.dumps(str(self.ROOT / 'gui/viewport.js'))
        self._run_node(
            self._spring_harness()
            + f"const src=fs.readFileSync({vp_path},'utf8');"
            "const start=src.indexOf('let modelArrival = null;');"
            "const end=src.indexOf('function cutModelArrivalIfDisallowed()',start);"
            "assert(start>=0 && end>start,'arrival block missing');"
            "let now=1000,capturing=false,invalidations=0,rafCalls=0;"
            "const modelRoot={scale:{x:1,y:1,z:1,set(x,y,z){this.x=x;this.y=y;this.z=z;},setScalar(v){this.x=this.y=this.z=v;}}};"
            "w.modelRoot=modelRoot;w.inited=true;w.inspection={capturing:()=>capturing};"
            "w.performance={now:()=>now};w.invalidateFrame=()=>{invalidations++;};"
            "w.requestAnimationFrame=()=>{rafCalls++;return 1;};"
            "vm.runInContext(src.slice(start,end),w);"
            # Fresh expressive reveal animates 0.95 -> ~1.0027 -> 1.0 over 280 ms using existing loop (zero extra rAF).
            "w.triggerModelArrivalSpring();"
            "assert.strictEqual(rafCalls,0,'arrival must not spawn its own rAF');"
            "assert.strictEqual(invalidations,1);"
            "let peak=0,s0=null;"
            "for(let dt=0;dt<=280;dt+=7){"
            "  const active=w.advanceModelArrival(1000+dt);"
            "  if(dt===0){s0=modelRoot.scale.x;assert.strictEqual(active,true);}"
            "  peak=Math.max(peak,modelRoot.scale.x);"
            "  if(dt===280)assert.strictEqual(active,false);"
            "}"
            "assert(Math.abs(s0-0.95)<1e-9,'start scale '+s0);"
            "assert(peak>1.0 && peak<=1.01,'peak '+peak);"
            "assert.deepStrictEqual([modelRoot.scale.x,modelRoot.scale.y,modelRoot.scale.z],[1,1,1]);"
            # withUnscaledModel measures at (1,1,1) and restores mid-arrival scale.
            "now=2000;w.triggerModelArrivalSpring();w.advanceModelArrival(2020);"
            "const mid=modelRoot.scale.x;assert(mid>0.95 && mid<1.01);"
            "const seen=w.withUnscaledModel(()=>[modelRoot.scale.x,modelRoot.scale.y,modelRoot.scale.z]);"
            "assert.deepStrictEqual(seen,[1,1,1]);"
            "assert.strictEqual(modelRoot.scale.x,mid);"
            # Capture resets synchronously and refuses to start.
            "capturing=true;assert.strictEqual(w.advanceModelArrival(2040),false);"
            "assert.deepStrictEqual([modelRoot.scale.x,modelRoot.scale.y,modelRoot.scale.z],[1,1,1]);"
            "w.triggerModelArrivalSpring();assert.strictEqual(w.advanceModelArrival(2050),false);"
            "capturing=false;"
            # Contrast, Calm, and Off cut arrival immediately to (1,1,1).
            "for(const patch of [{palette:'contrast'},{mode:'calm'},{mode:'off'}]){"
            "  Object.assign(state,{mode:'full',palette:'studio'});"
            "  now=3000;w.triggerModelArrivalSpring();w.advanceModelArrival(3020);"
            "  assert(modelRoot.scale.x!==1);"
            "  Object.assign(state,patch);"
            "  assert.strictEqual(w.advanceModelArrival(3040),false);"
            "  assert.deepStrictEqual([modelRoot.scale.x,modelRoot.scale.y,modelRoot.scale.z],[1,1,1]);"
            "}"
            # Verify call-site guards: variantCarry/angleRequest never replay; pose/mesh swap reset.
            "assert(src.includes('if (!intent?.variantCarry) triggerModelArrivalSpring();'));"
            "assert(src.includes('if (!angleRequest) triggerModelArrivalSpring();'));"
            "const selIdx=src.indexOf('function selectPreviewMesh('),refIdx=src.indexOf('async function refreshAssemblyMeshes(');"
            "assert(src.slice(selIdx,selIdx+80).includes('resetModelArrival()'));"
            # Check the first statement regardless of the signature's length.
            r"assert.match(src.slice(refIdx), /^async function refreshAssemblyMeshes\([^)]*\)\s*\{\s*resetModelArrival\(\);/);"
        )

    def test_camera_spring_overshoot_and_settle_behavior(self):
        insp_path = json.dumps(str(self.ROOT / 'gui/viewport-inspection.js'))
        self._run_node(
            self._spring_harness()
            + f"const src=fs.readFileSync({insp_path},'utf8');"
            "const camFnStart=src.indexOf('const cameraMotionAllowed = () =>');"
            "const camFnEnd=src.indexOf('const effects =',camFnStart);"
            "const updStart=src.indexOf('function finishCamera(complete = true)');"
            "const updEnd=src.indexOf('function weightedSettle(',updStart);"
            "const runStart=src.indexOf('function updateCamera()');"
            "const runEnd=src.indexOf('function updateAxes()',runStart);"
            "assert(camFnStart>=0 && updStart>=0 && runStart>=0,'camera functions missing');"
            "class Vec3{"
            "  constructor(x=0,y=0,z=0){this.x=x;this.y=y;this.z=z;}"
            "  copy(v){this.x=v.x;this.y=v.y;this.z=v.z;return this;}"
            "  add(v){this.x+=v.x;this.y+=v.y;this.z+=v.z;return this;}"
            "  lerpVectors(a,b,t){this.x=a.x+(b.x-a.x)*t;this.y=a.y+(b.y-a.y)*t;this.z=a.z+(b.z-a.z)*t;return this;}"
            "  normalize(){const l=Math.hypot(this.x,this.y,this.z)||1;this.x/=l;this.y/=l;this.z/=l;return this;}"
            "  applyQuaternion(){return this;}multiplyScalar(s){this.x*=s;this.y*=s;this.z*=s;return this;}"
            "}"
            "let lastSlerpT=null;"
            "class Quat{copy(){return this;}slerpQuaternions(_a,_b,t){lastSlerpT=t;return this;}}"
            "let now=0,arrivalResets=0;"
            "w.reducedMotion={get matches(){return state.reduced;}};"
            "w.forcedColorsMq={get matches(){return state.forced;}};"
            "w.capture=null;w.weightedMotion=null;w.cameraMove=null;"
            "w.reviewMotionAllowed=()=>state.mode==='full'&&!state.hidden&&!state.reduced&&!state.forced;"
            "w.api={resetModelArrival:()=>{arrivalResets++;}};"
            "w.camera={position:new Vec3(),up:new Vec3(0,1,0),quaternion:new Quat()};"
            "w.controls={target:new Vec3(),enableDamping:true,update(){}};"
            "w._arcOrientation=new Quat();w._arcOffset=new Vec3();w._arcBack=new Vec3(0,0,1);"
            "w._yAxis=new Vec3(0,1,0);w._weightedOff=new Vec3();"
            "w.performance={now:()=>now};"
            "vm.runInContext(src.slice(camFnStart,camFnEnd)+src.slice(updStart,updEnd)+src.slice(runStart,runEnd),w);"
            # Expressive Full linear frame() move: overshoot in (1, 1.02] and exact settle at 340 ms.
            "now=0;w.cameraMove={start:0,from:new Vec3(0,0,0),to:new Vec3(10,0,0),fromTarget:new Vec3(0,0,0),target:new Vec3(2,0,0),fromUp:new Vec3(0,1,0),up:new Vec3(0,1,0),damping:true,spring:true};"
            "let peak=0;for(let t=0;t<=340;t+=10){now=t;w.updateCamera();if(w.cameraMove)peak=Math.max(peak,w.camera.position.x/10);}"
            "assert(peak>1.0 && peak<=1.02,'linear camera overshoot '+peak);"
            "assert.strictEqual(w.cameraMove,null);"
            "assert.strictEqual(w.camera.position.x,10);assert.strictEqual(w.controls.target.x,2);"
            # Expressive Full arc preset move: slerp overshoot in (1, 1.02] and exact settle at 340 ms.
            "now=0;lastSlerpT=null;w.cameraMove={start:0,to:new Vec3(0,0,5),target:new Vec3(0,0,0),up:new Vec3(0,1,0),damping:true,spring:true,arc:{from:new Quat(),to:new Quat(),distance:5}};"
            "let arcPeak=0;for(let t=0;t<340;t+=10){now=t;w.updateCamera();arcPeak=Math.max(arcPeak,lastSlerpT);}"
            "now=340;w.updateCamera();"
            "assert(arcPeak>1.0 && arcPeak<=1.02,'arc overshoot '+arcPeak);"
            "assert.strictEqual(w.cameraMove,null);assert.strictEqual(w.camera.position.z,5);"
            # Mid-flight Full -> Calm keeps the captured spring flag without jumping curves.
            "state.mode='full';now=0;w.cameraMove={start:0,from:new Vec3(0,0,0),to:new Vec3(10,0,0),fromTarget:new Vec3(0,0,0),target:new Vec3(0,0,0),fromUp:new Vec3(0,1,0),up:new Vec3(0,1,0),damping:true,spring:true};"
            "now=170;w.updateCamera();const fullMid=w.camera.position.x;"
            "state.mode='calm';w.updateCamera();const calmSameTick=w.camera.position.x;"
            "assert(Math.abs(fullMid-calmSameTick)<1e-9,'mid-flight curve jumped '+fullMid+' vs '+calmSameTick);"
            # Calm mode falls back to monotonic cubic ease (<= 1.0, 260 ms) when started in Calm.
            "state.mode='calm';now=0;w.cameraMove={start:0,from:new Vec3(0,0,0),to:new Vec3(10,0,0),fromTarget:new Vec3(0,0,0),target:new Vec3(0,0,0),fromUp:new Vec3(0,1,0),up:new Vec3(0,1,0),damping:true,spring:false};"
            "let calmPeak=0;for(let t=0;t<=260;t+=10){now=t;w.updateCamera();calmPeak=Math.max(calmPeak,w.camera.position.x/10);}"
            "assert(calmPeak<=1.0+1e-9,'calm overshot '+calmPeak);assert.strictEqual(w.cameraMove,null);"
            # Contrast / Off snap immediately to exact target.
            "for(const patch of [{palette:'contrast'},{mode:'off'}]){"
            "  Object.assign(state,{mode:'full',palette:'studio'});"
            "  w.cameraMove={start:0,from:new Vec3(0,0,0),to:new Vec3(7,0,0),fromTarget:new Vec3(0,0,0),target:new Vec3(1,0,0),fromUp:new Vec3(0,1,0),up:new Vec3(0,1,0),damping:true,spring:true};"
            "  Object.assign(state,patch);now=10;w.updateCamera();"
            "  assert.strictEqual(w.cameraMove,null);assert.strictEqual(w.camera.position.x,7);"
            "}"
            # Verify capture and orbit-start reset hooks exist on viewport-inspection.js.
            "assert(src.includes('if (captured || canonical || capture) api.resetModelArrival?.();'));"
            "assert(src.includes(\"controls.addEventListener('start', () => { api.resetModelArrival?.();\"));"
        )

    def test_worklight_accelerating_curve_and_swatch_pop_behavior(self):
        wl_path = json.dumps(str(self.ROOT / 'gui/assembly-worklight.js'))
        css_path = json.dumps(str(self.ROOT / 'gui/assembly.css'))
        self._run_node(
            self._spring_harness()
            + f"const wlSrc=fs.readFileSync({wl_path},'utf8').replace(/export function /g,'function ');"
            f"const css=fs.readFileSync({css_path},'utf8');"
            "const calls=[];"
            "const makeEl=(rect,extra={})=>({isConnected:true,getBoundingClientRect:()=>rect,animate(kf,opts){calls.push({el:this,kf,opts});return {finished:Promise.resolve(),cancel(){}};},...extra});"
            "const matRect={left:10,top:20,width:27,height:27};"
            "const texRect={left:100,top:200,width:118,height:140};"
            "const headingRect={left:300,top:40,width:160,height:24};"
            "const swatch=makeEl(matRect,{name:'swatch'});"
            "const preview=makeEl({left:108,top:208,width:100,height:65},{name:'preview'});"
            "const texCard=makeEl(texRect,{name:'texCard',querySelector:sel=>sel==='.assembly-texture-preview'?preview:null});"
            "const body={querySelector:sel=>sel.includes('assembly-material-swatch')?swatch:null,querySelectorAll:sel=>sel==='.assembly-texture-card'?[texCard]:[]};"
            "vm.runInContext(wlSrc,w);"
            # Matching material swatch pops with delay.
            "const a1=w.popWorklightTarget(body,matRect,'material',140);"
            "assert(a1 && calls.length===1 && calls[0].el===swatch && calls[0].opts.delay===140);"
            "assert.strictEqual(calls[0].kf[0].transform,'scale(1)');"
            "assert.strictEqual(calls[0].kf.at(-1).transform,'scale(1)');"
            # Matching texture card pops its preview element.
            "const a2=w.popWorklightTarget(body,texRect,'texture',0);"
            "assert(a2 && calls.length===2 && calls[1].el===preview);"
            # Non-matching rect (colour-regions heading) skips popping any swatch.
            "assert.strictEqual(w.popWorklightTarget(body,headingRect,'material',0),null);"
            "assert.strictEqual(calls.length,2);"
            # Calm and High Contrast block popping.
            "state.mode='calm';assert.strictEqual(w.popWorklightTarget(body,matRect,'material',0),null);"
            "state.mode='full';state.palette='contrast';assert.strictEqual(w.popWorklightTarget(body,matRect,'material',0),null);"
            "assert.strictEqual(calls.length,2);"
            # CSS uses accelerating curve cubic-bezier(0.55, 0, 0.15, 1) (slower start than studio-easing, arrives by 73%).
            "assert(css.includes('assembly-worklight-travel var(--worklight-duration) cubic-bezier(0.55, 0, 0.15, 1)'));"
            "function bezY(xT,x1,y1,x2,y2){let lo=0,hi=1;for(let i=0;i<40;i++){const t=(lo+hi)/2,x=3*(1-t)**2*t*x1+3*(1-t)*t**2*x2+t**3;if(x<xT)lo=t;else hi=t;}const t=(lo+hi)/2;return 3*(1-t)**2*t*y1+3*(1-t)*t**2*y2+t**3;}"
            "assert(bezY(0.25,0.55,0,0.15,1)<bezY(0.25,0.2,0,0,1));"
            "assert(bezY(0.73,0.55,0,0.15,1)>=0.95);"
        )


if __name__=='__main__': unittest.main()
