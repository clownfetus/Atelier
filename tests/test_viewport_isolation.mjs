// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../gui/vendor/three/three.module.min.js';
import {modelSections} from '../gui/assembly-data.js';

async function fixture(t, skinned = false) {
  const isolationModule = await import('../gui/viewport-isolation.js').catch(error => {
    assert.fail('Model Studio has no render-only surface isolation: ' + error.code);
  });
  const scene = new THREE.Group(), root = new THREE.Group();
  scene.add(root);
  // An asymmetric texture tests the render-only filter's contract: it may
  // hide geometry but must not replace the material, its texture or its UVs.
  const rgba = new Uint8Array([255,10,20,255, 25,240,30,255, 45,60,240,255, 230,190,20,255]);
  const map = new THREE.DataTexture(rgba, 2, 2, THREE.RGBAFormat);
  const shared = new THREE.MeshBasicMaterial({map});
  shared.name = 'Two verified groups sharing one material';
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute([
    -2,0,0, -1,0,0, -1,1,0,
     0,0,0,  1,0,0,  1,1,0,
     1,0,0,  2,0,0,  2,1,0,
  ], 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute([
    0,0, .5,0, 0,.5, .5,.5, 1,.5, .5,1, 1,0, 1,1, .75,.75
  ], 2));
  geometry.addGroup(0, 3, 0); geometry.addGroup(3, 3, 0); geometry.addGroup(6, 3, 0);
  const target = skinned ? new THREE.SkinnedMesh(geometry, [shared]) : new THREE.Mesh(geometry, [shared]);
  if (skinned) {
    const parent = new THREE.Bone(), child = new THREE.Bone();
    child.position.x = .25;
    target.add(parent); parent.add(child);
    const indices = [], weights = [];
    for (let n = 0; n < 9; n++) {
      indices.push(0, 1, 0, 0);
      weights.push(1 - n/8, n/8, 0, 0);
    }
    geometry.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(indices, 4));
    geometry.setAttribute('skinWeight', new THREE.Float32BufferAttribute(weights, 4));
    target.updateMatrixWorld(true);
    target.bind(new THREE.Skeleton([parent, child]));
    child.rotation.z = .4;
    target.updateMatrixWorld(true);
    target.skeleton.update();
  }
  const neighbour = new THREE.Mesh(geometry, [shared]); neighbour.layers.enable(3);
  const hidden = new THREE.Mesh(geometry, shared); hidden.visible = false;
  root.add(target, neighbour, hidden);
  const owner = {root, loaded:true};
  const scope = {enabled:true, project:'Fixture', generation:4, form:'gameplay', meshes:[owner],
    metadata:[{game_rel:'Characters/Fixture/SK_Model'}]};
  const sections = modelSections(scope.meshes, scope.metadata);
  const current = sections.find(s => s.object === target && s.groupIndex === 1);
  assert.ok(current);
  let revisions = 0;
  const isolation = isolationModule.createViewportIsolation({
    root:() => scene, scope:() => scope, changed:() => { revisions++; },
  });
  t.after(() => isolation.clear());
  return {isolation, scene, root, scope, current, target, neighbour, geometry, hidden, shared, revisions:() => revisions};
}

test('isolation preserves a posed skinned draw group, vertex weights, UVs and live texture identity', async t => {
  const {isolation, current, target, geometry, shared, neighbour} = await fixture(t, true);
  const groups = geometry.groups, skeleton = target.skeleton, map = shared.map;
  const matrices = Array.from(skeleton.boneMatrices);
  const position = () => target.getVertexPosition(4, new THREE.Vector3()).toArray();
  const pose = position();
  assert.notDeepEqual(pose, new THREE.Vector3().fromBufferAttribute(geometry.attributes.position, 4).toArray());
  const attributes = {...geometry.attributes};
  function verify() {
    assert.strictEqual(target.geometry, geometry);
    assert.strictEqual(target.skeleton, skeleton);
    assert.deepEqual(Array.from(skeleton.boneMatrices), matrices);
    assert.deepEqual(position(), pose);
    assert.strictEqual(target.material[0].map, map);
    for (const [key, attr] of Object.entries(attributes)) assert.strictEqual(geometry.attributes[key], attr);
  }
  assert.equal(isolation.set(current), true);
  isolation.run(() => {
    assert.deepEqual(geometry.groups, [groups[1]]);
    assert.equal(neighbour.layers.mask, 0);
    verify();
  });
  assert.equal(isolation.clear(), true);
  assert.strictEqual(geometry.groups, groups);
  verify();
});

test('isolates one exact group only while rendering or picking, even when primitives share material and geometry', async t => {
  const {isolation, current, target, neighbour, geometry, hidden, shared, revisions} = await fixture(t);
  const groups = geometry.groups, material = target.material, mask = neighbour.layers.mask;
  const draft = {Tint:[.2,.3,.4,1]};
  const uv = geometry.attributes.uv, map = shared.map;
  const pixels = Array.from(map.image.data), coords = Array.from(uv.array);
  assert.equal(new Set([pixels[0], pixels[4], pixels[8], pixels[12]]).size, 4);
  assert.equal(isolation.set(current), true);
  assert.strictEqual(isolation.active(), current);
  assert.strictEqual(geometry.groups, groups);
  assert.equal(neighbour.layers.mask, mask);
  const result = isolation.run(() => {
    assert.deepEqual(geometry.groups, [groups[1]]);
    assert.equal(neighbour.layers.mask, 0);
    assert.equal(target.layers.mask, 1);
    assert.equal(hidden.visible, false);
    assert.strictEqual(target.material, material);
    assert.strictEqual(target.material[0], shared);
    assert.strictEqual(shared.map, map);
    assert.strictEqual(geometry.attributes.uv, uv);
    assert.deepEqual(Array.from(map.image.data), pixels);
    assert.deepEqual(Array.from(uv.array), coords);
    assert.equal(shared.visible, true);
    return draft;
  });
  assert.strictEqual(result, draft);
  assert.strictEqual(geometry.groups, groups);
  assert.equal(neighbour.layers.mask, mask);
  assert.equal(hidden.visible, false);
  assert.throws(() => isolation.run(() => {throw Error('fixture renderer error');}), /fixture renderer error/);
  assert.strictEqual(geometry.groups, groups);
  assert.equal(neighbour.layers.mask, mask);
  assert.equal(revisions(), 1);
  assert.equal(isolation.clear(), true);
  assert.equal(isolation.clear(), false);
  assert.equal(revisions(), 2);
});

test('rejects stale, hidden, ambiguous and unregistered previews without applying a mask', async t => {
  const {isolation, current, scope, root, target, geometry, neighbour, shared} = await fixture(t);
  const groups = geometry.groups, mask = neighbour.layers.mask;
  assert.equal(isolation.set({...current, mesh_game_rel:'Characters/Other/SK_Model'}), false);
  assert.equal(isolation.set({...current, start:0}), false);
  shared.visible = false;
  assert.equal(isolation.set(current), false);
  shared.visible = true;
  target.visible = false;
  assert.equal(isolation.set(current), false);
  target.visible = true;
  geometry.addGroup(3, 3, 0);
  assert.equal(isolation.set(current), false);
  geometry.groups.pop();
  for (const key of ['project', 'generation', 'form', 'enabled']) {
    assert.equal(isolation.set(current), true);
    const saved = scope[key];
    scope[key] = key === 'enabled' ? false : key === 'generation' ? saved + 1 : saved + '-other';
    isolation.run(() => {
      assert.strictEqual(geometry.groups, groups);
      assert.equal(neighbour.layers.mask, mask);
    });
    assert.equal(isolation.active(), null);
    scope[key] = saved;
  }
  assert.equal(isolation.set(current), true);
  root.remove(target);
  assert.equal(isolation.active(), null);
  assert.strictEqual(geometry.groups, groups);
});
