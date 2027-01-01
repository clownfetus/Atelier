// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
const three = new URL('../gui/vendor/three/three.module.min.js', import.meta.url).href;
registerHooks({resolve:(name,ctx,next)=>next(name==='three'?three:name,ctx)});
const THREE = await import('three');
const {createViewportAnimation} = await import('../gui/viewport-animation.js');

class Control extends EventTarget {
  value=''; options=[]; attrs={};
  get selectedOptions() { return this.options.filter(item=>item.value===this.value); }
  replaceChildren(...entries) { this.options=entries; }
  setAttribute(name,value) { this.attrs[name]=value; }
  change(value) { this.value=value; this.dispatchEvent(new Event('change')); }
  append(...entries) { this.options.push(...entries); }
}
globalThis.Option = class { constructor(label,value) { Object.assign(this,{label,value}); } };
const control = new Control(), button = new Control();
const elements = {'viewport-animation':control, 'viewport-play':button};
globalThis.document = Object.assign(new EventTarget(), {
  getElementById:id=>elements[id], documentElement:{dataset:{motionMode:'full'}}, hidden:false,
});
globalThis.window = new EventTarget();
window.AtelierMotionPolicy = {mode:()=>document.documentElement.dataset.motionMode};
globalThis.matchMedia = () => still;
const still = Object.assign(new EventTarget(),{matches:false});
const clips = ['A','B','C','D','Failed'].map(clip=>({label:clip,game_rel:clip,is_idle:clip==='A'}));
const root = new THREE.Group(), bone = new THREE.Bone(); bone.name='spine'; root.add(bone);
let currentRoot=root;
const hold = new Map();
let notice=0, frames=0, changes=0;
const reply = (clip, position, incompatible=false) => ({
  ok:true,version:2,space:'atelier-gltf-local',name:clip,duration:2,
  tracks:[{bone:'spine',times:[0,2],positions:[position,0,0,position,0,0],
    ...(incompatible?{rotations:[0,0,0,1,0,0,0,1]}:{})}],
});
const defaultPositions={A:2,B:8,C:14,D:20};
const response = data=>({json:async()=>data});
const anim=createViewportAnimation({
  objects:()=>[{root:currentRoot}], frame:()=>{frames++}, changed:()=>{changes++}, notify:()=>{notice++},
  fetch:async (uri,init)=>{
    if(uri.startsWith('/api/idle_animations?')) return response({ok:true,animations:clips});
    const {animation_rel:clip}=JSON.parse(init.body);
    if(hold.has(clip)) return new Promise(resolve=>hold.set(clip, data=>resolve(response(data))));
    if(clip==='Failed') return response({ok:false,error:'fixture rejects clip'});
    return response(reply(clip,defaultPositions[clip],clip==='D'));
  },
});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const closeTo=(actual,expected)=>assert.ok(Math.abs(actual-expected)<1e-6,actual+' differs from '+expected);

await anim.discover('Fixture');
closeTo(bone.position.x,2);
assert.equal(frames,1,'initial fit remains');
hold.set('B',null);
control.change('B');
assert.equal(control.disabled,false,'a decoded active pose leaves selection available while replacement loads');
closeTo(bone.position.x,2);
await tick();
hold.get('B')(reply('B',8));hold.delete('B');
await tick();
closeTo(bone.position.x,2);
assert.equal(anim.snapshot().clip,'B');
assert.equal(frames,1,'a verified same-rig switch never reframes');
anim.update(.08);
assert.ok(bone.position.x>2&&bone.position.x<8);
anim.update(.13);
closeTo(bone.position.x,8);
assert.equal(changes>0,true);

hold.set('A',null);hold.set('C',null);
control.change('A'); await tick();
control.change('C'); await tick();
hold.get('C')(reply('C',14));hold.delete('C');await tick();
hold.get('A')(reply('A',2));hold.delete('A');await tick();
assert.equal(anim.snapshot().clip,'C');
closeTo(bone.position.x,8);
anim.seek(.7);
closeTo(bone.position.x,14);
closeTo(anim.snapshot().time,.7);
assert.equal(anim.playing(),false);

control.change('A'); await tick();
closeTo(bone.position.x,14);
document.documentElement.dataset.motionMode='off';window.dispatchEvent(new Event('atelier:preferences'));
closeTo(bone.position.x,2);
document.documentElement.dataset.motionMode='calm';
control.change('B'); await tick();
closeTo(bone.position.x,8);
document.documentElement.dataset.motionMode='full';
still.matches=true;
control.change('C');await tick();closeTo(bone.position.x,14);
still.matches=false;
control.change('D');await tick();closeTo(bone.position.x,20);
assert.equal(frames,2,'incompatible track sets take the existing immediate route');
control.change('Failed');await tick();
closeTo(bone.position.x,20);
assert.equal(notice,1);
assert.equal(anim.snapshot().clip,'D');
assert.equal(control.value,'Failed','retain failed user choice for retry/reporting');

assert.equal(await anim.restorePose({clip:'A',time:.4}),true);
closeTo(bone.position.x,2);closeTo(anim.snapshot().time,.4);
assert.equal(anim.playing(),false);
hold.set('B',null);control.change('B');await tick();
anim.reset();
hold.get('B')(reply('B',8));hold.delete('B');await tick();
closeTo(bone.position.x,0);
assert.equal(anim.snapshot().clip,'');
assert.equal(notice,1,'stale results never emit warnings or rebind a closed viewer');

await anim.discover('Fixture');
const replacement=new THREE.Group(), replacementBone=new THREE.Bone();
replacementBone.name='spine';replacement.add(replacementBone);currentRoot=replacement;
control.change('B');await tick();
closeTo(replacementBone.position.x,8);
// An embedded name-bound action and a decoded UUID-bound action may resolve to the
// same bone, but Three treats their separate names as distinct PropertyMixers.
anim.reset();
currentRoot=root;
anim.register({scene:root,animations:[new THREE.AnimationClip('Idle Alias',2,[
  new THREE.VectorKeyframeTrack('spine.position',[0,2],[24,0,0,24,0,0]),
])]});
await anim.discover('Fixture');
control.change('A');await tick();
closeTo(bone.position.x,2);
control.change('embedded:0');await tick();
closeTo(bone.position.x,24);
console.log('PASS: same-rig blend, queued rapid choices, exact restore and scrub, still modes, incompatible fallback and reset');
