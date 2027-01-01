// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {isolatedMaterialSection, reviewedBinding, reviewedSections} from '../gui/assembly-data.js';
const mesh = 'Characters/Fixture/SK_Model';
const game_rel = 'Characters/Fixture/MI_Exact';
const info = {game_rel, mapping_via:'imports', mesh_game_rel:mesh, slot_index:1, slot_name:'Body',
  textures:{BaseColor:'Characters/Fixture/T_Body'}};
const object = {};
const section = {id:'one', name:'Exact', mesh_game_rel:mesh, material:{visible:true}, object,
  start:0, end:3, face:{materialIndex:0}, faceIndex:0};
const hit = {object, face:{materialIndex:0}, faceIndex:0};
test('an unpicked review cannot choose the first of two visible groups', () => {
  const target = {mesh, slot:'Body', slotIndex:1, material:game_rel, textureSlot:null, gameRel:game_rel, fileType:'material'};
  const extra = {...section, id:'two', object:{}};
  const resolve = (sections, edit={}) => reviewedBinding(sections, {Exact:info}, {...target, ...edit});
  assert.equal(resolve([section]).section, section);
  assert.equal(resolve([section, extra]), null);
  assert.deepEqual(reviewedSections([section, extra], {Exact:info}, target).map(x => x.section.id), ['one','two']);
  assert.equal(reviewedSections([section, extra], {Exact:info}, {...target,slotIndex:3}).length, 0);
  assert.equal(resolve([extra, section]), null);
  assert.equal(resolve([section, {...extra, material:{visible:false}}]).section, section);
  assert.equal(resolve([section], {slotIndex:2}), null);
  assert.equal(resolve([section], {material:game_rel.toLowerCase()}), null);
});
test('exact material section requires verified binding, an explicit texture and unique group or picked hit', () => {
  const target = data => isolatedMaterialSection([section], 'Exact', data);
  assert.equal(target(info), section);
  assert.equal(target({...info, mapping_via:'name'}), null);
  assert.equal(target({...info, shared_slots:[1,2]}), null);
  assert.equal(target({...info, mesh_game_rel:'wrong'}), null);
  assert.equal(target({...info, textures:{}}), null);
  assert.equal(target({...info, preview_game_rel:'other'}), null);
  const other = {...section, id:'two', object:{}};
  assert.equal(isolatedMaterialSection([section,other], 'Exact', info), null);
  assert.equal(isolatedMaterialSection([section,other], 'Exact', info, hit), section);
  assert.equal(isolatedMaterialSection([section,other], 'Exact', info, {...hit, object:{}}), null);
  // Reopening the same package or another form creates different mesh/group identities.
  const reopened = [{...section, id:'new-one', object:{}}, {...other, id:'new-two', object:{}}];
  assert.equal(isolatedMaterialSection(reopened, 'Exact', info, hit), null);
  assert.equal(isolatedMaterialSection(reopened, 'Exact', info), null);
});

test('a material pick cannot resolve an ambiguous hit, empty draw or inferred texture', () => {
  const other = {...section, id:'two'};
  assert.equal(isolatedMaterialSection([section,other], 'Exact', info, hit), null);
  for (const faceIndex of [null, NaN, 0.1, '0', -1]) {
    assert.equal(isolatedMaterialSection([section], 'Exact', info, {...hit, faceIndex}), null);
  }
  for (const invalid of [{visible:false}, {visible:true,userData:{heldDuplicate:true}}]) {
    assert.equal(isolatedMaterialSection([{...section,material:invalid}], 'Exact', info), null);
  }
  assert.equal(isolatedMaterialSection([{...section,end:0}], 'Exact', info), null);
  assert.equal(isolatedMaterialSection([section], 'Exact', {...info, hidden:true}), null);
  assert.equal(isolatedMaterialSection([section], 'Exact', {...info, textures:{},
    texture_sources:[{inferred:true,game_rel:'Elsewhere',url:'not-bound'}]}), null);
  const next = {...section, start:3, end:6, id:'group2'};
  assert.equal(isolatedMaterialSection([section,next], 'Exact', info, {...hit,faceIndex:1}), next);
});
