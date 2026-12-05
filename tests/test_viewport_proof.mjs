import {test} from 'node:test';
import assert from 'node:assert/strict';
import {materialProofRows} from '../gui/viewport-proof.js';

const tint = rgba => ({name:'Tint', rgba});
const scalar = value => ({name:'Opacity', value});

test('reports only paired known changes, including material drafts, HDR and alpha', () => {
  const base = {colors:[tint([1,2,3,1]), {name:'Other', rgba:[1,1,1,1]}], scalars:[scalar(0.75)]};
  const current = {colors:[tint([1,2,3,1]), {name:'Donor only', rgba:[1,0,0,1]}], scalars:[scalar(0.25)]};
  assert.deepEqual(materialProofRows(base, current, {Tint:[1,3,3,0.5]}), [
    {name:'Tint', before:'RGBA 1, 2, 3, 1', after:'RGBA 1, 3, 3, 0.5'},
    {name:'Opacity', before:'0.75', after:'0.25'},
  ]);
  assert.deepEqual(materialProofRows(base, base), []);
});

test('does not turn missing or nonfinite inputs into false comparisons', () => {
  assert.deepEqual(materialProofRows({colors:[tint([1,2,3,1])]}, {colors:[tint([1,2,3,NaN])]}), []);
  assert.deepEqual(materialProofRows({scalars:[scalar(0)]}, {scalars:[scalar(null)]}), []);
  assert.deepEqual(materialProofRows({}, {colors:[tint([1,2,3,1])]}), []);
});

test('preserves a meaningful difference when compact rounding would look identical', () => {
  const differences = materialProofRows({scalars:[scalar(0.1222201)]}, {scalars:[scalar(0.1222202)]});
  assert.equal(differences[0].before, '0.1222201');
  assert.equal(differences[0].after, '0.1222202');
});
