# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run real three.js matrix and surface regressions without a browser or decoder."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'),'Node is unavailable')
class Frontend(unittest.TestCase):
    def test_mask_eyes_follow_the_head_without_using_a_hand(self):
        with tempfile.TemporaryDirectory(prefix='atelier-studio-attachment-') as folder:
            folder = Path(folder)
            vendor = (ROOT/'gui/vendor/three').as_uri()
            loader = folder/'loader.mjs'
            loader.write_text("const base="+json.dumps(vendor)+";export async function resolve(name,context,next){"
                              "if(name==='three')return {url:base+'/three.module.min.js',shortCircuit:true};"
                              "if(name.startsWith('three/addons/'))return {url:base+'/jsm/'+name.slice(13),shortCircuit:true};"
                              "return next(name,context);}", encoding='utf-8')
            script = folder/'check.mjs'
            script.write_text(r'''
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import * as THREE from 'three';
const {attachmentRig, bindWeapon, physicalWorld, updateWeapon} = await import(process.argv[2]);
const scene = new THREE.Group();
const bone = (parent, name, x, y, z) => {
    const joint = new THREE.Bone(); joint.name = name; joint.position.set(x, y, z); parent.add(joint); return joint;
};
const body = {kind:'body', loaded:true, root:new THREE.Group()}; scene.add(body.root);
const head = bone(body.root, 'head', 0, 1.6, 0);
bone(body.root, 'weapon_r', .6, .8, 0);
body.rig = attachmentRig({scene:body.root});
const eyes = {kind:'weapon', loaded:true, autoEquip:true, root:new THREE.Group(),
    attachment:{socket:'head', anchor:'Mask'}};
scene.add(eyes.root); bone(eyes.root, 'Mask', .1, .2, -.3);
eyes.rig = attachmentRig({scene:eyes.root});
const held = {kind:'weapon', loaded:true, autoEquip:true, root:new THREE.Group()};
scene.add(held.root); bone(held.root, 'Grip', 0, 0, 0);
held.rig = attachmentRig({scene:held.root});

const source = fs.readFileSync(process.argv[3], 'utf8');
const start = source.indexOf('function syncAttachments()');
const end = source.indexOf('function refreshSkinVfxModel()', start);
const context = {objects:[body, eyes, held], matsByName:{}, embeddedWeaponMaterials:()=>[],
    weaponMatchesBody:()=>true, bindWeapon, updateWeapon};
vm.createContext(context); vm.runInContext(source.slice(start,end),context);
context.syncAttachments();
assert.equal(eyes.binding.socket.node, head, 'Mask eyes follow the head');
assert.equal(eyes.root.visible, true);
assert.equal(held.root.visible, true, 'Mask eyes do not occupy the right hand');
assert.equal(held.binding.socket.node.name, 'weapon_r');
for (const time of [0.4, 1.1]) {
    head.position.x = time; head.rotation.y = time;
    updateWeapon(eyes, eyes.binding);
    const actual = physicalWorld(eyes.rig.nodes.get('Mask'));
    const expected = physicalWorld(body.rig.nodes.get('head'));
    assert(actual.elements.every((value,index)=>Math.abs(value-expected.elements[index]) < 1e-9));
}
const rigWithoutHead = {nodes:new Map([['weapon_r', body.rig.nodes.get('weapon_r')]])};
assert.equal(bindWeapon(eyes, {...body, rig:rigWithoutHead}), null, 'No palm fallback for a mask');
''', encoding='utf-8')
            result = subprocess.run([shutil.which('node'), '--no-warnings', '--experimental-loader', loader.as_uri(),
                                     str(script), (ROOT/'gui/viewport-attachments.js').as_uri(), str(ROOT/'gui/viewport.js')],
                                    capture_output=True, text=True, encoding='utf-8', timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout+'\n'+result.stderr)

    def test_moon_knight_darts_follow_both_palm_grips(self):
        vendor = (ROOT/'gui/vendor/three').as_uri()
        script = r'''
import assert from 'node:assert/strict';
import * as THREE from 'three';
const {attachmentRig, fitMoonKnightStandingCrescents, physicalWorld} = await import(process.argv[2]);
const root = new THREE.Group();
const bone = (parent, name, position) => {
  const child = new THREE.Bone(); child.name = name;
  child.position.set(...position); parent.add(child);
  return child;
};
const points = [
  ['l', [.133, -.028, -.047]],
  ['r', [-.130, .023, .049]],
];
for (const [side] of points) {
  bone(root, 'hand_' + side, [0, 1, 0]);
  const name = side.toUpperCase();
  const align = bone(root, 'Weapon_' + name + '_Align', [0, 2, 0]);
  bone(align, 'Weapon_CrescentDarts_' + name, [.5, 0, .1]);
}
const rig = attachmentRig({scene:root});
const body = 'Characters/1030/1030001/Meshes/SK_1030_1030001_Lobby';
const idle = 'Characters/1030/1030001/Animations/HeroDetails/Lobby_Stand_Idle';
assert.equal(fitMoonKnightStandingCrescents(rig, body, 'Characters/1030/1030001/Animations/Attack'), null);
const adjust = fitMoonKnightStandingCrescents(rig, body, idle);
assert.equal(typeof adjust, 'function');
for (const angle of [0, .28, -.42]) {
  for (const [side] of points) {
    const hand = rig.nodes.get('hand_' + side).node;
    hand.position.z = angle;
    hand.rotation.x = side === 'r' ? angle : -angle;
  }
  adjust();
  for (const [side, grip] of points) {
    const hand = rig.nodes.get('hand_' + side);
    const dart = rig.nodes.get('Weapon_CrescentDarts_' + side.toUpperCase());
    const expected = new THREE.Vector3(...grip).applyMatrix4(physicalWorld(hand));
    const actual = new THREE.Vector3(0, 0, .024).applyMatrix4(physicalWorld(dart));
    assert.ok(actual.distanceTo(expected) < 1e-8);
  }
}
'''
        with tempfile.TemporaryDirectory(prefix='atelier-moon-grips-') as folder:
            folder = Path(folder)
            loader = folder/'loader.mjs'
            loader.write_text("const base="+json.dumps(vendor)+";export async function resolve(name,context,next){"
                              "if(name==='three')return {url:base+'/three.module.min.js',shortCircuit:true};"
                              "if(name.startsWith('three/addons/'))return {url:base+'/jsm/'+name.slice(13),shortCircuit:true};"
                              "return next(name,context);}", encoding='utf-8')
            check = folder/'check.mjs'
            check.write_text(script, encoding='utf-8')
            result = subprocess.run([shutil.which('node'), '--no-warnings', '--experimental-loader', loader.as_uri(),
                                     str(check), (ROOT/'gui/viewport-attachments.js').as_uri()],
                                    capture_output=True, text=True, encoding='utf-8', timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)

    def test_loki_sceptre_root_uses_the_verified_standing_grips(self):
        vendor = (ROOT/'gui/vendor/three').as_uri()
        source = r'''
import assert from 'node:assert/strict';
import * as THREE from 'three';
const {attachmentRig, fitLokiStandingSceptre, physicalWorld} = await import(process.argv[1]);
const scene = new THREE.Group();
const bone = (parent, name, y) => {
    const node = new THREE.Bone(); node.name = name; node.position.y = y; parent.add(node); return node;
};
const hand = bone(scene, 'hand_r', 1.3);
const socket = bone(hand, 'weapon_r', 0);
const staff = bone(socket, 'Scepter_Root', -3);
const align = bone(staff, 'Scepter_Align', 0.1);
const grip = bone(align, 'Scepter_hand_ik', 0.95);
const finial = bone(grip, 'Scepter_ball_inner', 0.6);
const rig = attachmentRig({scene, parser:{json:{asset:{generator:'SharpGLTF'}}}});
const root = 'Characters/1016/1016001/';
const body = root + 'Meshes/SK_1016_1016001';
const gameplay = root + 'Animations/Idle_N';
const lobby = root + 'Animations/HeroDetails/Lobby_Stand_Idle';
assert.equal(fitLokiStandingSceptre(rig, body, root + 'Animations/Idle_C'), null);
assert.equal(fitLokiStandingSceptre(rig, body, lobby), null);
for (const owner of ['1016001', '1016300', '1016301', '1016302', '1016500', '1016501', '1016503', '1016507', '1016800', '1016801']) {
    const mesh = body.replaceAll('1016001', owner);
    assert.ok(fitLokiStandingSceptre(rig, mesh, gameplay), owner + ' Gameplay');
    assert.ok(fitLokiStandingSceptre(rig, mesh + '_Lobby', lobby), owner + ' Lobby');
}
const femaleLobbyPoses = new Map();
for (const owner of ['1016002', '1016502', '1016504']) {
    const mesh = body.replaceAll('1016001', owner);
    const hover = root.replaceAll('1016001', owner) + 'Animations/HeroDetails/HoverIdle';
    assert.equal(fitLokiStandingSceptre(rig, mesh, gameplay), null);
    assert.equal(fitLokiStandingSceptre(rig, mesh, gameplay.replaceAll('1016001', '1016502')), null);
    assert.equal(fitLokiStandingSceptre(rig, mesh, hover), null);
    assert.equal(fitLokiStandingSceptre(rig, mesh + '_Lobby', hover.replace('HoverIdle','HoverToFull')), null);
    assert.equal(fitLokiStandingSceptre(rig, body + '_Lobby', hover), null);
    femaleLobbyPoses.set(mesh + '_Lobby', hover);
}
for (const owner of ['1016003', '1016004', '1016505', '1016506', '1016999']) {
    const mesh = body.replaceAll('1016001', owner);
    assert.equal(fitLokiStandingSceptre(rig, mesh, gameplay), null);
    assert.equal(fitLokiStandingSceptre(rig, mesh + '_Lobby', lobby), null);
    assert.equal(fitLokiStandingSceptre(rig, mesh + '_Lobby', root.replaceAll('1016001', owner) + 'Animations/HeroDetails/HoverIdle'), null);
}
const finialOffset = finial.position.clone();
const poses = [[body, gameplay], [body + '_Lobby', lobby], ...femaleLobbyPoses,
    ...Array.from(femaleLobbyPoses.keys(), mesh => [mesh, lobby])];
for (const [mesh, clip] of poses) {
    const pose = fitLokiStandingSceptre(rig, mesh, clip);
    assert.ok(pose);
    let first;
    for (const x of [0.2, 0.4]) {
        hand.position.x = x;
        hand.rotation.z = x;
        pose();
        const target = physicalWorld(rig.nodes.get('weapon_r'));
        const actual = physicalWorld(rig.nodes.get('Scepter_hand_ik'));
        const local = target.clone().invert().multiply(actual);
        const localGrip = new THREE.Vector3().setFromMatrixPosition(local);
        const shaft = new THREE.Vector3(0, 1, 0).transformDirection(local);
        assert.ok(localGrip.length() > .1 && localGrip.length() < .2);
        if (femaleLobbyPoses.has(mesh)) {
            // The matrix was sampled from 1016002 Gameplay on Lady Loki's authored Idle_N.
            assert.ok(localGrip.distanceTo(new THREE.Vector3(-.09508281, .12493821, -.02974856)) < 1e-6);
            assert.ok(shaft.distanceTo(new THREE.Vector3(-.57479726, .81725702, .04121974)) < 1e-6);
        } else assert.ok(shaft.x < -.1 && shaft.y > .9, 'Male standing poses keep their original grip');
        if (first) assert.ok(localGrip.distanceTo(first) < 1e-8);
        first = localGrip;
        assert.ok(grip.getWorldPosition(new THREE.Vector3()).y > 1);
        assert.deepEqual(finial.position.toArray(), finialOffset.toArray());
    }
}
'''
        loader = (
            "const base="+json.dumps(vendor)+";export async function resolve(name,context,next){"
            "if(name==='three')return {url:base+'/three.module.min.js',shortCircuit:true};"
            "if(name.startsWith('three/addons/'))return {url:base+'/jsm/'+name.slice(13),shortCircuit:true};"
            "return next(name,context);}"
        )
        with tempfile.TemporaryDirectory(prefix='atelier-loki-sceptre-') as folder:
            path = Path(folder)/'loader.mjs'
            path.write_text(loader, encoding='utf-8')
            result = subprocess.run([shutil.which('node'), '--no-warnings', '--experimental-loader', path.as_uri(),
                                     '--input-type=module', '-e', source, (ROOT/'gui/viewport-attachments.js').as_uri()],
                                    capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout+'\n'+result.stderr)

    def test_magik_embedded_sword_follows_the_right_hand_during_the_gameplay_idle(self):
        source = r'''
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { pathToFileURL } from 'node:url';
registerHooks({resolve(name, context, next) {
    const relative = name === 'three' ? 'three.module.min.js' :
        name.startsWith('three/addons/') ? 'jsm/' + name.slice(13) : '';
    return relative ? {url:pathToFileURL('gui/vendor/three/' + relative).href, shortCircuit:true} : next(name, context);
}});
const THREE = await import('three');
const {attachmentRig, fitMagikStandingSword, physicalWorld} = await import('./gui/viewport-attachments.js');
const scene = new THREE.Group();
const bone = (parent, name, y) => {
    const node = new THREE.Bone(); node.name = name; node.position.y = y; parent.add(node); return node;
};
const hand = bone(scene, 'hand_r', 1.2);
const socket = bone(hand, 'weapon_r', -.06);
const sword = bone(scene, 'Sword_Weapon_Root', -.17);
const align = bone(sword, 'Sword_Weapon_Align', -.35);
const grip = bone(align, 'Sword_WeaponHandle', .2);
const rig = attachmentRig({scene, parser:{json:{asset:{generator:'SharpGLTF'}}}});
const mesh = 'Characters/1029/1029301/Meshes/10290/SK_10290_1029301';
const base = 'Characters/1029/1029001/Animations/10290/';
assert.equal(fitMagikStandingSword(rig, mesh, base + 'HeroDetails/Lobby_Stand_Idle'), null);
assert.equal(fitMagikStandingSword(rig, mesh.replaceAll('10290','10291'), base + 'Idle_N'), null);
const hold = fitMagikStandingSword(rig, mesh, base + 'Idle_N');
const gripOffset = grip.position.clone();
for (const x of [.14, -.29]) {
    hand.position.x = x;
    hand.rotation.z = x;
    sword.rotation.y = -x;
    align.position.z = x + 1;
    hold();
    const expected = physicalWorld(rig.nodes.get(socket.name));
    const actual = physicalWorld(rig.nodes.get(align.name));
    assert.ok(actual.elements.every((value, i)=>Math.abs(value - expected.elements[i]) < 1e-8));
    assert.deepEqual(grip.position.toArray(), gripOffset.toArray());
}
'''
        result = subprocess.run([shutil.which('node'), '--input-type=module', '-e', source], cwd=ROOT,
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout+'\n'+result.stderr)

    def test_automatic_equipment_stays_with_its_body_form(self):
        script=r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('function weaponMatchesBody('),end=source.indexOf('async function loadAutomaticWeapons',start);
const weapon={},banner={},hulk={},flat={},shared={},legacyGun={},legacyBanner={},legacyHulk={};
const objects=[weapon,banner,hulk,flat,shared,legacyGun,legacyBanner,legacyHulk];
const meshMeta=[
 {game_rel:'Characters/1011/1011001/Weapons/10110/HandGun/Meshes/SK_HandGun'},
 {game_rel:'Characters/1011/1011001/Meshes/10110/SK_10110_1011001'},
 {game_rel:'Characters/1011/1011001/Meshes/10111/SK_10111_1011001'},
 {game_rel:'Characters/1011/1011001/Meshes/SK_10110_1011001'},
 {game_rel:'Characters/1011/1011001/Weapons/Shared/Meshes/SK_Weapon'},
 {game_rel:'Characters/1011/1011500/Weapons/HandGun/Meshes/SK_1011500_HandGun',body_form:'1011'},
 {game_rel:'Characters/1011/1011500/Meshes/1011/SK_1011_1011500'},
 {game_rel:'Characters/1011/1011500/Meshes/1012/SK_1012_1012500'}];
const environment={objects,meshMeta};vm.createContext(environment);vm.runInContext(source.slice(start,end),environment);
assert.equal(environment.weaponMatchesBody(weapon,banner),true);
assert.equal(environment.weaponMatchesBody(weapon,hulk),false,'Banner equipment must not attach to Hulk automatically');
assert.equal(environment.weaponMatchesBody(weapon,flat),true,'Flat mesh layouts retain the authored body identifier');
assert.equal(environment.weaponMatchesBody(shared,hulk),true,'A shared weapon remains available on ordinary rigs');
assert.equal(environment.weaponMatchesBody(legacyGun,legacyBanner),true,'Punk Rage retains its own handgun on Banner');
assert.equal(environment.weaponMatchesBody(legacyGun,legacyHulk),false,'The legacy flat weapon path also has a body form');
console.log('PASS body-form automatic equipment identity');
'''
        result=subprocess.run([shutil.which('node'),'-e',script,str(ROOT/'gui/viewport.js')],capture_output=True,text=True,encoding='utf-8',timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_material_group_follows_body_classification_instead_of_its_folder(self):
        script=r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('function materialGroup(name)'),end=source.indexOf('function filterMaterials()',start);
const caption='Characters/1022/1022504/Weapons/Caption/Meshes/SK_WP_1022504_Caption';
const shield='Characters/1022/1022504/Weapons/Shield/Meshes/SK_WP_1022504_Shield';
const environment={materialLabel:name=>name,matData:{Body:{mesh_game_rel:caption},Shield:{mesh_game_rel:shield}},
  meshMeta:[{game_rel:caption},{game_rel:shield}],objects:[{kind:'body'},{kind:'weapon'}]};
vm.createContext(environment);vm.runInContext(source.slice(start,end),environment);
assert.equal(environment.materialGroup('Body'),'Body');
assert.equal(environment.materialGroup('Shield'),'Weapon · Shield');
assert.equal(environment.materialGroup('Unmapped'),'Unmapped');
console.log('PASS body-form materials are not mislabelled as held weapons');
'''
        result=subprocess.run([shutil.which('node'),'-e',script,str(ROOT/'gui/viewport.js')],
                              capture_output=True,text=True,encoding='utf-8',timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_global_base_tint_precedes_effect_colours(self):
        script=r'''
import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
registerHooks({resolve(name, context, next) {
  return name === 'three' ? {url:process.argv[2],shortCircuit:true} : next(name, context);
}});
const environment = await import(process.argv[1]);
const torchMaterials=new Set(['M_1017001_Body_FX','M_1017001_Skin','M_1017102_Body','M_1017500_Body_FX']);
const choose=names=>environment.pickBaseIdx(names.map(name=>({name})));
assert.equal(choose(['BaseTint','VenousGrowthBaseColor','VenousGrowthColor']),0);
assert.equal(choose(['VenousGrowthBaseColor','BaseTint']),1,'Order must not select the effect tint');
assert.equal(choose(['EmissiveColor','BaseColor','RimColor']),1);
assert.equal(choose(['FabricTint','SkinColor']),1,'Retain descriptive base-colour fallback');
assert.equal(choose(['EmissiveColor','FresnelTint']),-1,'Do not tint the whole surface from lighting colours');
assert.equal(choose(['CubeMap_RelectionTint','EmissiveColor','FX_FlowNoiseColor']),-1,'Silver Centurion should show its untinted texture');
assert.equal(choose(['FX_104451_Color','EmissiveColor','ExtraSpecularTint']),-1,'Blade’s ability colour should not tint his hood');
assert.equal(choose(['BackBaseTint','FX_104451_Color']),-1,'The cape reverse tint should not tint the front');
assert.equal(choose(['ReflectionTint','Cube Map BaseColor','FabricTint']),2,'Reflection colours should not compete with a surface tint');
assert.equal(choose(['Halo_Color','FX_Halo_Tint']),-1,'Mr Malignance Halo_Color belongs to an effect, not the trousers');
assert.equal(choose(['Halo_Color','Jacket_Color']),1,'A separate fabric colour remains selectable');
for (const parent of ['M_1052_Body', 'M_1052_Cape']) {
  const effect = {name:'StarTex1_Color',rgba:[0,5,.36504,1]};
  assert.equal(environment.previewBaseIdx({surface:{parent},colors:[effect]}),-1);
  assert.equal(environment.previewBaseIdx({surface:{parent},colors:[effect,{name:'BaseTint'}]}),1);
}
const reed = {surface:{parent:'M_1040001_Body'},colors:[{name:'104051_Defense_Color'},{name:'Halo_Color'}]};
assert.equal(environment.previewBaseIdx(reed),-1,'Reed’s defence colour should not tint the suit');
assert.equal(environment.previewBaseIdx(reed,[...reed.colors,{name:'BaseTint'}]),2,'The suit keeps its own tint');
for(const form of ['', 'Lobby/']){
  for(const slot of ['Body_01','Equip_01']){
    const game_rel='Characters/1053/1053300/Materials/'+form+'MI_1053300_'+slot;
    const colors=[{name:'BaseColor_High'},{name:'Cyr_BaseColor'},{name:'FresnelColor'}];
    assert.equal(environment.previewBaseIdx({game_rel,colors}),-1,'Hellfire should keep the diffuse beneath its effects');
    assert.equal(environment.previewBaseIdx({game_rel,colors:[...colors,{name:'BaseTint'}]}),3,'A global tint still applies');
  }
}
const yggrootOrb={surface:{shader_master:'M_1027301_Gem'}};
const orbColours=[{name:'Matcap - Color'},{name:'Gra_DownColor'},{name:'FresnelColor'}];
assert.equal(environment.previewBaseIdx(yggrootOrb,orbColours),1);
const torchColours=[{name:'Base_Color'},{name:'Color_Fresnel'},{name:'BaseTint'}];
for (const shader_master of torchMaterials) {
  const torch={surface:{shader_master},colors:torchColours};
  assert.equal(environment.previewBaseIdx(torch),2,'Human Torch uses the actual paint tint');
  assert.equal(environment.previewBaseIdx(torch,torchColours.slice(0,2)),-1,'Heat colours must not multiply the paint');
}
console.log('PASS canonical base tint and effect colour selection');
'''
        result=subprocess.run([shutil.which('node'), '--input-type=module', '-e', script,
                               (ROOT/'gui/viewport-materials.js').as_uri(),
                               (ROOT/'gui/vendor/three/three.module.min.js').as_uri()],
                              capture_output=True,text=True,encoding='utf-8',timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_painted_crystals_use_the_costumes_palette_and_keep_custom_tints(self):
        vendor = (ROOT / 'gui/vendor/three/three.module.min.js').as_uri()
        with tempfile.TemporaryDirectory(prefix='atelier-chronal-torch-') as folder:
            loader = Path(folder) / 'loader.mjs'
            loader.write_text("export async function resolve(name, context, next) {"
                              "if (name === 'three') return {url: " + json.dumps(vendor) +
                              ", shortCircuit: true}; return next(name, context);}", encoding='utf-8')
            script = r'''
import assert from 'node:assert/strict';
const helpers = await import(process.argv[1]);
const {previewEffects, previewPaintTint, textureRoles} = helpers;

const material = (costume, slot, parent, form = '') => ({
  game_rel: `Characters/1017/${costume}/Materials/${form}MI_${costume}_${slot}`,
  surface: {parent, blend_mode: 'BLEND_Masked'},
});
const customTint = [.3, .4, .7, 1];
const replacement = {slot: 'DiffuseTex', custom: true, url: '/custom-diffuse'};
const unexpectedTints = [];
for (const [game_rel, parent, tint] of [
  ['Characters/1017/1017005/Materials/Lobby/MI_1017005_Glass', 'M_1017002_Crystal_Lobby', [0, .98606, 1, 1]],
  ['Characters/1033/1033004/Weapons/Stick_L/Material/MI_1033004_Weapon_Stick_Crystal',
   'M_Common_Crystal', [200, 31.95879, 152.36165, 1]],
  ['Characters/1067/1067002/Materials/MI_1067002_Equip_01', 'M_1067002_Crystal_03', [200, 200, 200, 0]],
  ['Characters/1067/1067002/Materials/Lobby/MI_1067002_Equip_01', 'M_Common_Crystal_03', [200, 200, 200, 0]],
  ['Characters/1064/1064006/Materials/MI_1064006_Equip_04', 'M_Common_Crystal', [200, 200, 200, 0]],
  ['Characters/1064/1064002/Materials/Lobby/MI_1064002_Equip_04', 'M_Common_Crystal', [200, 200, 200, 0]],
  ['Characters/1026/1026002/Materials/MI_1026002_Crystal_02', 'M_Common_Crystal_03', [.05358, .13153, .55208, 1]],
]) {
  const info = {game_rel, surface: {parent, blend_mode: 'BLEND_Masked'},
    textures: {BaseTex: 'Refraction', DiffuseTex: 'Paint'}, texture_sources: [replacement],
    texture_roles: {basecolor: 'Refraction'}, colors: [{name: 'BaseColor', rgba: tint}]};
  if (textureRoles(info).basecolor !== 'Paint' || previewPaintTint(info, tint) !== null) unexpectedTints.push(game_rel);
  else assert.equal(helpers.previewTextureUrl(info, 'basecolor', 'Paint'), replacement.url);
  assert.equal(previewPaintTint(info, customTint), customTint);
  assert.equal(previewPaintTint({...info, textures: {}}, tint), tint);
  assert.equal(previewPaintTint({...info, game_rel: game_rel + '_FX'}, tint), tint);
  assert.equal(previewPaintTint({...info, surface:{parent:'M_Unrelated'}}, tint), tint);
}
assert.deepEqual(unexpectedTints, []);
for (const costume of ['1017002', '1017004', '1017005']) {
  for (const form of ['', 'Lobby/']) {
    const stockGameplay = costume === '1017002' && !form;
    const tint = stockGameplay ? [.25, .03027, .00125, 1] : [0, .98606, 1, 1];
    const painted = `Characters/1017/${costume}/Textures/T_${costume}_Glass_D`;
    const glass = {
      ...material(costume, 'Glass', form ? 'M_Common_Crystal' : 'M_1017002_Crystal', form),
      colors: [{name: stockGameplay ? 'Base_Color' : 'BaseColor', rgba: tint}],
      textures: {BaseTex: 'Facets', DiffuseTex: painted},
      texture_roles: {basecolor: 'Facets'},
      texture_sources: [replacement],
    };
    assert.equal(textureRoles(glass).basecolor, painted);
    assert.equal(previewPaintTint(glass, glass.colors[helpers.previewBaseIdx(glass)].rgba), null);
    assert.equal(previewPaintTint(glass, customTint), customTint, 'A user tint still multiplies the paint');
    assert.equal(helpers.previewTextureUrl(glass, 'basecolor', painted), replacement.url);
    const shard = {...glass, game_rel: glass.game_rel + '_02'};
    assert.equal(previewPaintTint(shard, tint), tint, 'The colour rule only applies to the arm crystal');
    assert.equal(previewPaintTint({...glass, textures: {}}, tint), tint);
  }
  for (const slot of ['Equip_01', 'Equip_02', 'Equip_03']) {
    const suit = {...material(costume, slot, 'M_1017001_Body_FX'),
      textures: {BaseColor: 'Suit', '0-Tex': 'Heat cells', Emissive: 'Trim'},
      scalars: [{name: 'Base_Strength', value: 7}]};
    assert.equal(previewEffects(suit), null, 'Standing colour uses the painted suit and its trim');
    assert.equal(textureRoles(suit).emissive, 'Trim');
  }
  for (const [slot, parent] of [['Hair_01', 'M_1017001_Hair'], ['Hair_02', 'M_1017001_Translucent']]) {
    const hair = {...material(costume, slot, parent), colors: [
      {name: 'Base_Color', rgba: [3, 1.65, .3, 1]},
      {name: 'BaseTint', rgba: customTint},
    ]};
    assert.equal(helpers.previewBaseIdx(hair), 1, 'The standing hair uses the editable paint tint');
    assert.equal(previewPaintTint(hair, hair.colors[helpers.previewBaseIdx(hair)].rgba), customTint);
  }
}
const stock = {...material('1017001', 'Equip_01', 'M_1017001_Body_FX'), textures: {'0-Tex': 'Heat cells'}};
assert.equal(previewEffects(stock)?.kind, 'torchHeat', 'Stock Torch keeps his heat preview');
'''
            result = subprocess.run([shutil.which('node'), '--no-warnings', '--experimental-loader', loader.as_uri(),
                                     '--input-type=module', '-e', script, (ROOT / 'gui/viewport-materials.js').as_uri()],
                                    capture_output=True, text=True,
                                    encoding='utf-8', timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)

    def test_hawkeyes_idle_stows_only_the_loose_projectile_roots(self):
        script=r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('function hawkeyeSpareArrowRoots(');
const end=source.indexOf('export function authoredMeshClip',start);
assert.ok(start>=0 && end>start);
const context=vm.createContext({});
vm.runInContext(source.slice(start,end),context);
const bow={name:'BowOfCataclysm_Align'};
const arrow={isBone:true,parent:bow,uuid:'blast'};
const unrelated={isBone:true,parent:{name:'quiver'},uuid:'other'};
const root={getObjectByName:name=>({BlastArrow1_Root:arrow,HypersonicArrow:unrelated})[name]};
const mesh='Characters/1021/1021502/Meshes/SK_1021_1021502_Lobby';
const stand='Characters/1021/1021001/Animations/HeroDetails/Lobby_Stand_Idle';
assert.deepEqual([...context.hawkeyeSpareArrowRoots(root,mesh,stand)],['blast']);
assert.deepEqual([...context.hawkeyeSpareArrowRoots(root,mesh,stand.replace('Lobby_Stand_Idle','Pierce'))],[]);
assert.deepEqual([...context.hawkeyeSpareArrowRoots(root,mesh.replace('1021','1024'),stand)],[]);
'''
        result=subprocess.run([shutil.which('node'),'-e',script,str(ROOT/'gui/viewport-animation.js')],
                              capture_output=True,text=True,encoding='utf-8',timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_optional_ability_mesh_needs_explicit_selection(self):
        script=r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('function syncAttachments()');
const end=source.indexOf('// One row per top-level mesh',start);
assert.ok(start>=0 && end>start);
const body={kind:'body',loaded:true,root:{visible:true}};
const ability={kind:'weapon',loaded:true,autoEquip:false,root:{visible:false}};
const sword={kind:'weapon',loaded:true,root:{visible:false}};
const pending={kind:'weapon',loaded:false,enabled:true,root:{visible:false}};
const environment={objects:[body,ability,sword,pending],matsByName:{},embeddedWeaponMaterials:()=>[],weaponMatchesBody:()=>true,
 bindWeapon:(_weapon,body)=>({side:'r',body}),updateWeapon:()=>{}};
vm.createContext(environment);vm.runInContext(source.slice(start,end),environment);
environment.syncAttachments();
assert.equal(ability.root.visible,false,'An optional ability rig must not obscure the body on open');
assert.equal(sword.root.visible,true,'An ordinary held weapon still equips automatically');
assert.equal(pending.root.visible,false,'An unloaded attachment must not reserve a hand or access an absent rig');
ability.enabled=true;environment.syncAttachments();
assert.equal(ability.root.visible,true,'Explicit selection must make the optional effect available');
assert.equal(sword.root.visible,false,'An explicitly selected rig reserves its hand');
ability.enabled=false;environment.syncAttachments();
assert.equal(ability.root.visible,false);assert.equal(sword.root.visible,true);
body.root.visible=false;environment.syncAttachments();
assert.equal(ability.root.visible,false);assert.equal(sword.root.visible,false);
console.log('PASS optional ability selection and ordinary held weapon defaults');
'''
        result=subprocess.run([shutil.which('node'),'-e',script,str(ROOT/'gui/viewport.js')],
                              capture_output=True,text=True,encoding='utf-8',timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_display_copy_rebuilds_when_late_maps_change_shader_variant(self):
        with tempfile.TemporaryDirectory(prefix='atelier-studio-three-') as folder:
            folder=Path(folder)
            vendor=(ROOT/'gui/vendor/three').as_uri()
            loader=folder/'loader.mjs'
            loader.write_text("export async function resolve(name,context,next){if(name==='three')return {url:"+json.dumps(vendor+'/three.module.min.js')+",shortCircuit:true};return next(name,context);}",encoding='utf-8')
            script=folder/'checks.mjs'
            script.write_text(r'''
import assert from 'node:assert/strict';
import fs from 'node:fs';
import * as THREE from 'three';
const source=fs.readFileSync(process.argv[2],'utf8');
const start=source.indexOf('const variantSlots='),end=source.indexOf('// Showcase honours View settings',start);
assert.ok(start>=0 && end>start);
const displayMaterial=new Function('THREE','originals','overlays','variants','toonGradient','effects',
  "let lighting='studio',regions=false,wireframe=false;"+source.slice(start,end)+';return displayMaterial;')(
  THREE,new Map(),new Map(),new Map(),null,{tint:()=>{},configureHairColour:()=>{}});
// Venom's parts carry a white emissive colour masked by a black emissive texture that loads late.
const part=new THREE.MeshStandardMaterial();part.emissive.set(0xffffff);part.emissiveIntensity=1.2;
let shown=displayMaterial(part,false,false);const compiled=shown.version;
assert.equal(displayMaterial(part,false,false).version,compiled,'An unchanged part keeps its compiled shader');
part.emissiveMap=new THREE.Texture();part.needsUpdate=true;
shown=displayMaterial(part,false,false);
assert.equal(shown.emissiveMap,part.emissiveMap);
assert.ok(shown.version>compiled,'A late emissive mask must rebuild the Inspect display shader');
const masked=shown.version;part.side=THREE.DoubleSide;
assert.ok(displayMaterial(part,false,false).version>masked,'Side selects a shader variant');
const card=new THREE.MeshStandardMaterial();let toon=displayMaterial(card,false,true,true);const toonCompiled=toon.version;
card.normalMap=new THREE.Texture();toon=displayMaterial(card,false,true,true);
assert.equal(toon.normalMap,card.normalMap);assert.ok(toon.version>toonCompiled,'The Showcase copy follows the same rule');
console.log('PASS display copies rebuild for late maps and surface variants');
''',encoding='utf-8')
            result=subprocess.run([shutil.which('node'),'--no-warnings','--experimental-loader',loader.as_uri(),str(script),str(ROOT/'gui/viewport-inspection.js')],
                                  capture_output=True,text=True,encoding='utf-8',timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_blender_export_requires_one_visible_body_and_uses_visible_weapons(self):
        script=r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('let blenderExportPending = false;');
const end=source.indexOf('// Sidebar shows',start);
assert.ok(start>=0 && end>start);
const objects=[
 {kind:'body',root:{visible:false}},
 {kind:'body',root:{visible:false}},
 {kind:'weapon',root:{visible:true},hand:'both'},
 {kind:'weapon',root:{visible:false},hand:'left'},
];
const meshMeta=['HiddenBody','SelectedBody','VisibleWeapon','HiddenWeapon'].map(name=>({game_rel:'Fixture/'+name}));
const requests=[],notes=[];
const environment={objects,meshMeta,generation:1,modelLoading:false,viewportProject:'Originating project',
 canLeave:async()=>true,note:(message)=>notes.push(message),refreshBlenderBtn:()=>{},$:()=>({disabled:false}),
 window:{AtelierJobs:{run:async(path,request)=>{
  requests.push({path,project:request.project,payload:JSON.parse(request.body)});
  return {ok:false,error:'Fixture stops before any native export'};
 }}}};
vm.createContext(environment);vm.runInContext(source.slice(start,end),environment);
(async()=>{
 await environment.editInBlender();
 assert.equal(requests.length,0,'A weapon-only or empty view must not export an invisible body');
 assert.ok(notes.at(-1).includes('Show one body form'));
 objects[0].root.visible=objects[1].root.visible=true;
 await environment.editInBlender();
 assert.equal(requests.length,0,'Multiple body forms must be resolved before export');
 assert.ok(notes.at(-1).includes('Choose one body form'));
 objects[0].root.visible=false;
 await environment.editInBlender();
 assert.deepEqual(requests,[{path:'/api/model_blender_export',project:'Originating project',payload:{
  game_rel:'Fixture/SelectedBody',weapons:[{game_rel:'Fixture/VisibleWeapon',hand:'both'}]}}]);
 environment.canLeave=async()=>false;
 await environment.editInBlender();
 assert.equal(requests.length,1,'Declining the pending-edits confirmation must not export');
 console.log('PASS Blender export selection, visible held weapons and pending-edit cancellation');
})().catch(error=>{console.error(error);process.exitCode=1;});
'''
        result=subprocess.run([shutil.which('node'),'-e',script,str(ROOT/'gui/viewport.js')],
                              capture_output=True,text=True,encoding='utf-8',timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_physical_sockets_shared_bones_dual_clones_and_surface_modes(self):
        with tempfile.TemporaryDirectory(prefix='atelier-studio-three-') as folder:
            folder=Path(folder)
            vendor=(ROOT/'gui/vendor/three').as_uri()
            loader=folder/'loader.mjs'
            loader.write_text("export async function resolve(name,context,next){if(name==='three')return {url:"+json.dumps(vendor+'/three.module.min.js')+",shortCircuit:true};if(name.startsWith('three/addons/'))return {url:"+json.dumps(vendor+'/jsm/')+"+name.slice(13),shortCircuit:true};return next(name,context);}",encoding='utf-8')
            script=folder/'checks.mjs'
            source=r'''
import assert from 'node:assert/strict';
import * as THREE from 'three';
import {attachmentRig,bindWeapon,updateWeapon,physicalWorld,pairedWeapon,embeddedWeaponMaterials,weaponSide,showDaredevilShortClub} from 'ATTACHMENT';
import * as surfaceTools from 'SURFACE';
import {createTranslucentShading} from 'TRANSLUCENCY';
import {applySurface,textureRoles,emissiveColorIndex,applyEmissive,previewEffects,previewPaintTint,discardParallelTangents,repairCollapsedPreviewNormals} from 'SURFACE';
import {loadWarlockStar,compileWarlockRing} from 'WARLOCK';
import {loadStrangeWristRings} from 'STRANGE';
const near=(actual,expected)=>assert.ok(actual.distanceTo(new THREE.Vector3(...expected))<1e-8,`${actual.toArray()} != ${expected}`);
function rig(name,reflected=true){
 const scene=new THREE.Group(),root=new THREE.Bone(),socket=new THREE.Bone();root.name='root';socket.name=name;
 root.quaternion.setFromAxisAngle(new THREE.Vector3(0,0,1),Math.PI/2);socket.position.set(1,0,0);
 scene.add(root);root.add(socket);scene.updateMatrixWorld(true);
 return {root:scene,rig:attachmentRig({scene,parser:{json:{asset:{generator:reflected===true?'SharpGLTF 1':'Atelier mesh.py',extras:reflected==='project'?{atelierPreviewVersion:4,animationSpace:'atelier-gltf-local'}:undefined}}}}),socket};
}
const body=rig('weapon_r'),weapon=rig('grip');
assert.equal(weaponSide('SK_WP_CannonL'),'l');assert.equal(weaponSide('SK_WP_CannonR'),'r');
assert.equal(weaponSide('SK_WP_LauncherL'),'l');assert.equal(weaponSide('SK_WP_Stick_L_Anim'),'l');
assert.equal(weaponSide('SK_WP_Railgun'),'r');assert.equal(weaponSide('SK_WP_CannonL','right'),'r');
assert.equal(weaponSide('SK_WP_1022506_Shield'),'l');assert.equal(weaponSide('SK_WP_1022801_Shield_Lobby'),'l');
assert.equal(weaponSide('SK_WP_1022506_Shield','right'),'r');assert.equal(weaponSide('SK_WP_1044001_Shield'),'r');
// SharpGLTF's visible bind is upright even though raw joint positions are reflected.
near(new THREE.Vector3().setFromMatrixPosition(body.socket.matrixWorld),[0,1,0]);
near(new THREE.Vector3().setFromMatrixPosition(body.rig.nodes.get('weapon_r').physical),[0,-1,0]);
near(new THREE.Vector3().setFromMatrixPosition(rig('weapon_r',false).rig.nodes.get('weapon_r').physical),[0,1,0]);
// Rebuilt project previews use the same bind basis as stock meshes, not the Blender export basis.
near(new THREE.Vector3().setFromMatrixPosition(rig('weapon_r','project').rig.nodes.get('weapon_r').physical),[0,-1,0]);
const rootOnly=new THREE.Group(),grip=new THREE.Bone();grip.name='root';grip.position.set(.25,0,0);rootOnly.add(grip);
const held={root:rootOnly,rig:attachmentRig({scene:rootOnly}),name:'SK_Gun'};
let binding=bindWeapon(held,body,'right');assert.equal(binding.kind,'socket');updateWeapon(held,binding);
near(new THREE.Vector3(.25,0,0).applyMatrix4(held.root.matrixWorld),[0,-1,0]);
// A world translation of an animated exported rig carries the physical socket by that same delta.
body.root.position.set(0,2,0);updateWeapon(held,binding);
near(new THREE.Vector3(.25,0,0).applyMatrix4(held.root.matrixWorld),[0,1,0]);
assert.equal(bindWeapon(held,body,'left'),null);
const forceCompanion={...rig('head',false),name:'SK_WP_1054001_PhoenixVFX_Lobby',
 attachment:{socket:'root',anchor:'root'}};
const forceBinding=bindWeapon(forceCompanion,body);
updateWeapon(forceCompanion,forceBinding);
near(new THREE.Vector3().setFromMatrixPosition(physicalWorld(forceBinding.grip)),
 new THREE.Vector3().setFromMatrixPosition(physicalWorld(forceBinding.socket)).toArray());
for(const name of ['CannonRoot','WandRoot','TridentRoot','NunchakuRoot']){
 const familyRoot=new THREE.Group(),wrapper=new THREE.Bone(),joint=new THREE.Bone();
 wrapper.name='WP_Root';joint.name=name;joint.position.set(.1,0,0);familyRoot.add(wrapper);wrapper.add(joint);
 const family={name:'SK_'+name,root:familyRoot,rig:attachmentRig({scene:familyRoot})};
 assert.equal(bindWeapon(family,body,'right').grip.node,joint,`${name} must not attach its generic wrapper`);
}
for (const side of ['l', 'r']) {
  const actor = rig('weapon_' + side);
  const pistol = rig('Align');
  const root = pistol.socket.parent;
  root.name = 'Root';
  pistol.socket.position.set(.046, -.017, .028);
  pistol.socket.rotation.y = Math.PI / 2;
  pistol.name = 'SK_WP_1066001_Gun_' + side.toUpperCase();
  pistol.rig = attachmentRig({scene:pistol.root});

  const mount = bindWeapon(pistol, actor);
  assert.equal(mount.grip.node.name, 'Root', "The Hood's pistol must mount by its authored origin");
  const align = pistol.rig.nodes.get('Align');
  const relativeAlign = mount.grip.inversePhysical.clone().multiply(align.physical);
  for (const turn of [0, .45]) {
    actor.socket.rotation.y = turn;
    updateWeapon(pistol, mount);
    const expected = physicalWorld(mount.socket).multiply(relativeAlign);
    assert.ok(physicalWorld(align).elements.every((value, index) => Math.abs(value - expected.elements[index]) < 1e-8));
  }
}
for(const [side,name] of [
 ['l','SK_WP_1055002_ShortStick_L'],
 ['r','SK_WP_1055502_ShortStick_R_Merged'],
]){
 const actor=new THREE.Group(),palm=new THREE.Bone();palm.name='weapon_'+side;
 palm.position.set(.3,1.2,.4);
 const fingers = {};
 for (const [name, position] of Object.entries({index_02:[.05,-.04,.02],pinky_02:[.02,.04,0],
    middle_01:[.04,-.01,.08],middle_03:[.05,-.01,.02],ring_01:[.035,.02,.08],ring_03:[.035,.02,.02],
    thumb_03:[-.014,-.032,.018]})) {
    const finger=new THREE.Bone();finger.name=name+'_'+side;finger.position.set(...position);
    palm.add(finger);fingers[name]=finger;
 }
 actor.add(palm);
 const target={root:actor,rig:attachmentRig({scene:actor})};
 const clubRoot=new THREE.Group(),handle=new THREE.Bone();handle.name='ShortStick_'+side.toUpperCase();handle.position.set(-.11,0,0);
 clubRoot.add(handle);
 const club={name,root:clubRoot,rig:attachmentRig({scene:clubRoot})};
 const mount=bindWeapon(club,target);
 const curl=new THREE.Vector3(.34,1.205,.45), thumb=fingers.thumb_03.getWorldPosition(new THREE.Vector3());
 let previousAxis;
 for (const displacement of [0,.02]) {
    fingers.pinky_02.position.z=displacement;
    updateWeapon(club,mount);
    const worldGrip=physicalWorld(mount.grip);
    const centre=new THREE.Vector3().setFromMatrixPosition(worldGrip);
    assert.ok(centre.distanceTo(thumb)+.02<curl.distanceTo(thumb), 'The shaft must sit between the fingers and thumb');
    const across=fingers.index_02.position.clone().sub(fingers.pinky_02.position).normalize();
    const shaft=new THREE.Vector3().setFromMatrixColumn(worldGrip,0).normalize();
    assert.ok(shaft.dot(across)>.92,'The shaft must still run across the curled fingers');
    if (previousAxis) assert.ok(shaft.distanceTo(previousAxis)>.06,'The fit must follow the animated grip');
    previousAxis=shaft;
 }
}
const strange=new THREE.Group();
const wrists=['l','r'].map((side,i)=>{
  const elbow=new THREE.Bone(), hand=new THREE.Bone();
  elbow.name='lowerarm_'+side; hand.name='hand_'+side;
  elbow.position.set(i?-.3:.3,1.3,0); hand.position.set(0,-.3,0);
  elbow.add(hand); strange.add(elbow); return hand;
});
await loadStrangeWristRings('Characters/1018/1018001/Meshes/SK_1018_1018001_Lobby',attachmentRig({scene:strange}),
  async path=>{
    assert.ok(path.endsWith('T_Others_2_093_M'), 'Use the cooked magical lettering');
    return new THREE.Texture();
  });
for (const wrist of wrists) {
  assert.equal(wrist.children.length,1,'Each wrist must carry its own ring');
  assert.ok(wrist.children[0].children[0].material.alphaMap);
  assert.equal(wrist.children[0].children[0].material.blending,THREE.NormalBlending);
  const point=new THREE.Vector3();
  const before=wrist.children[0].getWorldPosition(point).clone();
  wrist.position.z+=.05;
  near(wrist.children[0].getWorldPosition(point).sub(before),[0,0,.05]);
}
// The held shaft and its linked shaft can share the same cooked material slot.
const clubGeometry=new THREE.BufferGeometry();
clubGeometry.setIndex([0,1,2,3,4,5,6,7,8]);
const clubPositions=new THREE.Float32BufferAttribute([
  .125,.5,0, -.125,0,0, .0625,.25,.0625,
  0,0,0, 0,0,0, 0,0,0,
  0,0,0, 0,0,0, 0,0,0,
],3);
clubGeometry.setAttribute('position',clubPositions);
clubGeometry.setAttribute('skinIndex',new THREE.Uint16BufferAttribute(
  [0,0,0,0,0,0,0,0,0,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0,2,0,0,0,2,0,0,0,2,0,0,0],4));
clubGeometry.setAttribute('skinWeight',new THREE.Float32BufferAttribute(
  Array.from({length:9},()=>[1,0,0,0]).flat(),4));
const clubPiece={isSkinnedMesh:true,geometry:clubGeometry,material:{name:'Grip'},
  matrixWorld:new THREE.Matrix4(),
  skeleton:{bones:[{name:'ShortStick_A1_L'},{name:'ShortStick_B1_L'},{name:'WP_Chain1_L'}]}};
const clubModel={matrixWorld:new THREE.Matrix4(),traverse: callback=>callback(clubPiece)};
const clubFrame=new THREE.Matrix4().makeRotationZ(Math.PI / 2).setPosition(0,.25,0);
const clubRig={nodes:new Map([['ShortStick_L',{physical:clubFrame}]])};
const clubFolder='Characters/1055/1055002/Weapons/';
const clubPath=clubFolder+'ShortStick_L/Meshes/SK_WP_1055002_ShortStick_L';
showDaredevilShortClub(clubModel,clubFolder+'ShortStick_L_Lobby/Meshes/SK_WP_1055002_Nunchaku_L_Lobby',clubRig);
assert.equal(clubGeometry.getIndex().count,9);
assert.equal(clubPositions.getY(0),.5);
showDaredevilShortClub(clubModel,clubPath,clubRig);
assert.deepEqual(Array.from(clubGeometry.getIndex().array),[0,1,2]);
assert.ok(Math.abs(clubPositions.getY(0)-.575)<1e-6 && Math.abs(clubPositions.getY(1)+.075)<1e-6,
  'The short club should gain length in each direction from the grip');
assert.equal(clubPositions.getX(0),.125,'The shaft diameter must stay unchanged');
near(new THREE.Vector3().fromBufferAttribute(clubPositions,2),[.0625,.25,.0625]);
clubPiece.material.name='MI_Hide';
showDaredevilShortClub(clubModel,clubPath,clubRig);
assert.equal(clubGeometry.getIndex().count,0,'The effect shell must stay off for a short club');
const lobbySurface=new THREE.BufferGeometry();
lobbySurface.setAttribute('uv',new THREE.Float32BufferAttribute([0,0,.5,0,0,1,.5,1,1,1],2));
lobbySurface.setAttribute('normal',new THREE.Float32BufferAttribute(Array(5).fill([0,0,1]).flat(),3));
const correct=new THREE.Float32BufferAttribute(Array(5).fill([1,0,0,1]).flat(),4);
lobbySurface.setAttribute('tangent',correct);
discardParallelTangents(lobbySurface);
assert.equal(lobbySurface.getAttribute('tangent'),correct);
lobbySurface.setAttribute('tangent',new THREE.Float32BufferAttribute([0,0,-1,-1,0,.1,1,1,1,0,0,1,1,0,0,1,1,0,0,-1],4));
discardParallelTangents(lobbySurface);
assert.equal(lobbySurface.hasAttribute('tangent'),false,'Degenerate Lobby tangents must fall back to UV derivatives');
const makeLokiGeometry = () => {
    const geometry = new THREE.BufferGeometry();
    geometry.setIndex([0,1,2,0,3,1]);
    geometry.setAttribute('position',new THREE.Float32BufferAttribute([0,0,0,1,0,0,0,1,0,0,0,1],3));
    geometry.setAttribute('normal',new THREE.Float32BufferAttribute([
        -.707104,.002773,-.707104, -.57735,-.57735,-.57735,
        -.665792,.336812,-.665792, -.666957,-.332171,-.666957,
    ],3));
    geometry.setAttribute('tangent',new THREE.Float32BufferAttribute(Array(4).fill([1,0,0,1]).flat(),4));
    geometry.setAttribute('skinIndex',new THREE.Uint16BufferAttribute(new Uint16Array(16),4));
    return geometry;
};
for (const id of ['1016001','1016801']) {
    const path = `Characters/1016/${id}/Meshes/SK_1016_${id}`;
    const geometry = makeLokiGeometry();
    const index = geometry.getIndex(), position = geometry.getAttribute('position');
    const joints = geometry.getAttribute('skinIndex');
    assert.equal(repairCollapsedPreviewNormals(geometry,path),false);
    assert.equal(geometry.hasAttribute('tangent'),true);
    assert.equal(repairCollapsedPreviewNormals(geometry,path+'_Lobby'),true);
    assert.equal(geometry.getIndex(),index);
    assert.equal(geometry.getAttribute('position'),position);
    assert.equal(geometry.getAttribute('skinIndex'),joints);
    assert.equal(geometry.hasAttribute('tangent'),false);
    const smooth = new THREE.Vector3().fromBufferAttribute(geometry.getAttribute('normal'),0);
    assert.ok(smooth.distanceTo(new THREE.Vector3(0,Math.SQRT1_2,Math.SQRT1_2))<1e-6);
}
const goodLokiGeometry = makeLokiGeometry();
goodLokiGeometry.getAttribute('normal').setXYZ(3,0,0,1);
assert.equal(repairCollapsedPreviewNormals(goodLokiGeometry,'Characters/1016/1016801/Meshes/SK_1016_1016801_Lobby'),false);
assert.equal(goodLokiGeometry.hasAttribute('tangent'),true);
assert.equal(repairCollapsedPreviewNormals(makeLokiGeometry(),'Characters/1016/1016501/Meshes/SK_1016_1016501_Lobby'),false);
for (const mesh of [
  'Characters/1015/1015001/Meshes/SK_1015_1015001',
  'Characters/1015/1015800/Meshes/SK_1015_1015800_Lobby',
  'Characters/1051/1051001/Meshes/SK_1051_1051001',
  'Characters/1051/1051102/Meshes/SK_1051_1051102',
]) {
  assert.equal(repairCollapsedPreviewNormals(makeLokiGeometry(),mesh),true);
  assert.equal(repairCollapsedPreviewNormals(goodLokiGeometry,mesh),false);
}
for (const shader of ['M_1060FoxTail','M_1060001_FoxTail_4_001']) {
  const tail = {surface:{shader_master:shader,blend_mode:'BLEND_Masked'},
    textures:{SequencesTex:'TailAtlas',Mask:'TailCoverage'},
    scalars:[{name:'USequences',value:6},{name:'VSequences',value:4}],
    colors:[{name:'UV_OffsetR_BaseTexture',rgba:[0,0,90,0]},
      {name:'Step3Color',rgba:[4,.5,0,1]},{name:'LinerColor02',rgba:[1,1.5,2,1]}]};
  const material = new THREE.MeshStandardMaterial();
  applySurface(material,tail);
  assert.equal(material.transparent,true);
  assert.equal(material.depthWrite,false);
  assert.equal(material.alphaTest,0);
  assert.equal(material.translucency.maps.flipbookMask,'TailCoverage');
  assert.equal(material.translucency.fireRotation,Math.PI/2);
  assert.deepEqual(material.translucency.fireTint,[1,.125,0]);
  assert.deepEqual(material.translucency.fireHot,[.5,.75,1]);
}

const galactaTail = 'Characters/1032/1032101/Materials/Lobby/MI_1032101_Equip_04';
const authored = [0.5, 0.5, 0.5, 1];
const adjusted = previewPaintTint({game_rel: galactaTail}, authored);
assert.ok(adjusted[0] > authored[0] && adjusted[2] > adjusted[0]);
assert.equal(adjusted[3], authored[3]);
assert.equal(previewPaintTint({game_rel: galactaTail.replace('Equip_04', 'Equip_01')}, authored), authored);
const goldHair = [.44792, .41215, .23329, 0];
for (const folder of ['Materials', 'Materials/Lobby']) {
  const hair = 'Characters/1046/1046102/' + folder + '/MI_1046102_Hair_01';
  const preview = previewPaintTint({game_rel: hair}, goldHair);
  assert.equal(preview[3], goldHair[3]);
  assert.ok(preview.slice(0, 3).every((value, channel) => value > goldHair[channel]));
  assert.equal(previewPaintTint({game_rel: hair.replace('Hair_01', 'Hair_02')}, goldHair), goldHair);
}
const visor = previewEffects({
  game_rel: 'Characters/1014/1014501/Materials/Lobby/MI_1014501_Equip',
  surface: {parent: 'M_1014501_Equip', blend_mode: 'BLEND_TranslucentGreyTransmittance'},
  textures: {'1014501_Tex01': 'sweep', '1014501_Tex02': 'hex'},
  colors: [{name: '1014501_Color', rgba: [200, 10, 10, 0]}],
});
assert.equal(visor.kind, 'punisherVisor');
assert.deepEqual(visor.maps, {visorSweep: 'sweep', visorHex: 'hex'});
assert.deepEqual(visor.uniforms.atelierPunisherVisorTint, [1, .05, .05]);
const alignedRoot=new THREE.Group(),align=new THREE.Bone(),cannon=new THREE.Bone();
align.name='Align';cannon.name='Hand_l_Cannon1';cannon.quaternion.setFromAxisAngle(new THREE.Vector3(1,0,0),Math.PI);
alignedRoot.add(align);align.add(cannon);
const aligned={name:'SK_CannonL',root:alignedRoot,rig:attachmentRig({scene:alignedRoot})};
assert.equal(bindWeapon(aligned,body,'right').grip.node,align,'An authored alignment node takes precedence over a deforming cannon joint');
const wrist=new THREE.Bone();wrist.name='hand_r';wrist.position.set(.2,0,0);body.root.children[0].add(wrist);
body.rig=attachmentRig({scene:body.root,parser:{json:{asset:{generator:'SharpGLTF'}}}});
const wristBinding=bindWeapon(aligned,body,'right');
assert.equal(wristBinding.socket.node,wrist,'A hand-mounted cannon uses the wrist rather than the palm weapon socket');
// A wrapper root is not necessarily the authored grip. An inverted blade
// joint below it must align to the socket instead of retaining the half-turn.
const wrapped=new THREE.Group(),wrapper=new THREE.Bone(),blade=new THREE.Bone();
wrapper.name='WP_Root';blade.name='WP_Sword';blade.position.set(.02,0,0);
blade.quaternion.setFromAxisAngle(new THREE.Vector3(1,0,0),Math.PI);
wrapped.add(wrapper);wrapper.add(blade);
const dagger={name:'SK_Dagger',root:wrapped,rig:attachmentRig({scene:wrapped})};
const daggerBinding=bindWeapon(dagger,body,'right');
assert.equal(daggerBinding.grip.node,blade,'The articulated blade is the grip below the wrapper');
updateWeapon(dagger,daggerBinding);
const bladePhysical=blade.matrixWorld.clone().multiply(daggerBinding.grip.inverseExported).multiply(daggerBinding.grip.physical);
const socketPhysical=body.rig.nodes.get('weapon_r').node.matrixWorld.clone()
 .multiply(body.rig.nodes.get('weapon_r').inverseExported).multiply(body.rig.nodes.get('weapon_r').physical);
assert.ok(bladePhysical.elements.every((value,i)=>Math.abs(value-socketPhysical.elements[i])<1e-8),
 'Grip position and orientation must both match the socket');
const sharedBody=rig('SwordRoot'),sharedWeapon=rig('SwordRoot');
binding=bindWeapon(sharedWeapon,sharedBody);assert.equal(binding.kind,'shared');
sharedBody.root.position.set(3,0,0);updateWeapon(sharedWeapon,binding);
near(new THREE.Vector3().setFromMatrixPosition(sharedWeapon.socket.matrixWorld),[3,1,0]);
const handSocket=new THREE.Bone();handSocket.name='weapon_r';handSocket.position.set(-2,0,0);
sharedBody.root.children[0].add(handSocket);
sharedBody.rig=attachmentRig({scene:sharedBody.root,parser:{json:{asset:{generator:'SharpGLTF'}}}});
binding=bindWeapon(sharedWeapon,sharedBody);updateWeapon(sharedWeapon,binding);
// Matching sword bones must still put the physical grip in the actual hand.
const sourceGrip=sharedWeapon.rig.nodes.get('SwordRoot');
const gripWorld=sourceGrip.node.matrixWorld.clone().multiply(sourceGrip.inverseExported).multiply(sourceGrip.physical);
const targetSocket=sharedBody.rig.nodes.get('weapon_r');
const socketWorld=targetSocket.node.matrixWorld.clone().multiply(targetSocket.inverseExported).multiply(targetSocket.physical);
assert.ok(new THREE.Vector3().setFromMatrixPosition(gripWorld).distanceTo(new THREE.Vector3().setFromMatrixPosition(socketWorld))<1e-8);
const twin=pairedWeapon(sharedWeapon);assert.notEqual(twin.rig.nodes.get('SwordRoot').node,sharedWeapon.socket);
assert.equal(twin.rig.nodes.size,sharedWeapon.rig.nodes.size);
near(twin.rig.nodes.get('SwordRoot').node.position,[1,0,0]);
// Changing attachment modes must not apply a socket transform on top of the
// pose already written by shared-rig alignment.
for(const hand of ['right','auto','right']){
 binding=bindWeapon(sharedWeapon,sharedBody,hand);updateWeapon(sharedWeapon,binding);
 const actual=sourceGrip.node.matrixWorld.clone().multiply(sourceGrip.inverseExported).multiply(sourceGrip.physical);
 assert.ok(new THREE.Vector3().setFromMatrixPosition(actual).distanceTo(new THREE.Vector3().setFromMatrixPosition(socketWorld))<1e-8);
}
const material=new THREE.MeshStandardMaterial();
applySurface(material,{surface:{blend_mode:'BLEND_Translucent',opacity:.8,two_sided:true}});
assert.equal(material.transparent,true);assert.equal(material.opacity,.8);assert.equal(material.side,THREE.DoubleSide);assert.equal(material.depthWrite,false);
applySurface(material,{surface:{blend_mode:'BLEND_Masked',opacity:1,mask_clip:.2}});
assert.equal(material.alphaTest,.2);assert.equal(material.transparent,false);
assert.deepEqual(textureRoles({textures:{DiffuseMap:'gem',OpacityMask:'hair'}}),{basecolor:'gem',opacity:'hair'});
const skin={colors:[{name:'BaseGlowColor',rgba:[1,1,1,0]},{name:'EmissiveColor',rgba:[1,.02,.02,0]}],
 scalars:[{name:'GlowStrength',value:8},{name:'EmissiveStrength',value:0}]};
assert.equal(emissiveColorIndex(skin.colors),1,'A separate white base glow must not tint the emissive mask');
assert.equal(emissiveColorIndex(null),-1);
material.emissiveMap=new THREE.Texture();applyEmissive(material,skin);
assert.equal(material.emissiveIntensity,0,'Disabled tattoos must not glow');
assert.deepEqual(material.emissive.toArray(),[1,.02,.02]);
skin.scalars[1].value=.038;applyEmissive(material,skin);
assert.equal(material.emissiveIntensity,.038,'Small authored emission must not be raised to a brightness floor');
skin.scalars[1].value=9;applyEmissive(material,skin,[.1,.2,.3]);
assert.equal(material.emissiveIntensity,9);assert.deepEqual(material.emissive.toArray(),[.1,.2,.3]);
skin.scalars[1].value=-1;applyEmissive(material,skin);assert.equal(material.emissiveIntensity,0);
material.emissiveMap=null;applyEmissive(material,skin);
assert.deepEqual(material.emissive.toArray(),[0,0,0],'Removing an emissive map must clear its previous glow');
const gemGeometry=new THREE.BufferGeometry();
gemGeometry.setAttribute('position',new THREE.Float32BufferAttribute([
  -.597,1.966,.213, .275,2.193,.313, .2,1.682,-.255,
],3));
gemGeometry.setAttribute('uv',new THREE.Float32BufferAttribute([.5,.5, .5,.5, .5,.5],2));
const yggrootBody='Characters/1027/1027301/Meshes/SK_1027_1027301';
assert.ok(surfaceTools.applyYggrootGemColours(gemGeometry,yggrootBody,'MI_1027301_Gem_Merge01'));
const gemColour=gemGeometry.getAttribute('color');
near(new THREE.Vector3().fromBufferAttribute(gemColour,0),Array.from(new Float32Array([.94271,.02638,0])));
near(new THREE.Vector3().fromBufferAttribute(gemColour,1),Array.from(new Float32Array([.59238,.03347,.76562])));
assert.equal(surfaceTools.applyYggrootGemColours(gemGeometry,yggrootBody,'MI_1027301_Body'),false);
const runeUV=gemGeometry.getAttribute('atelierRuneUV');
assert.ok(runeUV, 'Each gem needs a UV on its own rune tile');
assert.ok(Math.abs(runeUV.getX(0)-.875)<1e-7);
assert.ok(Math.abs(runeUV.getX(1)-.375)<1e-7);
const splitGem={
 surface:{shader_master:'M_1027301_Gem',blend_mode:'BLEND_Masked'},
 textures:{LogoTex:'authored-rune'},
};
assert.equal(previewEffects(splitGem)?.maps.yggrootRune,'authored-rune');
const mergedGem={
 surface:{shader_master:'M_1027301_Gem_Merge',blend_mode:'BLEND_Masked'},
 game_rel:'Characters/1027/1027301/Materials/MI_1027301_Gem_Merge01',
};
assert.ok(previewEffects(mergedGem)?.maps.yggrootRuneAtlas);
assert.deepEqual(previewEffects(mergedGem).params,{});
const forceMesh='Characters/1054/1054001/Weapons/PhoenixVFX/Meshes/SK_WP_1054001_PhoenixVFX_Lobby';
const forceFigure={
 mesh_game_rel:forceMesh,
 surface:{parent:'M_Phoenix_Body_1_001',blend_mode:'BLEND_Masked'},
 textures:{GalaxyTex1:'smoke',Fresnel_Mask_Tex:'rim'},
 colors:[{name:'GalaxyTex_Color1',rgba:[.85,.37,.07,1]}],
};
const forceMaterial=new THREE.MeshStandardMaterial();
applySurface(forceMaterial,forceFigure);
assert.equal(forceMaterial.translucency.kind,'phoenixForce');
assert.deepEqual(forceMaterial.translucency.uniforms.atelierForceTint,[.85,.37,.07]);
assert.equal(forceMaterial.depthWrite,true,'The figure must occlude overlapping flame cards');
assert.equal(forceMaterial.toneMapped,false);
assert.equal(forceMaterial.userData.skipGalleryContour,true);
assert.equal(previewEffects({...forceFigure,mesh_game_rel:'Characters/1054/1054001/Meshes/SK_1054_1054001'}),null);
const queenMesh=forceMesh.replaceAll('1054001','1054002');
const queenRoot='VFX/Materials/Characters/1054/Materials/1054002/';
const queenHair={
 mesh_game_rel:queenMesh,game_rel:queenRoot+'MI_FireHair_86_003',
 surface:{parent:'M_1054505_Fire_02',blend_mode:'BLEND_Masked'},
 textures:{StarTex3:'unused',GalaxyColorTex:'unused',GalaxyTex1:'smoke'},
 scalars:[{name:'StarTex3_Size',value:0}],
 colors:[{name:'LinerColor01',rgba:[3,1.125,.125,0]}],
};
assert.deepEqual(previewEffects(queenHair).uniforms.atelierForceTint,[1,.375,.125/3],
 'Black Queen inherits a disabled star map. Use the authored fire gradient for her companion hair');
assert.deepEqual(previewEffects({...queenHair,scalars:[{name:'StarTex3_Size',value:1}]}).uniforms.atelierForceTint,
 [.45,.89,.81],'An active star layer keeps the cosmic crown');
const queenBody={...forceFigure,mesh_game_rel:queenMesh,game_rel:queenRoot+'MI_Phoenix_Body_86_002',
 colors:[{name:'LinerColor01',rgba:[.6,.6,.6,1]},{name:'BackRimColor',rgba:[2,0,.12,1]}]};
assert.deepEqual(previewEffects(queenBody).uniforms.atelierForceTail,[1,0,.06]);
assert.deepEqual(previewEffects({...queenBody,mesh_game_rel:forceMesh}).uniforms.atelierForceTail,[.6,.6,.6]);
const forceFlame={
 mesh_game_rel:forceMesh,
 game_rel:'VFX/Materials/Characters/1054/Materials/MI_FireHair_1_001',
 surface:{parent:'M_1054_Fire_02',blend_mode:'BLEND_Masked'},
 textures:{SequencesTex:'atlas',Mask:'flame'},
 scalars:[{name:'USequences',value:5},{name:'VSequences',value:5}],
 colors:[{name:'Step2Color',rgba:[1,1,1,1]},{name:'LinerColor01',rgba:[2,.8,.1,1]}],
};
const flameMaterial=new THREE.MeshStandardMaterial();
applySurface(flameMaterial,forceFlame);
assert.equal(flameMaterial.depthWrite,false);
assert.deepEqual(flameMaterial.translucency.fireHot,[1,.4,.05]);
assert.equal(flameMaterial.translucency.maps.flipbook,'atlas');
const matsuri = {
 mesh_game_rel:'Characters/1042/1042003/Meshes/SK_1042_1042003',
 game_rel:'VFX/Materials/Characters/1042/Materials/1042003/MI_Fire_46_001',
 surface:{parent:'M_StdMoAni',blend_mode:'BLEND_TranslucentGreyTransmittance'},
 textures:{SequencesTex:'atlas',Mask:'falloff'},
 scalars:Object.entries({USequences:5,VSequences:5,Width:15,WidthBase:1.2,WidthTip:.3,WidthCurvity:2,Mask_Power:2,Step2_Alpha:.6})
  .map(([name,value])=>({name,value})),
 colors:[{name:'UV_TilingR_Mask',rgba:[1,1,90,0]},{name:'UV_S_O_Mask',rgba:[0,0,.1,0]},
  {name:'Step1Color',rgba:[2,.36,.032,1]},{name:'Step2Color',rgba:[4,1.6,.4,1]}],
};
for(const [suffix,folder] of [['',''],['_Lobby','Lobby/']]) for(const id of [1,3,4,6]){
 const game_rel='VFX/Materials/Characters/1042/Materials/1042003/'+folder+'MI_Fire_46_00'+id;
 const fire=previewEffects({...matsuri,mesh_game_rel:matsuri.mesh_game_rel+suffix,game_rel});
 assert.deepEqual(fire.fireWidth,[.15,1.2,.3,2],'Expand the narrow Matsuri fire strips in metres');
 assert.equal(fire.maps.flipbookMask,'falloff');
 assert.deepEqual(fire.fireMaskUV,[1,1,.1,0]);
 assert.deepEqual(fire.fireMaskShape,[Math.PI/2,2,1]);
 assert.deepEqual(fire.fireTint,[1,.18,.016]);
 assert.deepEqual(fire.fireHot,[1,.4,.1]);
 assert.equal(fire.fireCoverage,.6);
}
const fireShader = createTranslucentShading();
function compileFire(overrides){
 applySurface(flameMaterial,{...matsuri,...overrides});
 flameMaterial.translucentMaps={flipbook:new THREE.Texture(),flipbookMask:new THREE.Texture()};
 fireShader.update(flameMaterial,flameMaterial,0);
 const shader={vertexShader:THREE.ShaderLib.standard.vertexShader,fragmentShader:THREE.ShaderLib.standard.fragmentShader,uniforms:{}};
 fireShader.compile(shader,flameMaterial);
 return shader;
}
const mechShader=compileFire({});
assert.deepEqual(mechShader.uniforms.atelierFireWidth.value.toArray(),[.15,1.2,.3,2]);
assert.match(mechShader.vertexShader,/transformed \+= tangent\.xyz[^]*#include <skinning_vertex>/);
for(const other of [{game_rel:matsuri.game_rel.replace('001','002')},{mesh_game_rel:matsuri.mesh_game_rel+'_Girl'},
 {scalars:matsuri.scalars.filter(row=>row.name!=='Width')},{surface:{...matsuri.surface,parent:'M_Std'}}]){
 assert.doesNotMatch(compileFire(other).vertexShader,/atelierFireWidth/);
}
const iceSurface={blend_mode:'BLEND_Masked'};
const iceLegs=new THREE.MeshStandardMaterial();
const iceRoot='Characters/1054/1054301/Materials/';
for(const folder of ['', 'Lobby/']){
 applySurface(iceLegs,{surface:iceSurface,game_rel:iceRoot+folder+'MI_1054301_Equip_01'});
 assert.equal(iceLegs.userData.skipGalleryContour,true);
}
applySurface(iceLegs,{surface:iceSurface,game_rel:iceRoot+'MI_1054301_Equip_03'});
assert.equal(iceLegs.userData.skipGalleryContour,false);
const warlockInfo={
 surface:{parent_path:'Characters/1046/1046CommonMaterial/302/M_1046302_Body'},
 textures:{GalaxyMask:'mask',BaseTexture1:'trail'},
 colors:[{name:'BlackHole_OS',rgba:[0,0,0,.13]},{name:'BlackHoleColor',rgba:[.02,0,0,1]},
  {name:'Step2Color',rgba:[0,.4,1,1]},{name:'Step3Color',rgba:[.4,1,1,1]}],
};
const ring=previewEffects(warlockInfo);
assert.equal(ring.kind,'warlockRing');
assert.equal(ring.uniforms.atelierWarlockRing[0],.13);
assert.deepEqual(previewEffects(warlockInfo,{Step3Color:[1,0,.5,1]}).uniforms.atelierWarlockCyan,[1,0,.5]);
assert.equal(previewEffects({...warlockInfo,textures:{GalaxyMask:'mask'}}),null);
assert.equal(previewEffects({...warlockInfo,surface:{parent_path:'Other/M_1046302_Body'}}),null);
assert.equal(previewEffects({...warlockInfo,surface:{parent_path:warlockInfo.surface.parent_path.toLowerCase()}}),null);
assert.equal(previewEffects({...warlockInfo,colors:[...warlockInfo.colors,warlockInfo.colors[0]]}),null);
assert.equal(previewEffects(warlockInfo,{BlackHole_OS:[0,0,0,Infinity]}),null);
assert.equal(previewEffects(warlockInfo,{BlackHole_OS:[0,0,0,0]}),null);
assert.equal(previewEffects({...warlockInfo,textures:{...warlockInfo.textures,galaxy_mask:'duplicate'}}),null);
assert.equal(surfaceTools.cosmicSurface(warlockInfo),null);
assert.match(surfaceTools.ringPreviewNote({...warlockInfo,textures:{GalaxyMask:'mask'}},{}), /BaseTexture1/);
assert.match(surfaceTools.ringPreviewNote(warlockInfo,{translucentMaps:{warlockMask:{}}}), /trail.*load/i);
assert.match(surfaceTools.ringPreviewNote(warlockInfo,{translucentMaps:{warlockTrail:{}}}), /mask.*load/i);
assert.match(surfaceTools.ringPreviewNote(warlockInfo,{translucentMaps:{warlockMask:{},warlockTrail:{}}}), /approximate/i);
assert.equal(surfaceTools.ringPreviewNote({...warlockInfo,surface:{parent_path:'Other/M_1046302_Body'}},{}),'');
const astralGunOverlay = {
  game_rel: 'Characters/1066/1066300/Weapons/Gun_L/Materials/MI_WP_1066300_03',
  surface: {parent: 'M_1036301_Glass', blend_mode: 'BLEND_Additive'},
  textures: {FX_FlowMask: 'pistol-pattern', FX_FlowTex: 'flow'},
  colors: [{name: 'Glass_EmissiveColor', rgba: [.01, .195, .43, 1]}],
};
const pistolGlass = previewEffects(astralGunOverlay);
assert.equal(pistolGlass.kind, 'astralGunGlass');
assert.equal(pistolGlass.maps.astralGunMask, 'pistol-pattern');
assert.deepEqual(pistolGlass.uniforms.atelierAstralGunTint, [.01, .195, .43]);
const forearmGlass = previewEffects({...astralGunOverlay, game_rel: 'Characters/Common/Materials/M_Hide',
  preview_game_rel: 'Characters/1066/1066300/Materials/MI_WP_1066300_LongGun_05',
  textures: {...astralGunOverlay.textures, FX_FlowMask: 'forearm-pattern'}});
assert.equal(forearmGlass.kind, 'astralGunGlass');
assert.equal(forearmGlass.maps.astralGunMask, 'forearm-pattern');
assert.notEqual(previewEffects({...astralGunOverlay, game_rel: 'Characters/1036/1036301/Materials/Other'}).kind,
  'astralGunGlass');
for (const folder of ['Materials', 'Materials/Lobby']) {
  const capeInfo = {
    game_rel: `Characters/1066/1066300/${folder}/MI_1066300_Equip_05`,
    surface: {parent: 'M_1066_Galaxy_Cape', two_sided: true, blend_mode: 'BLEND_Masked'},
    textures: {BackBaseColor: 'blue-lining', GalaxyMask: 'cape-coverage', GalaxyTex1: 'cloud',
      GalaxyTex2: 'haze', StarTex3: 'star-field', StarTex4: 'constellations'},
    colors: [{name: 'StarTex4_Color', rgba: [3, 1.74, .72, 1]},
      {name: 'StarTex4_Color_Back', rgba: [.9, 2.82, 3, 1]}],
  };
  const galaxy = previewEffects(capeInfo);
  assert.equal(galaxy?.kind, 'astralCapeGalaxy');
  assert.equal(galaxy.maps.liningColour, 'blue-lining');
  assert.equal(galaxy.maps.galaxyCoverage, 'cape-coverage');
  assert.equal(galaxy.maps.galaxyStars, 'star-field');
  assert.equal(galaxy.maps.galaxyConstellations, 'constellations');
  assert.deepEqual(galaxy.uniforms.atelierGalaxyConstellationTint, [3, 1.74, .72]);
  assert.deepEqual(galaxy.uniforms.atelierGalaxyBackConstellationTint, [.9, 2.82, 3]);
  assert.equal(previewEffects({...capeInfo, game_rel: capeInfo.game_rel.replace('Equip_05', 'Equip_04')}), null);
}
for (const [id, slot] of [['1066001', '05'], ['1066100', '05'], ['1066101', '04'], ['1066500', '01']]) {
  for (const folder of ['Materials', 'Materials/Lobby']) {
    const cloth = previewEffects({
      game_rel: `Characters/1066/${id}/${folder}/MI_${id}_Equip_${slot}`,
      surface: {parent: 'M_1066002_Cape', blend_mode: 'BLEND_Masked', two_sided: true},
      textures: {BaseColor: 'exterior', BackBaseColor: `lining-${id}`, Star1Tex: 'shared-ability-stars'},
    });
    assert.equal(cloth?.kind, 'capeLining');
    assert.deepEqual(cloth.maps, {liningColour: `lining-${id}`});
  }
}
for (const form of ['', '_Lobby']) {
  const cape = {
    mesh_game_rel: 'Characters/1046/1046001/Meshes/SK_1046_1046001' + form,
    surface: {shader_master: 'M_Common_Cape', two_sided: true},
    textures: {BaseColor: 'gold-exterior', BackBaseColor: 'jade-lining'},
    colors: [{name: 'BackBaseTint', rgba: [.25, .25, .25, 0]}],
  };
  const lining = previewEffects(cape);
  assert.equal(lining?.kind, 'capeLining');
  assert.equal(lining.maps.liningColour, 'jade-lining');
  assert.deepEqual(lining.uniforms.atelierLiningTint, [.25, .25, .25]);
  assert.equal(previewEffects({...cape, surface: {...cape.surface, two_sided: false}}), null);
}
for (const [folder, suffix] of [['Materials', ''], ['Materials/Lobby', '_Lobby']]) {
  const thor = {
    game_rel: 'Characters/1039/1039007/' + folder + '/MI_1039007_Equip_04_FX02',
    mesh_game_rel: 'Characters/1039/1039500/Meshes/SK_1039_1039500' + suffix,
    surface: {shader_master: 'M_Common_Cape', blend_mode: 'BLEND_Masked', two_sided: true},
    textures: {BaseColor: 'sublime-exterior', BackBaseColor: 'sublime-lining'},
    colors: [{name: 'BackBaseTint', rgba: [2, 2, 2, 1]}],
  };
  const lining = previewEffects(thor);
  assert.equal(lining?.kind, 'capeLining');
  assert.equal(lining.maps.liningColour, 'sublime-lining');
  assert.deepEqual(lining.uniforms.atelierLiningTint, [2, 2, 2]);
  assert.equal(previewEffects({...thor, game_rel: thor.game_rel.replaceAll('1039007', '1039500')}), null);
}
for (const [folder, suffix, master] of [['Materials', '', 'M_1054002_Cape'], ['Materials/Lobby', '_Lobby', 'M_Common_Cape']]) {
  const queen = {
    game_rel: 'Characters/1054/1054002/' + folder + '/MI_1054002_Equip_03',
    mesh_game_rel: 'Characters/1054/1054002/Meshes/SK_1054_1054002' + suffix,
    surface: {parent: master, blend_mode: 'BLEND_Masked', two_sided: true},
    textures: {BaseColor: 'T_1054002_Equip_03_D', BackBaseColor: 'T_1054002_Equip_04_D'},
  };
  const lining = previewEffects(queen);
  assert.equal(lining?.kind, 'capeLining', 'Black Queen has a separate red inner surface');
  assert.deepEqual(lining.maps, {liningColour: queen.textures.BackBaseColor});
  assert.deepEqual(previewEffects(queen, {BackBaseTint: [.8, .5, .6, 1]}).uniforms.atelierLiningTint, [.8, .5, .6]);
  assert.equal(previewEffects({...queen, game_rel: queen.game_rel.replace('Equip_03', 'Equip_04')}), null);
  assert.equal(previewEffects({...queen, mesh_game_rel: queen.mesh_game_rel.replaceAll('1054002', '1054001')}), null);
  assert.equal(previewEffects({...queen, textures: {BaseColor: 'exterior'}}), null);
}
const capeGlass = new THREE.MeshStandardMaterial();
applySurface(capeGlass, {
  game_rel: 'Characters/1066/1066500/Materials/Lobby/MI_1066500_Equip_07',
  surface: {parent: 'M_1066500_CapeGlass', blend_mode: 'BLEND_TranslucentGreyTransmittance', opacity: 1},
  scalars: [{name: 'GlassOpacity', value: .7}],
});
assert.equal(capeGlass.opacity, .7);
assert.equal(capeGlass.transparent, true);
const shader={uniforms:{},vertexShader:'#include <begin_vertex>',fragmentShader:'#include <opaque_fragment>'};
compileWarlockRing(shader,{});
assert.match(shader.vertexShader,/vWarlockPosition = position/);
assert.match(shader.fragmentShader,/texture2D\(atelier_warlockMask/);
const warlockRig=rig('head',false), star=new THREE.Group();
const starPiece=new THREE.Mesh(new THREE.PlaneGeometry(),new THREE.MeshBasicMaterial());star.add(starPiece);
await loadWarlockStar('Characters/1046/1046302/Meshes/SK_1046_1046302_Lobby',warlockRig.root,
 warlockRig.rig,async ()=>({scene:star}),async ()=>new THREE.Texture(),()=>{});
assert.equal(star.parent,warlockRig.socket);
assert.equal(starPiece.userData.previewEffect,true);
const before=star.getWorldPosition(new THREE.Vector3());
warlockRig.socket.position.y+=.4;
const after=star.getWorldPosition(new THREE.Vector3());
assert.ok(after.distanceTo(before)>.39,'The game star geometry follows the head bone');
const geometry=new THREE.BufferGeometry();geometry.setAttribute('position',new THREE.Float32BufferAttribute(new Array(18).fill(0),3));
geometry.setAttribute('skinIndex',new THREE.Uint16BufferAttribute([1,0,0,0,1,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],4));
geometry.setAttribute('skinWeight',new THREE.Float32BufferAttribute([1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0],4));
geometry.setIndex([0,1,2,3,4,5]);geometry.addGroup(0,3,0);geometry.addGroup(3,3,1);
const swordMat=new THREE.MeshStandardMaterial(),armourMat=new THREE.MeshStandardMaterial();swordMat.name='MI_Weapon';armourMat.name='MI_WeaponTrim';
const embedded=new THREE.SkinnedMesh(geometry,[swordMat,armourMat]);embedded.skeleton=new THREE.Skeleton([sharedBody.rig.nodes.get('root').node,sharedBody.rig.nodes.get('SwordRoot').node]);
sharedBody.root.add(embedded);
assert.deepEqual([...embeddedWeaponMaterials(sharedBody,[sharedWeapon])],[swordMat]);
geometry.groups[1].materialIndex=0;assert.equal(embeddedWeaponMaterials(sharedBody,[sharedWeapon]).size,0);
geometry.groups[1].materialIndex=1;
geometry.setAttribute('skinWeight',new THREE.Float32BufferAttribute([.5,0,0,0,.5,0,0,0,.5,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0],4));
geometry.setAttribute('weights_1',new THREE.Float32BufferAttribute([.5,0,0,0,.5,0,0,0,.5,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],4));
assert.deepEqual([...embeddedWeaponMaterials(sharedBody,[sharedWeapon])],[swordMat],
 'Unpaired secondary weights have no joint indices');
geometry.setAttribute('joints_1',new THREE.Uint16BufferAttribute(new Array(24).fill(0),4));
assert.equal(embeddedWeaponMaterials(sharedBody,[sharedWeapon]).size,0,
 'A section with secondary body weights must stay visible');
console.log('PASS physical reference, animated socket, shared rig, independent dual clone, translucent and masked materials');
'''
            source=source.replace('ATTACHMENT',(ROOT/'gui/viewport-attachments.js').as_uri()).replace('SURFACE',(ROOT/'gui/viewport-materials.js').as_uri())
            source=source.replace('WARLOCK',(ROOT/'gui/viewport-warlock.js').as_uri()).replace('STRANGE',(ROOT/'gui/viewport-strange.js').as_uri())
            source=source.replace('TRANSLUCENCY',(ROOT/'gui/viewport-translucency.js').as_uri())
            script.write_text(source,encoding='utf-8')
            result=subprocess.run([shutil.which('node'),'--no-warnings','--experimental-loader',loader.as_uri(),str(script)],capture_output=True,text=True,encoding='utf-8',timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_sync_lobby_forms_skips_redundant_select_rebuilds(self):
        script = r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('let lobbyForms = [],');
const end = source.indexOf('async function loadLobbyForms()', start);
assert.ok(start >= 0 && end > start);
let rebuilds = 0;
const elements = {
  'viewport-lobby-form-controls': {hidden: false},
  'viewport-load-lobby-forms': {hidden: false, disabled: false, textContent: ''},
  'viewport-lobby-form-row': {hidden: false},
  'viewport-lobby-form': {
    disabled: false, value: '',
    replaceChildren(...children) { rebuilds++; this.children = children; },
  },
};
const forms = [{shape: '0', meshes: [{name: 'SK_Lobby'}]}];
const env = {
  $: id => elements[id],
  Option: function(text, value) { return {text, value}; },
  meshSkin: '1036300', objects: [{}], modelLoading: false,
};
vm.createContext(env);
const labelStart = source.indexOf('function costumeFormLabel(');
const labelEnd = source.indexOf('// One row per top-level mesh', labelStart);
vm.runInContext(source.slice(labelStart, labelEnd) + source.slice(start, end) +
  '; this.setForms = f => { lobbyForms = f; }; this.setShape = s => { lobbyShape = s; };', env);
env.setForms(forms);
env.syncLobbyForms();
env.syncLobbyForms();
assert.equal(rebuilds, 1, 'Repeated sidebar sync must not rebuild unchanged lobby form options');
env.setShape('0');
env.syncLobbyForms();
assert.equal(rebuilds, 1);
assert.equal(elements['viewport-lobby-form'].value, '0');
env.setForms([...forms]);
env.syncLobbyForms();
assert.equal(rebuilds, 2, 'New lobbyForms array must refresh select options');
'''
        result = subprocess.run([shutil.which('node'), '-e', script, str(ROOT / 'gui/viewport.js')],
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)

    def test_roster_queues_catalogue_rebuild_during_inflight_identity_poll(self):
        script = r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('function loadCatalogue(');
const end = source.indexOf('window.addEventListener(\'atelier:catalogue-updated\'', start);
assert.ok(start >= 0 && end > start);
let pendingResolve, fetches = 0, renders = 0, cleared = 0;
const env = {
  pending: null, data: {heroes: [{name: 'Old'}], identities: {}}, inventoryTimer: null, rebuildQueued: false,
  clearTimeout: () => {}, setTimeout: () => 1,
  host: () => ({replaceChildren: () => { cleared++; }}),
  render: () => { renders++; },
  window: {AtelierCatalogueArt: {setIdentities: () => {}}},
  fetch: () => {
    fetches++;
    if (fetches === 1) {
      return new Promise(resolve => { pendingResolve = resolve; });
    }
    return Promise.resolve({ok: true, json: async () => ({heroes: [{name: 'Updated'}], identities: {}, identities_pending: false})});
  },
};
vm.createContext(env);
vm.runInContext(source.slice(start, end) + '; this.loadCatalogue = loadCatalogue; this.getData = () => data;', env);
(async () => {
  env.loadCatalogue({identityOnly: true});
  assert.equal(fetches, 1);
  env.loadCatalogue({rebuild: true});
  assert.equal(fetches, 1, 'Queued rebuild waits for inflight request');
  pendingResolve({ok: true, json: async () => ({heroes: [{name: 'Old'}], identities: {'1001': {}}, identities_pending: true})});
  await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(fetches, 2, 'Queued rebuild must execute once inflight identity poll settles');
  assert.equal(cleared, 1);
  assert.equal(renders, 1);
  assert.deepEqual(env.getData().heroes, [{name: 'Updated'}]);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
        result = subprocess.run([shutil.which('node'), '-e', script, str(ROOT / 'gui/roster.js')],
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)

    def test_search_refresh_error_preserves_rendered_results_and_clears_stale_selection_on_initial_error(self):
        script = r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('async function requestResults(');
const end = source.indexOf('function init(options)', start);
assert.ok(start >= 0 && end > start);
const attrs = {'aria-activedescendant': 'search-result-1-assets-1'};
const panelAttrs = {};
let announcement = '2 results shown for emote.';
let retries = 0, focused = false;
const input = {
  value: 'emote',
  focus: () => { focused = true; },
  setAttribute: (k, v) => { attrs[k] = v; },
  removeAttribute: k => { delete attrs[k]; },
};
const panel = {
  textContent: 'Existing results',
  childNodes: [{}],
  replaceChildren(node) { this.childNodes = [node]; this.textContent = node.textContent; },
  style: {height:'', removeProperty(key) { delete this[key]; }},
  setAttribute: (k, v) => { panelAttrs[k] = v; },
  removeAttribute: k => { delete panelAttrs[k]; },
};
let optionCount = 2;
const env = {
  document: { createElement: tag => ({
    tag, setAttribute(k, v) { this[k] = v; }, addEventListener(k, f) { this[k] = f; },
  }) },
  lookup: () => { retries++; },
  $: id => id === 'search-input' ? input : panel,
  timer: null, notice: null, controller: null, active: 0,
  announce: text => { announcement = text; },
  reveal: () => {}, rows: () => new Array(optionCount),
  AbortController, clearTimeout,
  window: {
    atelierFetch: async () => ({ok: false}),
  },
};
vm.createContext(env);
vm.runInContext(source.slice(start, end) + '; this.getActive = () => active;', env);
(async () => {
  const intent = {gen: 1, q: input.value, project: 'proj', current: () => true};
  await env.requestResults(intent, true);
  assert.equal(panel.textContent, 'Existing results', 'Background refresh failure must keep rendered results');
  assert.equal(env.getActive(), 0);
  assert.equal(attrs['aria-activedescendant'], 'search-result-1-assets-1');
  assert.equal(announcement, '2 results shown for emote.');
  optionCount = 0;
  panel.setAttribute('aria-busy', 'true');
  panel.style.height = '520px';
  await env.requestResults(intent);
  const retry = panel.childNodes[0];
  assert.equal(retry.tag, 'button');
  assert.equal(retry.role, 'option');
  assert.equal(retry['aria-selected'], 'false');
  assert.equal(retry.id, 'search-retry');
  assert.equal(panel.textContent, 'Search could not load. Press Enter or click to try again.');
  assert.equal(announcement, panel.textContent);
  retry.click();
  assert.equal(retries, 1);
  assert.equal(focused, true);
  assert.equal(panelAttrs['aria-busy'], undefined);
  assert.equal(panel.style.height, undefined);
  assert.equal(env.getActive(), -1);
  assert.equal(attrs['aria-activedescendant'], undefined);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
        result = subprocess.run([shutil.which('node'), '-e', script, str(ROOT / 'gui/search.js')],
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)

    def test_library_type_filter_includes_animation_option(self):
        html = (ROOT / 'gui/index.html').read_text(encoding='utf-8')
        self.assertIn('<option value="animation">Animations</option>', html)


if __name__=='__main__':unittest.main()
