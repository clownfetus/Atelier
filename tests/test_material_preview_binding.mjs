import {test} from 'node:test';
import assert from 'node:assert/strict';
import {isolatedMaterialSection} from '../gui/assembly-data.js';
const mesh = 'Characters/Fixture/SK_Model';
const game_rel = 'Characters/Fixture/MI_Exact';
const info = {game_rel, mapping_via:'imports', mesh_game_rel:mesh, slot_index:1, slot_name:'Body',
  textures:{BaseColor:'Characters/Fixture/T_Body'}};
const object = {};
const section = {id:'one', name:'Exact', mesh_game_rel:mesh, material:{visible:true}, object,
  start:0, end:3, face:{materialIndex:0}, faceIndex:0};
const hit = {object, face:{materialIndex:0}, faceIndex:0};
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
