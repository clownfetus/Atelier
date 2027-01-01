// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import { lookBinding, matchedLookBindings } from '../gui/viewport-look-bindings.js';

const info = {game_rel:'Hero/Materials/MI_Body',mesh_game_rel:'Hero/Meshes/SK_Body',
  slot_index:7,mapping_via:'imports',texture_sources:[
    {slot:'Diffuse',game_rel:'Hero/Textures/T_D',url:'/api/texture_png?game_rel=Hero/Textures/T_D'},
    {slot:'Inferred',game_rel:'Hero/Textures/Guess',url:'/api/texture_png?game_rel=Hero/Textures/Guess',inferred:true}],
  tex_ver:{'Hero/Textures/T_D':1}};
assert.equal(lookBinding({...info,mapping_via:'name'}),null);
assert.equal(lookBinding({...info,shared_slots:[8]}),null);
assert.equal(lookBinding({...info,preview_game_rel:'Hero/Materials/Unverified'}),null);
const row = (override={}) => ({name:'Body',visible:true,path:info.game_rel,binding:lookBinding({...info,...override})});
const state = row => ({geometry:'geometry',parts:[{mesh:info.mesh_game_rel,visible:true}],
  camera:{position:[0,0,3],target:[0,0,0],up:[0,1,0],aspect:1.4,zoom:1,view:'front'},
  pose:{clip:'Hero/Animation/Idle',time:2},materials:[row]});
const left=state(row()), right=state(row({tex_ver:{'Hero/Textures/T_D':2}}));
const same=matchedLookBindings(left,right);
assert.equal(same.matched,true);
assert.equal(same.rows[0].slot,7);
assert.equal(same.rows[0].changed,true);
assert.equal(matchedLookBindings(left,left).rows[0].changed,false);
const tinted = r => state({...row(), colors:[{name:'BaseTint',rgba:[r,0,0,1]}]});
assert.equal(matchedLookBindings(tinted(.1),tinted(.2)).rows[0].changed,true);
assert.equal(matchedLookBindings(tinted(.2),tinted(.2)).rows[0].changed,false);
assert.deepEqual(same.rows[0].maps,[{slot:'Diffuse',path:'Hero/Textures/T_D',changed:true}]);
assert.equal(matchedLookBindings(left,{...right,camera:{...right.camera,position:[0,0,4]}}).matched,false);
assert.equal(matchedLookBindings(left,{...right,pose:{...right.pose,time:2.1}}).matched,false);
assert.equal(matchedLookBindings(left,{...right,geometry:'other'}).matched,false);
assert.equal(matchedLookBindings(left,{...right,materials:[{...row(),binding:null}]}).matched,false);
assert.equal(matchedLookBindings(left,{...right,materials:[row(),row()]}).matched,false);
assert.equal(matchedLookBindings(left,{...right,materials:[{...row(),path:'Other/MI_Body'}]}).matched,false);
assert.equal(matchedLookBindings(left,{...right,materials:[row({mesh_game_rel:'Other/SK_Body'})]}).matched,false);
const elsewhere=state(row({texture_sources:[{slot:'Diffuse',game_rel:'Other/T_D',url:'/api/texture_png'}]}));
assert.deepEqual(matchedLookBindings(left,elsewhere).rows[0].maps,[]);
assert.match(matchedLookBindings(left,elsewhere).note,/Unmatched/);
