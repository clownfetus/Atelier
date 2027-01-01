// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';

const bodyPath = /^Characters\/1046\/1046302\/Meshes\/SK_1046_1046302(?:_Lobby)?$/i;
const starMesh = 'VFX/Meshes/Characters/1046/1046302/SM_1046302_Body_60_02';
const starTexture = 'VFX/Textures/Characters/1046/T_1046302_Star_60_01_D';
const helmetDisc = new THREE.Vector3(0, 1.795, .195);

export async function loadWarlockStar(gameRel, model, rig, loadMesh, loadTexture, dispose) {
  if (!bodyPath.test(gameRel)) return;
  const head = rig.nodes.get('head')?.node;
  if (!head) return;

  // Use the mesh and atlas from the game's HeadLight emitter. The offset is
  // the helmet disc in the shared gameplay and lobby meshes' reference pose.
  const [asset, atlas] = await Promise.allSettled([loadMesh(starMesh), loadTexture(starTexture)]);
  if (asset.status !== 'fulfilled' || atlas.status !== 'fulfilled') {
    if (asset.status === 'fulfilled') dispose(asset.value.scene);
    if (atlas.status === 'fulfilled') atlas.value.dispose();
    console.warn('viewport: Cosmic Warlock’s helmet star could not load');
    return;
  }

  const star = asset.value.scene, texture = atlas.value;
  texture.flipY = false;
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.needsUpdate = true;
  const material = new THREE.MeshStandardMaterial({
    map: texture, emissiveMap: texture, emissive: 0xaeeeff,
    emissiveIntensity: .85, color: 0x749ab3, roughness: 1, side: THREE.DoubleSide,
  });
  const previous = new Set();
  star.traverse(part => {
    if (!part.isMesh) return;
    for (const old of Array.isArray(part.material) ? part.material : [part.material]) previous.add(old);
    part.material = material;
    part.userData.previewEffect = true;
    part.raycast = () => {};
  });
  for (const old of previous) old.dispose();
  head.updateWorldMatrix(true, false);
  const world = model.matrixWorld.clone().multiply(new THREE.Matrix4().setPosition(helmetDisc));
  star.applyMatrix4(head.matrixWorld.clone().invert().multiply(world));
  star.name = 'Cosmic Warlock helmet star';
  head.add(star);
}

export function compileWarlockRing(shader, uniforms) {
  Object.assign(shader.uniforms, uniforms);
  // Project the accretion trail in reference space so it stays on the chest
  // through skeletal motion and is clipped by the costume's GalaxyMask.
  shader.vertexShader = 'varying vec3 vWarlockPosition; varying vec2 vWarlockUV;\n' + shader.vertexShader.replace(
    '#include <begin_vertex>', '#include <begin_vertex>\nvWarlockPosition = position;\nvWarlockUV = uv;');
  shader.fragmentShader = `
    varying vec3 vWarlockPosition;
    varying vec2 vWarlockUV;
    uniform sampler2D atelier_warlockMask, atelier_warlockTrail;
    uniform vec3 atelierWarlockDark, atelierWarlockBlue, atelierWarlockCyan;
    uniform vec3 atelierWarlockRing;
    uniform float atelierFxTime;
  ` + shader.fragmentShader.replace('#include <opaque_fragment>', `
    vec2 diskUV = (vWarlockPosition.xy - vec2(0., 1.52)) / vec2(atelierWarlockRing.x, atelierWarlockRing.x * .86);
    float front = smoothstep(.025, .065, vWarlockPosition.z);
    float mask = texture2D(atelier_warlockMask, vWarlockUV).r * front;
    float dist = length(diskUV);
    float angle = atan(diskUV.y, diskUV.x + .00001);
    float trailRadius = .76 + .14 * cos(angle + .6);
    float width = dist - trailRadius;
    float trail = texture2D(atelier_warlockTrail, vec2(angle / PI + atelierFxTime * atelierWarlockRing.y,
      clamp(.5 + width * 2.9, 0., 1.))).r;
    float mainRing = (1. - smoothstep(.045, .17, abs(width))) * mix(.63, 1., trail);
    float rim = (1. - smoothstep(.02, .10, abs(dist - .96 + .13 * cos(angle - .7))))
      * (.20 + .65 * smoothstep(-.7, 1., sin(angle + .5)));
    float shadow = 1. - smoothstep(.45, .78, dist);
    float scatter = (1. - smoothstep(.09, .29, abs(width))) * .25;
    outgoingLight = mix(outgoingLight, atelierWarlockDark, shadow * mask)
      + (atelierWarlockBlue * (scatter + rim) + atelierWarlockCyan * mainRing) * mask * atelierWarlockRing.z;
    #include <opaque_fragment>
  `);
}
