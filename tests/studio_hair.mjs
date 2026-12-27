import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
import {pathToFileURL} from 'node:url';
registerHooks({resolve(name, context, nextResolve) {
  return name === 'three'
    ? {url:pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit:true}
    : nextResolve(name, context);
}});
const {stockHairRows, donorPaths, selectionAfterSwap, confirmHairEdit, hairColourScope} = await import('../gui/viewport-hair.js');
const mesh = 'Characters/1000/1000001/Meshes/SK_Example';
const retained = {mesh_game_rel:mesh, slot_index:7, slot_name:'MI_Hair_02', mapping_via:'imports',
  game_rel:'Characters/1000/1000001/Materials/MI_Hair_02'};
const cut = {...retained, slot_index:10, slot_name:'MI_Hair_01', hair_swap:true, hair_part:'cut',
  game_rel:'Characters/1000/1000002/Materials/MI_Hair_01',hair_stock_game_rel:'Characters/1000/1000001/Materials/MI_Hair_01'};
const fringe = {...retained,slot_name:'MI_Hair_02_0',slot_index:null,hair_swap:true,hair_added:true,hair_part:'strands',
  game_rel:'Characters/1000/1000002/Materials/MI_Hair_02'};
const outfit = {...retained,slot_index:6,slot_name:'MI_Coat',game_rel:'Characters/1000/1000001/Materials/MI_Coat'};
const other = {...fringe,mesh_game_rel:'Another mesh'};
const data = {retained,cut,fringe,outfit,other};
const byName = {retained:[{}],cut:[{}],fringe:[{}],outfit:[{}],other:[{}]};
const before = structuredClone(data);
const stock = stockHairRows(data,byName,mesh);
assert.deepEqual(Object.keys(stock.data).sort(),['cut','retained']);
assert.equal(stock.data.cut.game_rel,cut.hair_stock_game_rel);
assert.equal(stock.data.cut.slot_index,10);
assert.equal(stock.data.cut.hair_swap,false);
assert.equal(stock.data.retained.game_rel,retained.game_rel);
assert.equal(stock.byName.cut,byName.cut);
assert.deepEqual(Object.keys(stock.byName).sort(),['cut','retained']);
assert.equal(stockHairRows({outfit,retained},byName,mesh),null);
assert.deepEqual(data,before);
for (const bad of [{hair_stock_game_rel:null},{slot_index:null},{shared_slots:true},{preview_game_rel:cut.game_rel},
    {material_set_override:true},{mapping_error:'stale'}]) {
  assert.throws(()=>stockHairRows({...data,cut:{...cut,...bad}},byName,mesh),/original hair/i);
}
assert.throws(()=>stockHairRows({...data,fringe:{...fringe,slot_index:7}},byName,mesh),/original hair/i);
assert.throws(()=>stockHairRows({...data,duplicate:cut},{...byName,duplicate:[{}]},mesh),/original hair/i);
assert.throws(()=>stockHairRows(data,{...byName,cut:[]},mesh),/original hair/i);
assert.equal(selectionAfterSwap(data,retained),'fringe','never restore the facial slot after splitting off strands');
assert.equal(selectionAfterSwap(data,outfit),'outfit');
assert.equal(selectionAfterSwap(data,cut),'cut');
assert.equal(selectionAfterSwap(data,fringe),'fringe');
assert.equal(selectionAfterSwap({retained,cut,other},retained),'cut');
assert.equal(selectionAfterSwap({retained,outfit},retained),null);
assert.equal(selectionAfterSwap({...data,another:{...fringe,slot_name:'MI_Hair_02_1'}},retained),null);
assert.deepEqual(donorPaths(data,[outfit,fringe,other]),[fringe.game_rel]);
assert.deepEqual(donorPaths(data,[{game_rel:cut.game_rel},outfit]),[cut.game_rel]);
assert.deepEqual(donorPaths(data,[retained,outfit]),[]);
const withMap = info => ({...info,texture_roles:{basecolor:'Fixture/T_Hair'}});
const dyed = withMap(fringe);
assert.equal(hairColourScope(dyed,[withMap(cut)]),'texture');
assert.equal(hairColourScope(dyed,[withMap({...cut,game_rel:fringe.game_rel})]),'material');
assert.equal(hairColourScope(dyed,[withMap({...cut,mesh_game_rel:'different'})]),null);
assert.equal(hairColourScope(dyed,[withMap({...cut,texture_urls:{basecolor:'/api/custom'}})]),null);
assert.equal(hairColourScope(dyed,[outfit,other,cut]),null);
assert.equal(hairColourScope(dyed,[dyed]),null);
const notices = [];
globalThis.window = {AtelierDialog:{confirm:async opts=>{ notices.push(opts); return false; }}};
assert.equal(await confirmHairEdit([cut.game_rel,fringe.game_rel]),false);
assert.match(notices[0].body,/donor costume/);
assert.match(notices[0].body,/other swaps/);
assert.ok(notices[0].body.includes(fringe.game_rel) && notices[0].body.includes(cut.game_rel));
assert.equal(await confirmHairEdit([]),true);
assert.equal(notices.length,1);

const THREE = await import('three');
const {createShowcaseDuo} = await import('../gui/viewport-showcase-compare.js');
class Stock {
  async loadAsync() {
    const scene = new THREE.Group();
    const surface = new THREE.MeshStandardMaterial();
    surface.name = cut.slot_name;
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(),surface));
    return {scene,parser:{associations:new Map([[surface,{materials:0}]]),
      json:{materials:[{name:cut.slot_name,extras:{atelier_slot_index:10}}]}}};
  }
}
for (const mode of ['failed','absent','wrong-slot','ready']) {
  const result = [], root = new THREE.Group();
  const right = new THREE.MeshStandardMaterial({color:0x035152});
  const duo = createShowcaseDuo({THREE,GLTFLoader:Stock,modelRoot:root,objects:()=>[],
    primaryMeshRel:()=>mesh,hasShadowUV:()=>false,notify:(label,kind)=>result.push([label,kind]),
    materials:()=>({data:{cut:mode==='wrong-slot'?{...cut,slot_name:'MI_Hair_19'}:cut}}),
    originalSurfaces:async()=>{
      if (mode === 'failed') throw Error('missing surface');
      return mode === 'absent' ? new Map() : new Map([[10,right]]);
    },
  });
  try {
    assert.equal(await duo.toggle(), mode === 'ready', mode+': '+JSON.stringify(result));
    if (mode !== 'ready') {
      assert.equal(root.children.length,0);
      assert.match(result.at(-1)[0], /original hair/i);
      assert.equal(result.at(-1)[1], 'warning');
    } else {
      const seen = [];
      root.traverse(node=>{ if (node.isMesh) seen.push(node.material.color.getHex()); });
      assert.deepEqual(seen,[0x035152]);
    }
  } finally {duo.clear();right.dispose();}
}

// A native GLB can label two cooked slots with the same imported material.
// The retained face and donor strands must use their own indexed surfaces.
const stockName = retained.slot_name;
const proof = {mesh, slot_index:10, slot_name:cut.slot_name, stock:retained.game_rel,
  donor:cut.game_rel, material_index:0, name:stockName};
const pair = {...cut, hair_part:'strands', hair_stock_game_rel:retained.game_rel, hair_stock_identity:proof};
const material = index => ({name:stockName, extras:{atelier_slot_index:index}});
async function compareSlots({row=pair, table=[material(10), material(7)], draws=[1,0], faceSurface=true, ok=false}={}) {
  const root = new THREE.Group(), messages = [];
  const face = new THREE.MeshStandardMaterial({color:0x7294bf});
  const streak = new THREE.MeshStandardMaterial({color:0xa73189});
  class IndexedStock {
    async loadAsync() {
      const scene = new THREE.Group(), associations = new Map();
      for (const index of draws) {
        const m = new THREE.MeshStandardMaterial();
        m.name = table[index].name;
        associations.set(m,{materials:index});
        scene.add(new THREE.Mesh(new THREE.BoxGeometry(),m));
      }
      return {scene,parser:{associations,json:{materials:table}}};
    }
  }
  const duo = createShowcaseDuo({THREE,GLTFLoader:IndexedStock,modelRoot:root,objects:()=>[],
    primaryMeshRel:()=>mesh,hasShadowUV:()=>false,notify:(label,kind)=>messages.push([label,kind]),
    materials:()=>({data:{retained,cut:row}}), originalSurfaces:async()=>new Map(faceSurface ? [[7,face],[10,streak]] : [[10,streak]])});
  try {
    assert.equal(await duo.toggle(),ok,JSON.stringify({row,table,draws,messages}));
    if (ok) {
      const seen = [];
      root.traverse(node=>{ if (node.isMesh) seen.push(node.material.color.getHex()); });
      assert.deepEqual(seen,draws.map(i=>i===0 ? 0xa73189 : 0x7294bf));
    } else {
      assert.equal(root.children.length,0);
      assert.match(messages.at(-1)[0],/original hair/i);
    }
  } finally {duo.clear();face.dispose();streak.dispose();}
}
await compareSlots({ok:true});
await compareSlots({draws:[1,0,0],ok:true});
await compareSlots({draws:[1]});
await compareSlots({draws:[0]});
await compareSlots({table:[material(10)],draws:[0]});
await compareSlots({faceSurface:false});
const otherFace = {...material(7),name:'MI_Different'};
await compareSlots({table:[material(10),otherFace]});
await compareSlots({table:[material(10),material(7),otherFace]});
await compareSlots({row:{...pair,hair_stock_identity:null}});
for (const change of [{mesh:mesh+'_Lobby'},{slot_index:7},{slot_name:stockName},
  {stock:cut.game_rel},{donor:retained.game_rel},{material_index:1},{name:cut.slot_name}]) {
  await compareSlots({row:{...pair,hair_stock_identity:{...proof,...change}}});
}
for (const change of [{mapping_error:'missing'},{mapping_via:'name'},{hair_added:true},
  {material_set_override:true},{shared_slots:[{}]},{preview_game_rel:retained.game_rel}]) {
  await compareSlots({row:{...pair,...change}});
}
for (const table of [[{name:stockName},material(7)],[material(7),material(10)],
  [material(10),material(10)],[material(10),{name:stockName}],
  [{...material(10),name:cut.slot_name},material(7)],[material(99),material(7)]]) {
  await compareSlots({table});
}
