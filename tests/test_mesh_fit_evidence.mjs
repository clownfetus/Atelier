// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
const three=new URL('../gui/vendor/three/three.module.min.js',import.meta.url).href;
const addons=new URL('../gui/vendor/three/jsm/',import.meta.url).href;
registerHooks({resolve(spec,ctx,next){return next(spec==='three'?three:spec.startsWith('three/addons/')?addons+spec.slice(13):spec,ctx);}});
const THREE=await import('three');
const {bookmarkFitCamera,restoreFitCamera,fitRigAnchors,fitRigWitness,createFitBookmarks,mountFitEvidence}=await import('../gui/mesh-fit-evidence.js');

function preview({alter=false,duplicate=false,reflected=false}={}) {
  const scene=new THREE.Group(), pelvis=new THREE.Bone(), shoulder=new THREE.Bone(), hand=new THREE.Bone();
  pelvis.name='pelvis';shoulder.name='shoulder_L';hand.name='hand_L';
  pelvis.position.y=.2;shoulder.position.set(.25,.35,.04);hand.position.set(.3,0,.08);
  shoulder.quaternion.setFromAxisAngle(new THREE.Vector3(0,1,0),reflected?.25:-.25);
  scene.add(pelvis);pelvis.add(shoulder);shoulder.add(hand);
  if(alter)hand.position.y+=.05;
  if(duplicate){const second=new THREE.Bone();second.name='shoulder_L';pelvis.add(second);}
  return {scene,pelvis,shoulder,hand,parser:{json:{asset:{generator:reflected?'SharpGLTF':'Fixture'}}}};
}

function almost(a,b){assert.ok(Math.abs(a-b)<1e-7,`${a} != ${b}`);}
const original=preview({reflected:true}), fitted=preview();
const valid={skeleton_preserved:true,rig_bones:3};
const anchors=fitRigAnchors([original,fitted],valid);
assert.deepEqual(anchors.map(x=>x.name),['hand_L','pelvis','shoulder_L']);
assert.deepEqual(fitRigAnchors([original,fitted],{...valid,skeleton_preserved:false}),[]);
assert.deepEqual(fitRigAnchors([original,fitted],{...valid,rig_bones:4}),[]);
assert.ok(!fitRigAnchors([original,preview({alter:true})],valid).some(x=>x.name==='hand_L'));
assert.ok(!fitRigAnchors([original,preview({duplicate:true})],{...valid,rig_bones:4}).length);
const camera=new THREE.PerspectiveCamera(34,1,.01,100);
camera.position.z=5;camera.updateMatrixWorld();
const controls={target:new THREE.Vector3(0,.3,0),updates:0,update(){this.updates++;camera.lookAt(this.target);camera.updateMatrixWorld();}};
controls.update();
const proof=anchors.find(a=>a.name==='shoulder_L');
const rest=fitRigWitness(proof,camera,400,200);
almost(rest[0].distance,0);almost(rest[1].distance,0);
almost(rest[0].point.x+200,rest[1].point.x);
almost(rest[0].point.y,rest[1].point.y);
fitted.shoulder.position.y+=.12;fitted.scene.updateMatrixWorld(true);
const posed=fitRigWitness(proof,camera,400,200);
almost(posed[0].distance,0);almost(posed[1].distance,.12);
assert.ok(posed[1].point.y<rest[1].point.y);
fitted.shoulder.position.x=100;fitted.scene.updateMatrixWorld(true);
assert.equal(fitRigWitness(proof,camera,400,200)[1].point,null);

const view=bookmarkFitCamera(camera,controls), marks=createFitBookmarks(3);
const first=marks.add(.48,view,' Shoulder sleeve ');
const last=marks.add(1.55,view);
const middle=marks.add(.79,view);
assert.deepEqual(marks.list().map(x=>x.id),[first.id,middle.id,last.id]);
assert.equal(marks.next(first.id,0),middle);assert.equal(marks.next(last.id,0),first);
assert.equal(marks.next(null,.5),middle);
assert.equal(first.note,'Shoulder sleeve');
assert.equal(marks.add(2,view),null);
camera.position.x=8;camera.aspect=.6;controls.target.y=2;
restoreFitCamera(camera,controls,first.view);
assert.deepEqual(camera.position.toArray(),view.position);
assert.deepEqual(controls.target.toArray(),view.target);
assert.equal(camera.aspect,.6,'retain the current aspect after resize');
marks.clear();assert.deepEqual(marks.list(),[]);

// Exercise the temporary review controls without needing a WebGL/GPU test host.
class El extends EventTarget {
  constructor(tag){super();this.tagName=tag.toUpperCase();this.children=[];this.style={};this.value='';}
  append(...children){this.children.push(...children);children.forEach(c=>c.parent=this);}
  after(el){this.parent.append(el);}
  remove(){this.parent.children=this.parent.children.filter(c=>c!==this);}
  setAttribute(k,v){this[k]=v;}
  replaceChildren(...children){this.children=[];this.append(...children);}
}
globalThis.document={createElement:tag=>new El(tag)};
globalThis.Option=class extends El {constructor(text,value){super('option');this.textContent=text;this.value=value;}};
const wrap=new El('div'),host=new El('div');wrap.append(host);
let pose=.48;
const ui=mountFitEvidence({host,anchors,camera,controls,getTime:()=>pose,setTime:value=>{pose=value;},setRest:()=>{pose=null;},draw(){}});
const panel=wrap.children[1], rail=panel.children[2], [note,save,menu,next,compare]=rail.children;
assert.ok(save.disabled);ui.available(false);assert.ok(save.disabled&&next.disabled);
ui.available(true);note.value='Shoulder here';save.onclick();
assert.ok(!next.disabled);
pose=1.2;ui.poseChanged();save.onclick();
next.onclick();almost(pose,.48);
compare.onclick();assert.equal(pose,null);
compare.onclick();almost(pose,.48);
const select=panel.children[4], guide=host.children[0];panel.open=true;select.value='2';
ui.draw(400,200);assert.equal(guide.hidden,false);
panel.open=false;ui.draw(400,200);assert.equal(guide.hidden,true);
ui.dispose();assert.equal(wrap.children.length,1);assert.equal(host.children.length,0);
console.log('PASS: verified physical joint correspondence, both projections, offscreen rejection, exact matched camera, ordered marks, rest/pose, unavailable controls and disposal');
