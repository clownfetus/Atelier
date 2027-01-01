// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
const {previewPaintTint, textureRoles} = await import('../gui/viewport-materials.js');
const hdr = [200,200,200,0];
const crystal = {
  game_rel:'Characters/0000/0000001/Materials/MI_Example',
  surface:{shader_master:'M_Common_Crystal',shader_master_path:'Characters/Common/Materials/M_Common_Crystal',blend_mode:'BLEND_Masked'},
  colors:[{name:'BaseColor',rgba:hdr}],
  textures:{BaseTex:'Decoy',DiaColorTex:'Optics',RimLine:'Edge',DiffuseTex:'Paint'},
};
for (const params of [crystal,
    {...crystal,textures:{...Object.fromEntries(Object.entries(crystal.textures).reverse())}},
    {...crystal,texture_roles:{basecolor:'Paint'},texture_sources:[
      {slot:'BaseTex',custom:true,url:'unused'},
      {slot:'DiffuseTex',custom:true,url:'/api/material_custom_texture/preview?slot=DiffuseTex',preview_role:'basecolor'}]}]) {
  assert.equal(textureRoles(params).basecolor,'Paint');
  assert.equal(previewPaintTint(params,hdr),null);
  assert.equal(previewPaintTint(params,hdr.slice(0,3)),null);
  for (const tint of [[200,200,199,0],[0,0,0,0],[0,.5,1,1],[200,200,200,1]]) {
    assert.deepEqual(previewPaintTint(params,tint),tint);
  }
}
for (const other of [
  {surface:{...crystal.surface,shader_master_path:'Other/M_Common_Crystal'}},
  {surface:{...crystal.surface,blend_mode:'BLEND_Translucent'}},
  {textures:{DiffuseTex:'Paint'}}, {textures:{...crystal.textures,Diffuse_Tex:'Other'}},
  {textures:{...crystal.textures,BaseTex:'Paint'}},
  {texture_roles:{basecolor:'Decoy'}},{texture_classes:{DiffuseTex:'TextureCube'}},
  {texture_sources:[{slot:'DiffuseTex',preview_role:'basecolor',inferred:true}]},
  {colors:[...crystal.colors,...crystal.colors]}, {colors:[{name:'BaseColor',rgba:[200,200,200,1]}]},
  {material_error:'partial'},{preview_game_rel:'other'}, {mapping_error:'unproven'},
]) assert.deepEqual(previewPaintTint({...crystal,...other},hdr),hdr,JSON.stringify(other));
assert.deepEqual(hdr,[200,200,200,0]);
const {studioHighlights,galleryShade} = await import('../gui/viewport-gallery.js');
const hair = {
  surface:{shader_master:'M_Common_Hair',blend_mode:'BLEND_Masked'},
  textures:{BaseColor:'Red',Normal:'Surface',AnisotropyBrightness:'Streaks',SpecularShift:'Directions'},
  scalars:[{name:'SpecularLimit',value:.35}],
};
const skin={
  surface:{shader_master:'M_Common_Skin',blend_mode:'BLEND_Masked'},
  textures:{BaseColor:'Paint',Normal:'Relief',ORM:'Pack',SpecularTexture:'Sheen'},
  colors:[{name:'ExtraSpecularTint',rgba:[.31,.3,.28,1]}],scalars:[{name:'ExtraSpecularRoughness',value:.38}],
};
const sheen=info=>studioHighlights(info,galleryShade(info));
assert.deepEqual(sheen(hair),{hair:galleryShade(hair).hair});
assert.deepEqual(sheen(skin),{specular:galleryShade(skin).specular});
const coat={...skin,dyeable:true,surface:{...skin.surface,shader_master:'M_1050001_Body'}};
for (const id of ['1050004','1050005']) for (const folder of ['Material','Material/Lobby']) {
  const equip='Characters/1050/'+id+'/'+folder+'/MI_'+id+'_Equip_';
  const surface=folder==='Material'?coat.surface:{...skin.surface,shader_master:'M_Common_Body'};
  for (const slot of ['01','02']) {
    const info={...coat,surface,game_rel:equip+slot};
    assert.equal(sheen(info).specular.tintFromPaint,'colour','Dyed coat keeps the paint value as well as the hue');
    assert.equal(sheen({...info,dyeable:false}).specular.tintFromPaint,undefined);
    assert.equal(sheen({...info,surface:skin.surface}).specular.tintFromPaint,undefined);
  }
  assert.equal(sheen({...coat,surface,game_rel:equip+'03'}).specular.tintFromPaint,undefined);
}
assert.equal(sheen({...coat,game_rel:'Characters/1050/1050003/Materials/MI_1050003_Equip_01'}).specular.tintFromPaint,undefined);
assert.deepEqual(sheen({...hair, textures:{BaseColor:'Paint', Normal:'Relief'}}),null);
assert.deepEqual(sheen({...hair, textures:{...hair.textures,Anisotropy_Brightness:'Duplicate'}}),null);
assert.deepEqual(sheen({...hair, texture_classes:{AnisotropyBrightness:'TextureCube'}}),null);
assert.deepEqual(sheen({...skin, textures:{...skin.textures,SpecularTexture:'Paint'}}),null);
assert.deepEqual(sheen({...skin, textures:{...skin.textures,SpecularMap:'Other'}}),null);
assert.deepEqual(sheen({...skin, textures:{BaseColor:'Paint',Normal:'Relief',ORM:'Pack',Unknown:'Sheen_S'}}),null);
for (const flag of ['eye_preview','preview_hidden','mapping_error','material_error','material_warning']) {
  for(const info of [hair,skin]) assert.equal(sheen({...info,[flag]:true}),null,flag);
}
assert.equal(sheen({...skin,surface:{...skin.surface, blend_mode:'BLEND_Translucent'}}),null);
console.log('Studio lights, framing, crystal paint and selective highlights passed');
