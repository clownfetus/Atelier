// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {buildAreaIndex, rasterAreaOwners, recolourAreas} from '../gui/viewport-area-mask.js';

const attr = (values, itemSize) => ({
  count: values.length, itemSize,
  getX:i=>values[i]?.[0], getY:i=>values[i]?.[1], getZ:i=>values[i]?.[2],
});
const square = (x, u) => ({
  position:[[x,0,0],[x+1,0,0],[x+1,1,0],[x,0,0],[x+1,1,0],[x,1,0]],
  uv:[[u,0],[u+.25,0],[u+.25,1],[u,0],[u+.25,1],[u,1]],
});
function meshOf(...quads) {
  return {geometry:{
    attributes: {position:attr(quads.flatMap(q=>q.position),3),uv:attr(quads.flatMap(q=>q.uv),2)},
    morphAttributes:{}, drawRange:{start:0,count:Infinity},
  }};
}
const base = () => new Uint8ClampedArray(Array.from({length:32},()=>[180,20,20,217]).flat());
const colourAt = (data,x,y) => Array.from(data.slice((y*8+x)*4,(y*8+x)*4+4));

test('two same-colour UV islands receive independent edits; unselected pixels and alpha are unchanged', () => {
  const mesh=meshOf(square(0,0),square(2,.5));
  const index=buildAreaIndex([{mesh,start:0,end:12}],0,false);
  const boots=index.find(mesh,0), belt=index.find(mesh,3);
  assert.equal(boots,index.find(mesh,1));  // duplicated GLB vertices on the internal seam
  assert.notEqual(boots,belt);
  const atlas=rasterAreaOwners(index,8,4);
  const input=base();
  const pixels=recolourAreas(input,atlas,new Map([[boots,[112,74,43]],[belt,[14,14,14]]]));
  assert.deepEqual(colourAt(pixels,1,2),[112,74,43,217]);
  assert.deepEqual(colourAt(pixels,5,2),[14,14,14,217]);
  assert.deepEqual(colourAt(pixels,3,2),[180,20,20,217]);
  assert.deepEqual(colourAt(input,1,2),[180,20,20,217]);
});

test('overlapping islands remain separate in 3D, but shared texture pixels are blocked', () => {
  const mesh=meshOf(square(0,0)), mirror=meshOf(square(2,0));
  const index=buildAreaIndex([{mesh,start:0,end:6},{mesh:mirror,start:0,end:6}],0,false);
  const one=index.find(mesh,0), two=index.find(mirror,0);
  assert.notEqual(one,two);
  const atlas=rasterAreaOwners(index,8,4);
  assert.equal(atlas.aliases.get(one),atlas.aliases.get(two));
  assert.equal(atlas.linked.get(one),2);
  assert.throws(()=>recolourAreas(base(),atlas,new Map([[one,[0,0,0]]])),/linked/i);
  const optedIn=recolourAreas(base(),atlas,new Map([[one,[0,0,0]]]),new Set([one]));
  assert.deepEqual(colourAt(optedIn,1,2),[0,0,0,217]);
});

test('unsupported UV tiles fail closed', () => {
  const mesh=meshOf(square(0,.9));
  assert.throws(()=>buildAreaIndex([{mesh,start:0,end:6}],0,false),/0–1/);
});

test('partially stacked islands leave their shared pixels untouched', () => {
  const mesh=meshOf(square(0,0),square(2,.125));
  const index=buildAreaIndex([{mesh,start:0,end:12}],0,false);
  const boots=index.find(mesh,0), belt=index.find(mesh,3);
  const atlas=rasterAreaOwners(index,8,4);
  const input=base();
  const pixels=recolourAreas(input,atlas,new Map([[boots,[112,74,43]],[belt,[14,14,14]]]));
  assert.deepEqual(colourAt(pixels,0,2),[112,74,43,217]);
  assert.deepEqual(colourAt(pixels,1,2),[180,20,20,217]);
  assert.deepEqual(colourAt(pixels,2,2),[14,14,14,217]);
});

