// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';

const strangeBody = /^Characters\/1018\/(1018\d{3})\/Meshes\/SK_1018_\1(?:_Lobby)?$/i;
const wristRunes = 'VFX/Textures/Common/Others/T_Others_2_093_M';
const ringAxis = new THREE.Vector3(0, 0, 1);

export async function loadStrangeWristRings(gameRel, rig, loadTexture) {
  if (!strangeBody.test(gameRel)) return;
  const wrists = ['l', 'r'].map(side => [side, rig.nodes.get('hand_' + side), rig.nodes.get('lowerarm_' + side)]);
  if (wrists.some(([, hand, elbow]) => !hand || !elbow)) return;

  // Wrap the runic lettering from Doctor Strange's magic circle around the wrist.
  const texture = await loadTexture(wristRunes).catch(() => null);
  if (!texture) return;
  texture.flipY = false;
  texture.needsUpdate = true;
  const segments = 96;
  const band = new THREE.RingGeometry(.069, .144, segments);
  const uv = band.getAttribute('uv');
  for (let i = 0; i < uv.count; i++) {
    uv.setXY(i, (i % (segments + 1)) / segments, i > segments ? .685 : .36);
  }
  const lettering = new THREE.MeshBasicMaterial({
    color: 0xffc889, alphaMap: texture, alphaTest: .42, transparent: true,
    depthWrite: false, side: THREE.DoubleSide, toneMapped: false,
  });
  const trim = new THREE.MeshBasicMaterial({color: 0xecab61, side: THREE.DoubleSide, toneMapped: false});
  const outerTrim = new THREE.RingGeometry(.136, .139, segments);
  const innerTrim = new THREE.RingGeometry(.074, .076, segments);
  const ornament = (geometry, material) => {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.userData.previewEffect = true;
    mesh.raycast = () => {};
    return mesh;
  };

  for (const [side, hand, elbow] of wrists) {
    const anchor = new THREE.Group();
    anchor.name = side === 'l' ? 'Left wrist spell ring' : 'Right wrist spell ring';
    const centre = new THREE.Vector3().setFromMatrixPosition(hand.physical);
    const arm = centre.clone().sub(new THREE.Vector3().setFromMatrixPosition(elbow.physical)).normalize();
    const normal = arm.clone().add(new THREE.Vector3(0, 0, .35)).normalize();
    const orientation = new THREE.Quaternion().setFromUnitVectors(ringAxis, normal);
    const mount = new THREE.Matrix4().makeRotationFromQuaternion(orientation).setPosition(centre.addScaledVector(arm, -.014));
    anchor.applyMatrix4(hand.inverseExported.clone().multiply(mount));
    anchor.add(ornament(band, lettering), ornament(outerTrim, trim), ornament(innerTrim, trim));
    hand.node.add(anchor);
  }
}
