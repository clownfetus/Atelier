// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { pathToFileURL } from 'node:url';
registerHooks({ resolve(name, context, nextResolve) {
  return name === 'three'
    ? {url:pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit:true}
    : nextResolve(name, context);
}});
const {MeshStandardMaterial, MeshToonMaterial, Texture, RGFormat, NoColorSpace} = await import('three');
const {createSurfaceDetail, optionalSurfaceMaps} = await import('../gui/viewport-detail.js');

// A blue-less DirectX normal with opposite slopes. Both bytes must survive
// upload. No GPU or image decoder is needed to exercise the conversion.
globalThis.document = {createElement(tag) {
  assert.equal(tag, 'canvas');
  let image;
  return {getContext:()=>({
    drawImage(source) { image=source; },
    getImageData:()=>({data:image.pixels}),
  })};
}};
const editedColour = [188, 23, 0, 255], stockColour = [44, 201, 0, 255];
const makeTexture = (pixels=editedColour) => new Texture({width:1,height:1,pixels});
const coat = {
  game_rel:'Characters/Test/MI_Coat',
  surface:{shader_master:'M_Cloth',blend_mode:'BLEND_Opaque'},
  textures:{BaseColor:'Paint',Normal:'Grain',ORM:'Weave'},
  scalars:[{name:'NormalIntensity',value:.43},{name:'Metallic',value:0}],
};
const maps=info=>optionalSurfaceMaps(info).map(row=>row.role);
assert.deepEqual(maps(coat),['normal','orm']);
assert.deepEqual(optionalSurfaceMaps({...coat,texture_classes:{Normal:'TextureCube',ORM:'Texture2DArray'}},true),[]);
assert.deepEqual(maps({...coat,surface:{...coat.surface,shader_master:'M_Common_Body'}}),[]);
for(const bad of [
  {eye_preview:true}, {mapping_error:'unmapped'}, {material_warning:'substitute'},
  {surface:{...coat.surface,preview_omitted:true}},
  {surface:{...coat.surface,shader_master:'M_Common_Hair'}},
  {surface:{...coat.surface,blend_mode:'BLEND_Translucent'}}, {surface:{}},
  {textures:{Marker:'Paint_N',Palette:'Paint_ORM'}},
  {preview_hidden:true},
  {texture_classes:{Normal:'TextureCube',ORM:'Texture2DArray'}},
  {surface:{shader_master:'M_Common_RotateEyes',blend_mode:'BLEND_Masked'},
    textures:{...coat.textures,BaseColorIris:'Iris'}},
  {textures:{...coat.textures,'Base Color Eye':'Eye'}},
  {textures:{Normal:'Test'},texture_sources:[{slot:'Normal',custom:true}]},
  {textures:{RMA:'R',MRA:'M',MaskMap:'Masks',RoughnessMap:'Gloss',MetallicMap:'Gold'}},
  {textures:{Normal:'X',NormalMap:'Y',ORM:'B',ORMMap:'A'}},
  {textures:{Normal:'A',ORM:'A'}}, {textures:{BaseColor:'X',Normal:'X',Opacity:'A',ORM:'A'}},
]) assert.deepEqual(maps({...coat,...bad}),[],JSON.stringify(bad));

for (const ambiguous of ['MaskMap','MRAO','ARM']) {
  for (const textures of [{[ambiguous]:'Other', ORM:'Weave'},{ORM:'Weave',[ambiguous]:'Other'}]) {
    const material={...coat,textures};
    const editedInput={...material,texture_roles:{orm:Object.values(textures)[0]}};
    assert.deepEqual(optionalSurfaceMaps(material,true),[]);
    assert.deepEqual(optionalSurfaceMaps(editedInput),[]);
  }
}

const mesh = new MeshStandardMaterial({roughness:.82,metalness:.19});
mesh.normalScale.set(.3,-.71);
const other=mesh.clone();
const custom='/api/material_custom_texture/preview?game_rel=Characters%2FTest%2FMI_Coat&slot=Normal&v=paint';
const edited={...coat,texture_roles:{normal:'Grain'},texture_urls:{normal:custom}};
const seen=[];
const layer=()=>createSurfaceDetail({
  texture:async url=>{seen.push(url);return makeTexture(url.includes('original=1') ? stockColour : editedColour);},
  renderer:()=>null,
});
const live=layer(),stock=layer();
const display=mesh.clone(), originalDisplay=other.clone();
function pristine(m) {
  assert.deepEqual([m.normalMap,m.roughnessMap,m.metalnessMap,m.aoMap],[null,null,null,null]);
  assert.deepEqual(m.normalScale.toArray(),[.3,-.71]);
  assert.deepEqual([m.roughness,m.metalness],[.82,.19]);
}
const entries=[{info:edited,materials:[mesh]}], game=[{info:coat,materials:[other]}];
for (const stockFirst of [true,false]) {
  seen.length=0;
  if(stockFirst) await stock.load(game,true);
  const result=await live.load(entries,false);
  assert.equal(result.total,2);assert.equal(result.loaded,2);
  live.apply(mesh,display);
  if(!stockFirst) await stock.load(game,true);
  stock.apply(other,originalDisplay);
  assert.equal(seen.length,4);
  assert.ok(seen.includes(custom+'&max_dim=1024'));
  assert.ok(seen.some(url=>url.includes('game_rel=Grain')&&url.includes('original=1')));
  assert.ok(seen.every(url=>url.includes('max_dim=1024')));
  assert.deepEqual([...display.normalMap.image.data],editedColour.slice(0,2));
  assert.deepEqual([...originalDisplay.normalMap.image.data],stockColour.slice(0,2));
  assert.equal(display.normalMap.format,RGFormat);
  assert.equal(display.normalMap.colorSpace,NoColorSpace);
  assert.equal(display.normalMap.userData.surfaceDetail,true);
  assert.deepEqual(display.normalScale.toArray(),[.43,-.43]);
  assert.equal(display.metalness,0);
  assert.equal(display.roughness,1);
  assert.equal(display.roughnessMap,display.metalnessMap);
  assert.equal(display.roughnessMap,display.aoMap);
  const toon=new MeshToonMaterial();
  live.apply(mesh,toon);
  assert.equal(toon.normalMap,display.normalMap);
  assert.equal(toon.metalnessMap,undefined);
  pristine(mesh);pristine(other);
  const version=display.normalMap.version;
  live.restore();
  assert.ok(display.normalMap.version>version);
  assert.equal(originalDisplay.normalMap.version,version);
  let disposed=0;
  for(const tex of [display.normalMap,display.roughnessMap]) tex.addEventListener('dispose',()=>disposed++);
  live.clear();live.clear();live.restore();
  assert.equal(disposed,2);
  assert.ok(originalDisplay.normalMap);
  assert.equal(toon.normalMap,null);
  stock.clear();
  pristine(display);pristine(originalDisplay);
}

// The same image can be referenced under two different semantics by separate
// materials. Fetch each pair once, even when the same slot has many uses.
seen.length=0;
const tile={...coat,textures:{ORM:'Shared'}}, seam={...coat,textures:{Normal:'Shared'}};
await live.load([{info:tile,materials:[mesh]},{info:seam,materials:[other]},{info:seam,materials:[other.clone()]}]);
assert.equal(seen.length,2);assert.equal(seen[0],seen[1]);
live.apply(mesh,display);live.apply(other,originalDisplay);
assert.notEqual(display.roughnessMap,originalDisplay.normalMap);
live.clear();
const held=makeTexture();
mesh.normalMap=held;
mesh.aoMap=held;
await live.load(entries);
live.apply(mesh,display.copy(mesh));
assert.equal(display.normalMap,held);
assert.equal(display.aoMap,held);
live.clear();
assert.equal(display.aoMap,held);
assert.equal(display.normalMap,held);
mesh.normalMap=mesh.aoMap=null;
display.copy(mesh);

// Clear, switch forms and resolve replies in the wrong order.
let release,disposals=0;
const slow=createSurfaceDetail({texture:()=>new Promise(resolve=>{release=resolve;}),renderer:()=>null});
const pending=slow.load([{info:seam,materials:[mesh]}]);
const late=makeTexture();
late.addEventListener('dispose',()=>disposals++);
await Promise.resolve();
const resolvePrior=release;
slow.clear();
const current=slow.load([{info:tile,materials:[other]}]);
await Promise.resolve();
release(makeTexture());
assert.equal((await current).loaded,1);
resolvePrior(late);
assert.equal(await pending,null);
assert.equal(disposals,1);
slow.apply(mesh,display);pristine(display);
slow.apply(other,originalDisplay);assert.ok(originalDisplay.roughnessMap);
slow.clear();
const partial=createSurfaceDetail({texture:async url=>{
  if (url.includes('slot=Normal')) throw Error('unavailable');
  return makeTexture();
}, renderer:()=>null});
const progress=await partial.load(entries);
assert.deepEqual([progress.loaded,progress.total],[1,2]);
partial.apply(mesh,display);
assert.equal(display.normalMap,null);
assert.ok(display.roughnessMap);
partial.clear();
pristine(display);
