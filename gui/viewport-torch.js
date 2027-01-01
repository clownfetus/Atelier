// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';

const torchBody = /^Characters\/1017\/(1017\d{3})\/Meshes\/SK_1017_\1(?:_Lobby)?$/i;
const flameMesh = 'VFX/Meshes/Common/SM_Arm_4_001';
const crownAtlas = 'VFX/Textures/Common/Fire/T_Fire_10_003_FP_M';
// Summer costumes have a small flame. Jack of Hearts has its own hat effects.
const crownHeights = new Map([
  ['1017001', .28], ['1017101', .28], ['1017500', .28],
  ['1017501', .18], ['1017502', .12], ['1017800', .18],
]);
const flameMaps = {
  torchFlameNoise: 'VFX/Textures/Common/Old/Noises/T_Noise_6_021_M',
  torchFlameTrail: 'VFX/Textures/Common/Old/Trails/T_Trail_1_017_M',
  torchFlameMask: 'VFX/Textures/Common/Old/Masks/T_Mask_10_002_M',
};

// SM_Arm_4_001 components in 1017001_ShowBP, in native glTF axes and metres.
const flameMounts = [
  {bone: 'upperarm_l', offset: [.25382, 0, -.01334], angles: [129.639, -129.639, 90], scale: [1.3, 1, 1.3]},
  {bone: 'upperarm_r', offset: [-.26814, 0, 0], angles: [-127.038, -127.038, -90], scale: [1.3, 1, 1.3]},
  {bone: 'lowerarm_twist_03_r', offset: [-.17033, -.00229, .00357], angles: [-.01956, -.01968, -90], scale: [1.2, 1.2, 1.2]},
];

export async function loadTorchFlames(gameRel, rig, loadMesh, loadTexture, dispose) {
  const costume = torchBody.exec(gameRel)?.[1];
  const height = crownHeights.get(costume);
  if (!height) return;
  const flames = [loadCrownFlame(rig, loadTexture, height)];
  if (costume === '1017001' || costume === '1017101') flames.push(loadArmFlames(rig, loadMesh, loadTexture, dispose));
  await Promise.all(flames);
}

async function loadCrownFlame(rig, loadTexture, height) {
  const head = rig.nodes.get('head');
  if (!head) return;
  // The FireMesh emitter uses this flipbook. Cross two cards to keep the flame
  // visible as the viewer rotates around the standing costume.
  const atlas = await loadTexture(crownAtlas).catch(() => null);
  if (!atlas) return;
  atlas.flipY = false;
  atlas.needsUpdate = true;
  const material = new THREE.MeshStandardMaterial({
    color: 0x000000, opacity: 0, transparent: true, depthWrite: false,
    side: THREE.DoubleSide, forceSinglePass: true,
  });
  material.translucency = {kind: 'torchCrownFlame', maps: {torchCrownAtlas: crownAtlas}, uniforms: {}};
  material.translucentMaps = {torchCrownAtlas: atlas};
  const origin = new THREE.Vector3().setFromMatrixPosition(head.physical);
  origin.y += .15 + .34 * height;
  const mount = new THREE.Group();
  mount.name = 'Human Torch hair flame';
  mount.applyMatrix4(head.inverseExported.clone().multiply(new THREE.Matrix4().setPosition(origin)));
  const geometry = new THREE.PlaneGeometry(Math.min(.19, height), height);
  for (const turn of [0, Math.PI / 2]) {
    const card = new THREE.Mesh(geometry, material);
    card.rotation.y = turn;
    card.userData.previewEffect = true;
    card.raycast = () => {};
    mount.add(card);
  }
  head.node.add(mount);
}

async function loadArmFlames(rig, loadMesh, loadTexture, dispose) {
  const mounts = flameMounts.filter(({bone}) => rig.nodes.has(bone));
  if (!mounts.length) return;

  const inputs = Object.entries(flameMaps);
  const [mesh, ...images] = await Promise.allSettled([loadMesh(flameMesh), ...inputs.map(([, path]) => loadTexture(path))]);
  if (mesh.status !== 'fulfilled' || images.some(image => image.status !== 'fulfilled')) {
    if (mesh.status === 'fulfilled') dispose(mesh.value.scene);
    for (const image of images) if (image.status === 'fulfilled') image.value.dispose();
    console.warn('viewport: Human Torch’s arm flames could not load');
    return;
  }

  const material = new THREE.MeshStandardMaterial({
    color: 0x000000, roughness: 1, opacity: 0, transparent: true, depthWrite: false,
    side: THREE.DoubleSide, forceSinglePass: true,
  });
  material.translucency = {kind: 'torchArmFlame', maps: flameMaps, uniforms: {}};
  material.translucentMaps = Object.fromEntries(inputs.map(([name], index) => {
    const texture = images[index].value;
    texture.flipY = false;
    if (name !== 'torchFlameMask') texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
    texture.needsUpdate = true;
    return [name, texture];
  }));

  const shell = mesh.value.scene;
  const oldMaterials = new Set();
  shell.traverse(part => {
    if (!part.isMesh) return;
    for (const old of Array.isArray(part.material) ? part.material : [part.material]) oldMaterials.add(old);
    part.material = material;
    part.userData.previewEffect = true;
    part.raycast = () => {};
  });
  for (const old of oldMaterials) old.dispose();

  for (const {bone, offset, angles, scale} of mounts) {
    const joint = rig.nodes.get(bone);
    const side = shell.clone(true);
    const rotation = new THREE.Euler(...angles.map(THREE.MathUtils.degToRad), 'YZX');
    const authored = new THREE.Matrix4().compose(new THREE.Vector3(...offset),
      new THREE.Quaternion().setFromEuler(rotation), new THREE.Vector3(...scale));
    side.name = 'Human Torch arm flame';
    side.applyMatrix4(joint.inverseExported.clone().multiply(joint.physical).multiply(authored));
    joint.node.add(side);
  }
}
