// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
import test from 'node:test';
import {pathToFileURL} from 'node:url';

registerHooks({
  resolve(name, context, next) {
    if (name === 'three' || name.startsWith('three/addons/')) {
      const file = name === 'three' ? 'three.module.min.js' : 'jsm/' + name.slice(13);
      return {url: pathToFileURL('./gui/vendor/three/' + file).href, shortCircuit: true};
    }
    return next(name, context);
  },
});
const THREE = await import('three');
const {attachmentRig, bindWeapon, updateWeapon} = await import('../gui/viewport-attachments.js');
const {createMeshQa} = await import('../gui/viewport-mesh-qa.js');
const {createShowcaseDuo} = await import('../gui/viewport-showcase-compare.js');

function bone(parent, name, x = 0, y = 0, z = 0) {
  const joint = new THREE.Bone();
  joint.name = name;
  joint.position.set(x,y,z);
  parent.add(joint);
  return joint;
}

function actor(kind, name) {
  const root = new THREE.Group();
  if (kind === 'body') {
    const elbow = bone(root, 'lowerarm_r'), hand = bone(elbow, 'hand_r', .3);
    bone(hand, 'weapon_r');
    bone(hand, 'middle_03_r', -.013, .008, -.018);
  } else {
    bone(bone(root, 'Root'), 'Align', .05, .1);
  }
  root.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial()));
  return {root, kind, name, rig: attachmentRig({scene: root})};
}
const bodyName = 'SK_1046_1046302', wandName = 'SK_WP_1046302_Wand_1046302';
const meshPath = o => 'Characters/1046/1046302/' + (o.kind === 'weapon' ? 'Weapons/Trident/' : '') + 'Meshes/' + o.name;

for (const mode of ['silhouette', 'side by side']) {
  test(mode + ' follows the evaluated blend and a paused seek without moving the source rig', async () => {
    const modelRoot = new THREE.Group();
    const body = actor('body', bodyName), wand = actor('weapon', wandName);
    const original = actor('body', bodyName), staff = actor('weapon', wandName);
    modelRoot.add(body.root, wand.root);
    const {node: elbow} = body.rig.nodes.get('lowerarm_r'), {node: hand} = body.rig.nodes.get('hand_r');
    const clip = (name, y) => new THREE.AnimationClip(name, 1, [
      new THREE.VectorKeyframeTrack(elbow.uuid + '.position', [0,1], [0,0,0, 0,y,0]),
      new THREE.QuaternionKeyframeTrack(hand.uuid + '.quaternion', [0,1], [0,0,0,1, 0,0,1,0]),
    ]);
    const mixer = new THREE.AnimationMixer(body.root);
    mixer.clipAction(clip('idle', 1)).play().setEffectiveWeight(.25);
    mixer.clipAction(clip('hover', 3)).play().setEffectiveWeight(.75);
    mixer.setTime(.4);
    wand.binding = bindWeapon(wand, body);
    updateWeapon(wand, wand.binding);
    const options = {
      THREE, modelRoot, objects: () => [wand,body], meshPath, primaryMeshRel: () => meshPath(body), materials: () => ({}),
      GLTFLoader: class {
        async loadAsync(url) { return {scene: url.includes(wandName) ? staff.root : original.root}; }
      },
    };
    const ghost = mode === 'silhouette';
    const view = ghost ? await createMeshQa(options) : createShowcaseDuo(options);
    assert.equal(await (ghost ? view.setGhost(true) : view.toggle()), true);
    function check(y) {
      assert.ok(Math.abs(elbow.position.y - y) < .00001);
      assert.equal(original.root.getObjectByName('lowerarm_r').position.y, elbow.position.y);
      assert.ok(original.root.getObjectByName('hand_r').quaternion.equals(hand.quaternion));
      if (!ghost) {
        const offset = body.root.position.x - original.root.parent.position.x;
        const shifted = staff.root.getWorldPosition(new THREE.Vector3());
        shifted.x += offset;
        assert.ok(shifted.distanceTo(wand.root.position) < .00001);
      }
    }
    check(1);
    mixer.setTime(.75);
    updateWeapon(wand, wand.binding);
    view.syncPose();
    check(1.875);
    if (ghost) view.clearAll(); else view.clear();
    assert.equal(body.root.position.x, 0);
    assert.equal(modelRoot.children.length, 2);
    mixer.setTime(.2);
    view.syncPose();
    assert.equal(original.root.getObjectByName('lowerarm_r').position.y, 1.875);
  });

  test(mode + ' refuses incompatible binds without leaving an offset or a rest-pose copy', async () => {
    const body = actor('body', bodyName), original = actor('body', bodyName);
    original.root.getObjectByName('hand_r').position.y = .12;
    const modelRoot = new THREE.Group();
    modelRoot.add(body.root);
    const options = {THREE, modelRoot, objects: () => [body], meshPath, primaryMeshRel: () => meshPath(body), materials: () => ({}),
      GLTFLoader: class { async loadAsync() { return {scene: original.root}; } }};
    const ghost = mode === 'silhouette';
    const view = ghost ? await createMeshQa(options) : createShowcaseDuo(options);
    assert.equal(await (ghost ? view.setGhost(true) : view.toggle()), false);
    assert.equal(body.root.position.x, 0);
    assert.equal(modelRoot.children.length, 1);
  });
}

test('Cosmic Warlock holds the shaft between his knuckles and finger pads in either form', () => {
  // Measured in weapon_r space at 1.575 s. The cylindrical shaft is parallel
  // to Align Y, 7.75 mm in front of Align, with a 13.7 mm radius.
  for (const suffix of ['', '_Lobby']) {
    const body = actor('body', bodyName + suffix), wand = actor('weapon', wandName);
    const binding = bindWeapon(wand, body);
    const hand = body.rig.nodes.get('hand_r').node;
    const finger = body.rig.nodes.get('middle_03_r').node;
    finger.rotation.y = THREE.MathUtils.degToRad(44.3);
    hand.rotation.set(.4, .2, -.7);
    function shaftAt(y) {
      updateWeapon(wand, binding);
      const relative = hand.matrixWorld.clone().invert().multiply(wand.root.matrixWorld).multiply(binding.grip.physical);
      const centre = new THREE.Vector3(0,0,.00775).applyMatrix4(relative);
      const axis = new THREE.Vector3(0,1,0).transformDirection(relative);
      return centre.addScaledVector(axis, (y - centre.y)/axis.y);
    }
    const index = shaftAt(.03), pinky = shaftAt(-.046);
    assert.ok(index.x > -.034 && index.x < -.01 && index.z > -.053 && index.z < -.025);
    assert.ok(pinky.x > 0 && pinky.x < .025 && pinky.z > -.049 && pinky.z < -.023);
    // Compensated glTF positions can overshoot in a blend even as the
    // physical finger bend advances steadily from 44 to 63 degrees.
    finger.position.set(-.034,.012,-.048);
    finger.rotation.y = THREE.MathUtils.degToRad(53);
    const halfway = shaftAt(0);
    assert.ok(halfway.z < -.043 && halfway.z > -.051);
    finger.position.set(.0007,.0034,-.037);
    finger.rotation.y = THREE.MathUtils.degToRad(63);
    const hover = shaftAt(0);
    assert.ok(hover.z > -.070 && hover.z < halfway.z);
    wand.name = 'SK_WP_1046001_Wand';
    updateWeapon(wand, bindWeapon(wand, body));
    assert.ok(wand.root.getObjectByName('Align').getWorldPosition(new THREE.Vector3())
      .distanceTo(hand.getWorldPosition(new THREE.Vector3())) < .00001);
  }
});
