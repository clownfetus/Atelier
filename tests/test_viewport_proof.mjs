// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {materialProofRows, materialProofSnapshot} from '../gui/viewport-proof.js';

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

test('pins an independent snapshot of known saved values and rejects missing data', () => {
  const saved = {colors:[tint([0.1,0.2,0.3,1])], scalars:[scalar(0.75)]};
  const snapshot = materialProofSnapshot(saved);
  saved.colors[0].rgba[1] = 0.9;
  saved.scalars[0].value = 0.25;
  assert.deepEqual(materialProofRows(snapshot, saved), [
    {name:'Tint', before:'RGBA 0.1, 0.2, 0.3, 1', after:'RGBA 0.1, 0.9, 0.3, 1'},
    {name:'Opacity', before:'0.75', after:'0.25'},
  ]);
  assert.equal(materialProofSnapshot({colors:[tint(null), tint(1)],scalars:[scalar(null)]}), null);
});
