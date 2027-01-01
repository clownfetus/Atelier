# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run Thor's viewport clip binding on a small skeletal fixture without a browser."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node is unavailable')
class ThorCapePreviewTests(unittest.TestCase):
    def test_shared_standing_idle_holds_only_cape_joints_on_affected_costumes(self):
        script = r'''
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const threeURL = pathToFileURL(path.resolve('gui/vendor/three/three.module.min.js')).href;
registerHooks({resolve(specifier, context, nextResolve) {
  return nextResolve(specifier === 'three' ? threeURL : specifier, context);
}});
const THREE = await import('three');
const {createViewportAnimation} = await import('./gui/viewport-animation.js');

const standing = 'Characters/1039/1039001/Animations/HeroDetails/Lobby_Stand_Idle';
const otherClip = 'Characters/1039/1039001/Animations/HeroDetails/Lobby_Emote';
const identity = [0, 0, 0, 1];
const tilted = [0, Math.SQRT1_2, 0, Math.SQRT1_2];

function bone(parent, name, y = 0) {
  const node = new THREE.Bone();
  node.name = name;
  node.position.y = y;
  parent.add(node);
  return node;
}

function track(node, start, end, rotation = identity) {
  return {bone: node.name, times: [0, 1], positions: [...start, ...end],
    rotations: [...identity, ...rotation]};
}

async function check(skin, suffix, clip, keepDrape) {
  const poseSelect = {value: '', selectedOptions: [], replaceChildren() {}, addEventListener() {}};
  const playButton = {setAttribute() {}, addEventListener() {}};
  const elements = {'viewport-animation': poseSelect, 'viewport-play': playButton};
  globalThis.document = {getElementById: id => elements[id]};
  globalThis.Option = class {
    constructor(label, value) { Object.assign(this, {label, value}); }
  };

  const root = new THREE.Group();
  const spine = bone(root, 'spine_05');
  const capeRoot = bone(spine, 'Cope_00_m');
  const cape = bone(capeRoot, 'Cope_01_m', -1);
  const fringe = bone(cape, 'Cope_tip_01_m');
  const hammer = bone(spine, 'Weapon_Hammer');
  const tracks = [
    track(spine, [0, 0, 0], [0, 0, 2]),
    track(capeRoot, [0, 0, 0], [0, 0, 0]),
    track(cape, [0, -1, 0], [1, -1, 0], tilted),
    track(fringe, [0, 0, 0], [0, 1, 0]),
    track(hammer, [0, 0, 0], [2, 0, 0]),
  ];
  let adjustments = 0;
  const mesh = 'Characters/1039/' + skin + '/Meshes/SK_1039_' + skin + suffix;
  const animation = createViewportAnimation({
    objects: () => [{root}],
    frame() {},
    notify(message) { assert.fail(message); },
    prepareStandingAdjustment() { return () => { ++adjustments; }; },
    fetch: async url => ({json: async () => url.startsWith('/api/idle_animations?')
      ? {ok: true, animations: [{label: 'Pose', game_rel: clip, is_idle: true, category: 'idle'}]}
      : {ok: true, version: 2, space: 'atelier-gltf-local', name: 'Pose', duration: 1, tracks}}),
  });

  await animation.discover(mesh);
  animation.seek(.5);
  assert.equal(cape.position.x, keepDrape ? 0 : .5, mesh + ' cape displacement');
  assert.equal(fringe.position.y, keepDrape ? 0 : .5, mesh + ' cape fringe displacement');
  assert.equal(cape.quaternion.equals(new THREE.Quaternion()), keepDrape, mesh + ' cape rotation');
  assert.equal(cape.getWorldPosition(new THREE.Vector3()).z, 1, 'cape follows animated torso');
  assert.equal(hammer.position.x, 1, 'hammer track still plays');
  assert.equal(adjustments, 2, 'existing standing adjustment also applies after seeking');
}

await check('1039501', '_Lobby', standing, true);
await check('1039506', '', standing, true);
await check('1039500', '_LikeBP', standing, true);
await check('1039501', '_Lobby', otherClip, false);
await check('1039303', '_Lobby', standing, false);
'''
        result = subprocess.run(
            [shutil.which('node'), '--input-type=module', '-e', script],
            cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)


if __name__ == "__main__":
    unittest.main()
