// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
import {pathToFileURL} from 'node:url';
registerHooks({resolve(name, context, nextResolve) {
  return name === 'three'
    ? {url:pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit:true}
    : nextResolve(name, context);
}});
const THREE = await import('three');
const {emittedSlot, prepareHairFit} = await import('../gui/mesh-fit-hair.js');
const path = 'Characters/1000/1000001/Meshes/SK_Example';
const project = 'Synthetic';
const cut = 'MI_Hair_01', strands = 'MI_Hair_02_0';
const rel = name => 'Characters/1000/1000002/Materials/' + name;
const texture = name => 'Characters/1000/1000002/Textures/' + name;
const role = {BaseColor:'basecolor', OpacityMask:'opacity', ShadowColorUV1:'ao', Emissive:'emissive',
  Normal:'normal', AnisotropyBrightness:'anisotropy', SpecularShift:'anisotropy_rotation'};
function binding(name, textures, masked = true, replace = {}) {
  const info = {hair_swap:true, slot_name:name, mesh_game_rel:path, game_rel:rel(name), textures, tex_ver:{},
    texture_roles:{}, texture_sources:[], texture_urls:{},
    colors:[{name:'RimColor', rgba:[20,0,0,1]}, {name:'BaseTint', rgba:[.25,.9,.5,0]}],
    surface:{shader_master:masked?'M_Test_Hair':'M_Test_Translucent',
      blend_mode:masked?'BLEND_Masked':'BLEND_TranslucentGreyTransmittance', mask_clip:.42, two_sided:true}};
  for (const [slot, file] of Object.entries(textures)) {
    const key = role[slot];
    info.tex_ver[file] = '7';
    if (key) info.texture_roles[key] = file;
    if (slot in replace) info.texture_urls[key] = replace[slot];
    info.texture_sources.push({slot,role:key,preview_role:key,game_rel:file,texture_class:'Texture2D',
      url:replace[slot] || '/api/texture_png?game_rel=' + encodeURIComponent(file) + '&v=7',custom:slot in replace});
  }
  return info;
}
const paint = {BaseColor:texture('Paint'), OpacityMask:texture('Mask')};
const maps = {...paint, ShadowColorUV1:texture('Colour'), AnisotropyBrightness:texture('Glints')};
const material = {name:'MI_Hair_02'};
const gltf = {parser:{json:{materials:[{name:'MI_Hair_02'}, {name:strands}]},
  associations:new Map([[material,{materials:1}]])}};
assert.equal(emittedSlot(gltf,material),strands,'use the referenced material index, even after a loader rename');
assert.equal(emittedSlot(gltf,{name:'MI_Hair_02_0.001'}),null);
gltf.parser.json.materials.push({name:strands});
assert.equal(emittedSlot(gltf,material),null,'never paint both an original face and an appended strand');

function check(materials, options={}) {
  const surfaces = new Map();
  for (const name of Object.keys(materials)) {
    const material = new THREE.MeshStandardMaterial({color:0x98adeb});
    material.userData.hasShadowUV = options.uv ?? true;
    surfaces.set(name, material);
  }
  const hits = [], released = [], controller = new AbortController();
  async function read(url,slot,context) {
    assert.equal(context.project,project);
    assert.equal(context.signal,controller.signal);
    const parsed = new URL(url,'https://localhost');
    assert.equal(parsed.origin,'https://localhost');
    assert.ok(!parsed.searchParams.has('original'));
    assert.equal(parsed.searchParams.get('max_dim'),'1024');
    hits.push({url,slot,parsed});
    if (slot === options.fail) throw Error('simulated read failure');
    if (slot === options.delay) await options.pending;
    const map = new THREE.Texture({width:4,height:8});
    map.addEventListener('dispose',()=>released.push(map.uuid));
    return map;
  }
  const ready = prepareHairFit({surfaces,materials,path,project,signal:controller.signal,read});
  return {surfaces,hits,released,controller,ready};
}
{
  const inputs = {[cut]:binding(cut,maps),[strands]:binding(strands,paint,false)};
  const copy = structuredClone(inputs);
  const f = check(inputs);
  const summary = await f.ready;
  assert.equal(summary.painted,2);
  assert.equal(summary.partial,0);
  assert.equal(summary.total,2);
  assert.equal(f.hits.length,4,'one request per unique map and role');
  assert.ok(f.hits.every(h=>h.parsed.searchParams.get('v')==='7'));
  const main = f.surfaces.get(cut), fine = f.surfaces.get(strands);
  assert.equal(main.map,fine.map);
  assert.equal(main.alphaMap,fine.alphaMap);
  assert.equal(main.alphaMap.colorSpace,THREE.NoColorSpace);
  assert.equal(main.map.colorSpace,THREE.SRGBColorSpace);
  assert.equal(main.map.flipY,false);
  assert.equal(main.aoMap.channel,1);
  assert.equal(main.aoMap,fine.aoMap,'same mesh, paint and mask can use the same UV1 shadow colour');
  assert.equal(main.alphaTest,.42);
  assert.equal(main.depthWrite,true);
  assert.equal(fine.transparent,true);
  assert.equal(fine.depthWrite,false);
  assert.equal(fine.opacity,1,'a zero fourth tint component is not opacity');
  assert.deepEqual(main.color.toArray(),[.25,.9,.5]);
  assert.match(main.customProgramCacheKey(),/hair-shadow-uv/);
  assert.ok(main.galleryHairMap);
  assert.deepEqual(inputs,copy);
  summary.dispose(); summary.dispose();
  assert.equal(f.released.length,4);
  assert.equal(new Set(f.released).size,4);
}
{
  const url = '/api/material_custom_texture/preview?game_rel=MI_Donor&slot=BaseColor&v=custom.png';
  const info = binding(strands,{...paint,Emissive:texture('Glow')},false,{BaseColor:url});
  info.colors = [{name:'EmissiveColor',rgba:[.1,.2,.3,.4]}];
  info.inherited_colors = [{name:'BaseTint',rgba:[0,.4,.5,1]}];
  const f = check({[cut]:binding(cut,maps),[strands]:info},{uv:false});
  const summary = await f.ready;
  const main = f.surfaces.get(cut), fine = f.surfaces.get(strands);
  assert.ok(f.hits.some(h=>h.url.startsWith(url+'&')));
  assert.notEqual(main.map,fine.map);
  assert.equal(fine.aoMap,null,'custom paint no longer shares the other layer’s shadow');
  assert.deepEqual(fine.color.toArray(),[0,.4,.5]);
  assert.deepEqual(fine.emissive.toArray(),[.1,.2,.3]);
  assert.match(main.customProgramCacheKey(),/hair-shadow-average/);
  summary.dispose();
}
for (const dyeOff of [true, false]) {
  const info = binding(cut,{...paint,DyeingTexture:texture('Regions')});
  Object.assign(info,{dyeable:true,dye_ver:'dye1',dye_off:dyeOff});
  const f = check({[cut]:info});
  const summary = await f.ready;
  const map = f.hits.find(h=>h.slot==='map').parsed;
  assert.equal(map.pathname,'/api/dye_texture');
  assert.equal(map.searchParams.get('game_rel'),info.game_rel);
  assert.equal(map.searchParams.get('v'),'dye1');
  assert.equal(map.searchParams.get('dye_off'),dyeOff?'1':null);
  assert.equal(summary.painted,1);
  summary.dispose();
}
for (const change of [
  info=>info.mesh_game_rel+='Other', info=>info.slot_name='MI_Hair_02',
  info=>info.material_error='unreadable', info=>info.hair_swap=false,
  info=>info.texture_sources[0].texture_class='TextureCube',
  info=>info.texture_sources.push({...info.texture_sources[0],slot:'Diffuse'}),
  info=>info.texture_urls.basecolor='https://outside.invalid/test',
  info=>info.texture_sources[0].custom=true,
  info=>info.texture_urls.opacity='/api/not_a_map',
]) {
  const info = binding(strands,paint,false);
  change(info);
  const f = check({[strands]:info});
  const summary = await f.ready;
  assert.equal(summary.painted,0);
  assert.equal(f.hits.length,0,'reject ambiguous or unexpected bindings before fetching');
  assert.notEqual(f.surfaces.get(strands).depthWrite,true);
  summary.dispose();
}
for (const fail of ['alphaMap','map','aoMap']) {
  const f = check({[cut]:binding(cut,maps)},{fail});
  const summary = await f.ready;
  assert.equal(summary.painted,fail==='aoMap'?1:0);
  if (fail === 'aoMap') assert.equal(summary.partial,1);
  else {
    assert.equal(f.surfaces.get(cut).depthWrite,false,'keep the face visible on missing coverage');
    assert.equal(f.surfaces.get(cut).map,null);
  }
  summary.dispose();
  assert.equal(f.released.length,f.hits.length-1);
}
for (const abort of [true,false]) {
  let resolve;
  const pending = new Promise(done=>resolve=done);
  const f = check({[strands]:binding(strands,paint,false)},{delay:'alphaMap',pending});
  let finished = false;
  f.ready.then(()=>finished=true,()=>finished=true);
  await new Promise(done=>setImmediate(done));
  assert.equal(finished,false,'mask must settle before approval');
  if (abort) f.controller.abort();
  resolve();
  if (abort) {
    await assert.rejects(f.ready,{name:'AbortError'});
    assert.equal(f.surfaces.get(strands).map,null);
  } else {
    const summary = await f.ready;
    assert.ok(f.surfaces.get(strands).alphaMap);
    summary.dispose();
  }
  assert.equal(f.released.length,2,'dispose every late texture exactly once');
}

{
  const {hairShadowSources,textureRoles} = await import('../gui/viewport-materials.js');
  const edge = binding(strands,paint,false), solid = binding(cut,maps);
  const anotherColour = {...edge, dyeable:true};
  const retainedFace = {...edge, hair_swap:false};
  const shadows = hairShadowSources({solid,edge,anotherColour,retainedFace});
  assert.equal(shadows.has('anotherColour'),false,'do not match dyed hair by its uncoloured source');
  assert.equal(shadows.has('retainedFace'),false,'do not paint retained target surfaces with donor shadow');
  assert.equal(shadows.get('edge').path,maps.ShadowColorUV1);
  const unknown = hairShadowSources({
    solid: {...solid, mesh_game_rel:undefined}, edge: {...edge, mesh_game_rel:undefined}
  });
  assert.equal(unknown.has('edge'),false,'unknown meshes cannot share a shadow just because both are missing');
  const other = binding(cut,maps);
  const wrong = '/api/material_custom_texture/preview?game_rel=MI_Other&slot=AOMap&v=sibling.png';
  other.texture_roles.ao = other.textures.AOMap = texture('Unrelated');
  other.texture_urls.ao = wrong;
  other.texture_sources.push({slot:'AOMap',role:'ao',game_rel:texture('Custom'),url:wrong,custom:true});
  const exact = hairShadowSources({other}).get('other');
  assert.notEqual(exact?.url,wrong,'an ordinary AO map cannot stand in for UV1 strand colour');
  const original = {slot_name:'MI_Hair_02',textures:{DiffuseTex:'Paint'},surface:edge.surface};
  assert.equal(textureRoles(original).basecolor,'Paint','the original hair has the same named role as the edited material');
  assert.equal(textureRoles({...original,slot_name:'MI_Shield'}).basecolor,undefined);
  assert.equal(textureRoles({...original,textures:{DiffuseTex:'Paint',BaseColor:'Inherited'}}).basecolor,'Paint');
  for (const reverse of [false,true]) {
    const local = binding(cut, maps);
    const url = '/api/material_custom_texture/preview?game_rel=MI_Test&slot=ShadowColorUV1&v=custom.png';
    local.texture_urls.ao = wrong;
    local.textures.AOMap = texture('Other');
    local.texture_roles.ao = local.textures.AOMap;
    const selected = local.texture_sources.find(row=>row.slot==='ShadowColorUV1');
    Object.assign(selected, {preview_role:null,custom:true,url});
    local.texture_sources.push({slot:'AOMap',role:'ao',preview_role:'ao',game_rel:texture('AO'),custom:true,url:wrong});
    if (reverse) local.texture_sources.reverse();
    assert.equal(hairShadowSources({local}).get('local').url,url);
    const f = check({[cut]:local});
    const summary = await f.ready;
    assert.ok(f.hits.some(h=>h.url.startsWith(url+'&')));
    assert.ok(!f.hits.some(h=>h.url.startsWith(wrong)));
    assert.equal(summary.partial,0);
    summary.dispose();
  }
}
