import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
import {pathToFileURL} from 'node:url';
registerHooks({resolve(name, context, nextResolve) {
  return name === 'three'
    ? {url:pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit:true}
    : nextResolve(name, context);
}});
const T = await import('three');
const {createViewLights, portraitBox, portraitSubject} = await import('../gui/viewport-studio.js');
const {DirectionalLight, HemisphereLight, PerspectiveCamera, Vector3} = T;
const camera = new PerspectiveCamera();
const lights = [new HemisphereLight(), new DirectionalLight(), new DirectionalLight(), new DirectionalLight()];
lights[1].position.set(-.98,1.17,2.25);
lights[2].position.set(-2,.4,-1.02);
lights[3].position.set(1.9,.73,-.86);
const rig = createViewLights(lights, camera);
const fixture = lights.map(light => light.position.clone());
const close = (a, b) => assert.ok(a.distanceTo(b) < 1e-8, a.toArray() + ' vs ' + b.toArray());
const restored = () => lights.forEach((light,i) => close(light.position,fixture[i]));
for (const [yaw,pitch] of [[0,.2],[1,.31],[Math.PI,0],[-2,-.3],[1,.8]]) {
  camera.rotation.set(pitch,yaw,0,'YXZ');
  for (const weight of [0,1,.5,1,1]) {
    rig(weight, () => {
      close(lights[0].position,fixture[0]);
      const spin = new T.Quaternion().slerp(camera.quaternion,weight);
      for (let i=1;i<4;i++) close(lights[i].position,fixture[i].clone().applyQuaternion(spin));
    });
    restored();
  }
}
assert.throws(()=>rig(1,()=>{throw Error('lost graphics context');}),/lost graphics/);
restored();

// A single indexed body. The first face is cloth, and unused vertices include
// remote weapon geometry. Only the live skinned eye vertices should set the focus.
const geometry=new T.BufferGeometry();
geometry.setAttribute('position',new T.Float32BufferAttribute(
  [-12,-3,-3, 12,-3,-3, 2,-1,7, -.05,1.6,.03, .05,1.6,.03, 0,1.64,.07, 42,6,7],3));
geometry.setIndex([0,1,2,3,4,5]);
geometry.addGroup(0,3,0);
geometry.addGroup(3,3,1);
const eye=new T.MeshStandardMaterial();
eye.name='body::8';
const mesh=new T.SkinnedMesh(geometry,[new T.MeshStandardMaterial(), eye]);
mesh.getVertexPosition=(i,out)=>out.fromBufferAttribute(geometry.attributes.position,i).add(new Vector3(.5,.75,.9));
const root=new T.Group();
root.add(mesh);
root.position.set(-.35,.09,-.8);
const body={loaded:true,kind:'body',root};
const info={eye_preview:true,mesh_game_rel:'body'};
const data={'body::8':info};
const subject=(list=[body])=>portraitSubject(list,data,()=> 'body');
const box=portraitBox(subject());
const point=box.getCenter(new Vector3()), extent=box.getSize(new Vector3());
assert.ok(Math.abs(point.x-.15)<1e-6 && Math.abs(point.z-.15)<1e-6 && point.y>2.40 && point.y<2.48);
assert.ok(extent.x>=.3 && extent.x<=.42 && Math.abs(extent.y-extent.x)<1e-8);
assert.equal(subject([]),null);
assert.equal(subject([body,body]),null);
assert.ok(subject([body,{...body,kind:'weapon'}]));
assert.equal(subject([{...body,loaded:false}]),null);
assert.equal(portraitSubject([body],data,()=> 'other'),null);
for(const flag of ['eye_atlas','hidden','material_error','preview_hidden','mapping_error']) {
  info[flag]=true;
  assert.equal(subject(),null,flag);
  delete info[flag];
}
eye.visible=false;
assert.equal(portraitBox(subject()),null);
eye.visible=true;
mesh.visible=false;
assert.equal(portraitBox(subject()),null);
mesh.visible=true;
data['body::9']={...info};
assert.equal(subject(),null);
delete data['body::9'];
geometry.setDrawRange(0,3);
assert.equal(portraitBox(subject()),null);
geometry.setDrawRange(0,6);
geometry.index.setX(5,999);
assert.equal(portraitBox(subject()),null);
geometry.index.setX(5,5);
geometry.attributes.position.setY(5,NaN);
assert.equal(portraitBox(subject()),null);
console.log('Studio view lights, group bounds and guarded portrait framing passed');
