// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { clone as cloneSkeleton } from 'three/addons/utils/SkeletonUtils.js';

// AtelierNative's (CUE4Parse) SharpGLTF exporter swaps Y/Z but does not conjugate rotations.
// Its inverse binds cancel that discrepancy for resting vertices, so exported
// joint positions cannot be used as physical sockets. Reconstruct the physical
// reference in metres, then carry animated deformation through the exported bind.
// This is the same basis conversion used by AtelierNative animation's version 2 tracks.
export function attachmentRig(gltf) {
  const root=gltf.scene, nodes=new Map(), reference=new Map(), physical=new Map();
  root.updateMatrixWorld(true);
  const inverseRoot=root.matrixWorld.clone().invert();
  const asset=gltf.parser?.json?.asset;
  // Rebuilt project previews use the same binds, but carry Atelier's own generator name.
  const reflected=/SharpGLTF/i.test(asset?.generator || '') ||
    (asset?.generator === 'Atelier mesh.py' && asset.extras?.animationSpace === 'atelier-gltf-local');
  root.traverse(node=>{
    if (!node.isBone) return;
    const local=new THREE.Matrix4().compose(node.position,reflected?node.quaternion.clone().invert():node.quaternion,node.scale);
    const parent=node.parent?.isBone ? physical.get(node.parent) : inverseRoot.clone().multiply(node.parent?.matrixWorld || root.matrixWorld);
    const p=parent.clone().multiply(local), e=inverseRoot.clone().multiply(node.matrixWorld);
    physical.set(node,p); reference.set(node,e);
    if (!nodes.has(node.name)) nodes.set(node.name,{node,physical:p,exported:e,inverseExported:e.clone().invert(),inversePhysical:p.clone().invert(),
      local:{position:node.position.clone(),quaternion:node.quaternion.clone(),scale:node.scale.clone()}});
  });
  return {root,nodes,reflected};
}

export function pairedWeapon(weapon) {
  const root=cloneSkeleton(weapon.root);
  root.position.set(0,0,0);root.quaternion.identity();root.scale.set(1,1,1);
  root.traverse(node=>{const rest=weapon.rig.nodes.get(node.name)?.local;if(node.isBone && rest){node.position.copy(rest.position);node.quaternion.copy(rest.quaternion);node.scale.copy(rest.scale);}});
  return {name:weapon.name,root,rig:attachmentRig({scene:root,parser:{json:{asset:{generator:weapon.rig.reflected?'SharpGLTF':''}}}})};
}

const weaponLabel=/weapon|sword|gun|blade|hammer|bow|staff|dagger|shield|pistol|spear|axe|cannon|launcher|rifle|katana|trident|wand|pole|rod|baton|stick|nunchaku|scepter|sickle|claw/i;
const weaponBone=name=>!/^root$|^pelvis$|^weapon_[lr]$|^ik_/i.test(name) && weaponLabel.test(name);
const daredevilShortClub = /^SK_WP_1055\d{3}_ShortStick_([LR])(?:_Merged)?$/i;
const magnetoSword = /^SK_(?:WP_|Magneto_)?1037\d{3}_(?:Sword|Weapon)$/i;
const starLordGun = /^SK_WP_(?:1043_)?1043\d{3}_Gun(?:_[LR])?(?:_Lobby)?$/i;
const clubPreviewStretch = new THREE.Matrix4().makeScale(1.30, 1, 1);
const _physMat = new THREE.Matrix4(), _invMat = new THREE.Matrix4(), _alignMat = new THREE.Matrix4(), _worldMat = new THREE.Matrix4(), _localMat = new THREE.Matrix4();
const physicalWorldInto = (joint, out) => out.copy(joint.node.matrixWorld).multiply(joint.inverseExported).multiply(joint.physical);
export const physicalWorld = joint => physicalWorldInto(joint, new THREE.Matrix4());
const gunIndex = new THREE.Vector3(), gunRing = new THREE.Vector3(), gunUp = new THREE.Vector3();
const gunForward = new THREE.Vector3(), gunAcross = new THREE.Vector3(), gunHinge = new THREE.Vector3();
const gunPoint = new THREE.Vector3(), gunRotation = new THREE.Matrix4();

function starLordGrip(source, target, side) {
  const gun = source.nodes.get('Gun_Root_Jnt'), hinge = source.nodes.get('Grip_01_Jnt');
  const fingers = ['index_01', 'index_02', 'middle_01', 'middle_02', 'ring_01', 'ring_02']
    .map(name => target.nodes.get(name + '_' + side));
  return gun && hinge && fingers.every(Boolean) ? {gun, hinge, fingers} : null;
}

function fitStarLordGun(root, fit, matrix) {
  const point = (joint, vector) => vector.setFromMatrixPosition(physicalWorldInto(joint, _physMat));
  const [index, indexTip, middle, middleCurl, ring, ringCurl] = fit.fingers;
  point(index, gunIndex);
  point(ring, gunRing);
  gunUp.subVectors(gunIndex, gunRing);
  const width = gunUp.length();
  gunForward.copy(point(indexTip, gunPoint)).sub(gunIndex);
  if (width < 1e-5 || gunForward.lengthSq() < 1e-8) return false;
  gunForward.normalize();
  gunAcross.crossVectors(gunUp, gunForward);
  if (gunAcross.lengthSq() < 1e-8) return false;
  gunAcross.normalize();
  gunUp.crossVectors(gunForward, gunAcross);

  // Locate the hinge above the curled fingers and line the barrel up with
  // the trigger finger. Both positions follow the currently posed hand.
  point(middle, gunHinge).add(point(middleCurl, gunPoint)).add(gunRing).add(point(ringCurl, gunPoint));
  gunHinge.multiplyScalar(.25).addScaledVector(gunUp, width * .49).addScaledVector(gunForward, width * .08);
  root.updateMatrixWorld(true);
  gunRotation.extractRotation(physicalWorldInto(fit.gun, _physMat)).invert();
  matrix.makeBasis(gunAcross, gunUp, gunForward).multiply(gunRotation);
  gunHinge.sub(point(fit.hinge, gunPoint).applyMatrix4(matrix));
  matrix.setPosition(gunHinge).multiply(root.matrixWorld);
  return true;
}

const lokiStandingBodies = new Set([
  '1016001', '1016300', '1016301', '1016302', '1016500', '1016501', '1016503', '1016507', '1016800', '1016801',
]);
// Lady Loki's authored Idle_N grip, rotated about the same palm contact to clear
// the longer male sceptres and their coats. The translation is in metres.
const lokiStandingGrip = new THREE.Matrix4().set(
  -.21302844, -.14408895, .96636287, -.02873503,
  -.01595864, .98944688, .14401262, .15352812,
  -.97691520, .01525730, -.21308003, -.03374332,
   0, 0, 0, 1,
);

const ladyLokiBodies = new Set(['1016002', '1016502', '1016504']);
// The three Lady Loki gameplay bodies use the same socket-relative grip in
// their authored Idle_N. Their Lobby rigs park the staff away from the hand
// and cannot play the gameplay clip intact. Transfer just the verified grip.
const ladyLokiLobbyGrip = new THREE.Matrix4().set(
  -.18840674, -.57479741, .79631172, -.09508281,
  -.08315602, .81725723, .57024182, .12493821,
  -.97856426, .04121975, -.20177472, -.02974856,
   0, 0, 0, 1,
);

export function fitLokiStandingSceptre(rig, mesh, clip) {
  const match = /^characters\/1016\/(1016\d{3})\/meshes\/sk_1016_\1(_lobby)?$/i.exec(mesh || '');
  if (!match || !rig) return null;
  const [, skin, lobby] = match;
  const idle = lobby ? 'herodetails/lobby_stand_idle' : 'idle_n';
  const clipPath = clip?.toLowerCase();
  const legacyStanding = clipPath === 'characters/1016/1016001/animations/' + idle;
  const femaleLobby = lobby && ladyLokiBodies.has(skin) &&
    (legacyStanding || clipPath === `characters/1016/${skin}/animations/herodetails/hoveridle`);
  const gripPose = femaleLobby ? ladyLokiLobbyGrip
    : legacyStanding && lokiStandingBodies.has(skin) ? lokiStandingGrip : null;
  if (!gripPose) return null;

  const socket = rig.nodes.get('weapon_r');
  const staff = rig.nodes.get('Scepter_Root')?.node;
  const align = rig.nodes.get('Scepter_Align')?.node;
  const grip = rig.nodes.get('Scepter_hand_ik');
  if (!socket || !staff || !align || !grip || (femaleLobby && socket.node.parent?.name !== 'hand_r') ||
      staff.parent !== socket.node || align.parent !== staff || grip.node.parent !== align) return null;

  const target = new THREE.Matrix4(), inverseGrip = new THREE.Matrix4(), local = new THREE.Matrix4();
  return () => {
    grip.node.updateWorldMatrix(true, false);
    physicalWorldInto(socket, target).multiply(gripPose);
    physicalWorldInto(grip, inverseGrip).invert();
    local.copy(socket.node.matrixWorld).invert().multiply(target).multiply(inverseGrip).multiply(staff.matrixWorld);
    local.decompose(staff.position, staff.quaternion, staff.scale);
    staff.updateMatrixWorld(true);
  };
}

export function fitMagikStandingSword(rig, mesh, clip) {
  if (!/^Characters\/1029\/(1029\d{3})\/Meshes\/10290\/SK_10290_\1(?:_Lobby)?$/i.test(mesh || '') ||
      clip?.toLowerCase() !== 'characters/1029/1029001/animations/10290/idle_n' || !rig) return null;

  const socket = rig.nodes.get('weapon_r');
  const align = rig.nodes.get('Sword_Weapon_Align');
  const handle = rig.nodes.get('Sword_WeaponHandle');
  const parent = align?.node.parent;
  if (!socket || parent?.name !== 'Sword_Weapon_Root' || handle?.node.parent !== align.node) return null;

  // The Hero Details idle places this alignment bone directly on the palm socket.
  const target = new THREE.Matrix4(), local = new THREE.Matrix4();
  return () => {
    socket.node.updateWorldMatrix(true, false);
    parent.updateWorldMatrix(true, false);
    physicalWorldInto(socket, target);
    local.copy(parent.matrixWorld).invert().multiply(target).multiply(align.inversePhysical).multiply(align.exported);
    local.decompose(align.node.position, align.node.quaternion, align.node.scale);
    align.node.updateMatrixWorld(true);
  };
}

export function fitThorStandingHammer(rig, mesh, clip) {
  if (!/^Characters\/1039\/(1039\d{3})\/Meshes\/SK_1039_\1(?:_Lobby|_LikeBP)?$/i.test(mesh || '') ||
      !/^Characters\/1039\/1039\d{3}\/Animations\/HeroDetails\/Lobby_Stand_Idle$/i.test(clip || '') || !rig) return null;

  const socket = rig.nodes.get('weapon_r'), hammer = rig.nodes.get('Weapon_Root');
  const parent = hammer?.node.parent;
  if (!socket || !parent || !rig.nodes.get('Weapon_Align') || !rig.nodes.get('Weapon_Hammer')) return null;

  // The standing clip parks the embedded hammer by his feet. Seat its root
  // in the animated palm while keeping each costume's hammer joints and materials.
  const target = new THREE.Matrix4(), local = new THREE.Matrix4();
  return () => {
    socket.node.updateWorldMatrix(true, false);
    parent.updateWorldMatrix(true, false);
    physicalWorldInto(socket, target);
    local.copy(parent.matrixWorld).invert().multiply(target).multiply(hammer.inversePhysical).multiply(hammer.exported);
    local.decompose(hammer.node.position, hammer.node.quaternion, hammer.node.scale);
    hammer.node.updateMatrixWorld(true);
  };
}

export function fitMoonKnightStandingCrescents(rig, mesh, clip) {
  const costume = /^Characters\/1030\/(1030\d{3})\/Meshes\/SK_1030_\1(?:_Lobby)?$/i.exec(mesh || '');
  if (!costume || !rig || clip?.toLowerCase() !== 'characters/1030/1030001/animations/herodetails/lobby_stand_idle') return null;

  // The standing clip floats the darts outside the fists. Use the same
  // orientation and move the centre of each curved grip under the fingers.
  const gripDepth = {'1030302': .041, '1030800': .051}[costume[1]] ?? .024;
  const crescents = [];
  for (const [side, handGrip] of [['l', [.133, -.028, -.047]], ['r', [-.130, .023, .049]]]) {
    const hand = rig.nodes.get('hand_' + side);
    const dart = rig.nodes.get('Weapon_CrescentDarts_' + side.toUpperCase());
    if (!hand || dart?.node.parent?.name !== 'Weapon_' + side.toUpperCase() + '_Align') continue;
    crescents.push({hand, dart, handGrip: new THREE.Vector3(...handGrip)});
  }
  if (!crescents.length) return null;

  const target = new THREE.Matrix4(), local = new THREE.Matrix4(), grip = new THREE.Vector3(), point = new THREE.Vector3();
  return () => {
    rig.root.updateMatrixWorld(true);
    for (const {hand, dart, handGrip} of crescents) {
      physicalWorldInto(hand, local);
      grip.copy(handGrip).applyMatrix4(local);
      physicalWorldInto(dart, target);
      grip.sub(point.set(0, 0, gripDepth).applyMatrix4(target));
      target.setPosition(point.setFromMatrixPosition(target).add(grip));
      local.copy(dart.node.parent.matrixWorld).invert().multiply(target).multiply(dart.inversePhysical).multiply(dart.exported);
      local.decompose(dart.node.position, dart.node.quaternion, dart.node.scale);
      dart.node.updateMatrixWorld(true);
    }
  };
}

export function showDaredevilShortClub(root, gameRel, rig) {
  const match = /^Characters\/1055\/(1055\d{3})\/Weapons\/ShortStick_([LR])\/Meshes\/SK_WP_\1_ShortStick_\2(?:_Merged)?$/i.exec(gameRel);
  if (!match) return;
  const grip = rig.nodes.get('ShortStick_' + match[2].toUpperCase());
  const stretched = new Set();
  // The extendable rig shares some material slots between both shafts.
  // Keep the triangles weighted to the held shaft's A bones.
  root.traverse(mesh => {
    if (!mesh.isSkinnedMesh) return;
    const { geometry, skeleton } = mesh;
    const indices = geometry.getIndex();
    const joints = geometry.getAttribute('skinIndex');
    const weights = geometry.getAttribute('skinWeight');
    const heldBones = skeleton.bones.map(bone => /^ShortStick_A[12]_[LR]$/i.test(bone.name));
    if (!indices || !joints || !weights || !heldBones.some(Boolean)) return;
    const effectShell = /^(?:MI_Hide|MI_1055_Object_30_001)$/i.test(mesh.material.name);
    const heldVertex = new Uint8Array(joints.count);
    if (!effectShell) {
      for (let vertex = 0; vertex < joints.count; vertex++) {
        let influence = 0;
        for (let component = 0; component < 4; component++) {
          if (heldBones[joints.getComponent(vertex, component)]) influence += weights.getComponent(vertex, component);
        }
        heldVertex[vertex] = influence > .5;
      }
    }
    const kept = [];
    for (let i = 0; i < indices.count; i += 3) {
      const a = indices.getX(i), b = indices.getX(i + 1), c = indices.getX(i + 2);
      if (heldVertex[a] && heldVertex[b] && heldVertex[c]) kept.push(a, b, c);
    }
    if (kept.length !== indices.count) geometry.setIndex(kept);
    if (grip && kept.length && !stretched.has(geometry)) {
      // Give the held shaft the reach seen in the costume art. Scale along
      // the grip's axis so the centre and diameter under the fingers stay fixed.
      const meshFromGrip = mesh.matrixWorld.clone().invert().multiply(root.matrixWorld).multiply(grip.physical);
      geometry.applyMatrix4(meshFromGrip.clone().multiply(clubPreviewStretch).multiply(meshFromGrip.invert()));
      stretched.add(geometry);
    }
  });
}

const _clubAxis = new THREE.Vector3(), _clubPoint = new THREE.Vector3(), _clubCentre = new THREE.Vector3();
const _towardsThumb = new THREE.Vector3(), _acrossPalm = new THREE.Vector3();
const _clubRotation = new THREE.Quaternion(), clubShaft = new THREE.Vector3(1, 0, 0);
const clubFit = {l: [.49, -.038, -.30, -.18], r: [.52, -.148, -.04, .04]};

function placeShortClub(socket, fingers, side) {
  _invMat.copy(socket).invert();
  const point = (joint, out) => out.setFromMatrixPosition(physicalWorldInto(joint, _physMat)).applyMatrix4(_invMat);
  const across = point(fingers[0], _clubAxis).sub(point(fingers[1], _clubPoint));
  if (across.lengthSq() < 1e-8) return;
  // The middle and ring joints locate the curl. The physical grip sits between
  // the pads and the thumb, offset from the centres of those finger joints.
  _clubCentre.set(0, 0, 0);
  for (let i = 2; i < 6; i++) _clubCentre.add(point(fingers[i], _clubPoint));
  _clubCentre.multiplyScalar(.25);
  const width = across.length();
  across.divideScalar(width);
  const thumb = point(fingers[6], _towardsThumb).sub(_clubCentre);
  thumb.addScaledVector(across, -thumb.dot(across)).normalize();
  const palm = _acrossPalm.crossVectors(across, thumb);
  const [thumbShift, palmShift, thumbTilt, palmTilt] = clubFit[side];
  _clubCentre.addScaledVector(thumb, width * thumbShift).addScaledVector(palm, width * palmShift);
  across.addScaledVector(thumb, thumbTilt).addScaledVector(palm, palmTilt).normalize();
  _clubRotation.setFromUnitVectors(clubShaft, across);
  socket.multiply(_alignMat.makeRotationFromQuaternion(_clubRotation).setPosition(_clubCentre));
}

// Cosmic Warlock's shaft runs along Align Y, 7.75 mm ahead of that joint.
// In weapon_r space the two idles have different grip centres and angles.
// The last middle finger joint bends 44° from rest in Lobby_Stand_Idle
// and 62–66° in HoverIdle. Its angle interpolates cleanly through a blend,
// whereas compensated glTF joint translations overshoot between poses.
const wandCentre = new THREE.Matrix4().makeTranslation(0, 0, -.00775);
const wandUp = new THREE.Vector3(0, 1, 0), wandDirection = new THREE.Vector3();
const wandRotation = new THREE.Quaternion();
function placeWarlockWand(socket, finger) {
  const {lerp, radToDeg, smoothstep} = THREE.MathUtils;
  const curl = smoothstep(radToDeg(finger.local.quaternion.angleTo(finger.node.quaternion)), 45, 61);
  wandDirection.set(lerp(-.39, -.05, curl), 1, lerp(-.032, 0, curl)).normalize();
  wandRotation.setFromUnitVectors(wandUp, wandDirection);
  _alignMat.makeRotationFromQuaternion(wandRotation).setPosition(lerp(-.007, -.018, curl), 0, lerp(-.040, -.054, curl));
  socket.multiply(_alignMat).multiply(wandCentre);
}

export function weaponSide(name, hand='auto') {
  if(hand==='left')return 'l';
  if(hand==='right')return 'r';
  if(/^SK_WP_1022\d{3}_Shield(?:_Lobby)?$/i.test(name || ''))return 'l';
  return /(?:^|_)(?:l|left)(?:_|$)|(?:cannon|launcher|gun|pistol|rifle|sword|katana|axe|stick|nunchaku)L(?:_|$)/i.test(name || '')?'l':'r';
}

function restBounds(root) {
  root.updateWorldMatrix(true, true);
  const inverseRoot = root.matrixWorld.clone().invert();
  const bounds = new THREE.Box3();
  const part = new THREE.Box3(), local = new THREE.Matrix4();
  root.traverse(node => {
    if (!node.isMesh) return;
    if (!node.geometry.boundingBox) node.geometry.computeBoundingBox();
    bounds.union(part.copy(node.geometry.boundingBox).applyMatrix4(local.multiplyMatrices(inverseRoot, node.matrixWorld)));
  });
  return bounds;
}

export function bindWeapon(weapon, body, hand='auto') {
  const source=weapon.rig,target=body.rig;
  if (!source || !target) return null;
  if (weapon.attachment) {
    const socket = target.nodes.get(weapon.attachment.socket);
    const anchor = weapon.attachment.anchor;
    const grip = source.nodes.get(anchor)
      || [...source.nodes].find(([name]) => name.toLowerCase() === String(anchor).toLowerCase())?.[1];
    // A fixed body attachment never falls back to a hand if its rig is missing.
    if (!socket || !grip) return null;
    const gunFit = starLordGun.test(weapon.name) && starLordGrip(source, target, weapon.attachment.socket.at(-1));
    return {body,kind:'socket',side:null,socket,grip,inverseGrip:grip.inversePhysical,gunFit};
  }
  if (hand === 'auto' && magnetoSword.test(weapon.name) && source.nodes.has('WP_Sword') && target.nodes.has('WP_Ring')) {
    const costume = restBounds(body.root), blade = restBounds(weapon.root);
    if (!costume.isEmpty() && !blade.isEmpty()) {
      const centred = costume.getCenter(new THREE.Vector3()).sub(blade.getCenter(new THREE.Vector3()));
      // Leave space for the standing cape and keep the pommel clear of the floor.
      const offset = new THREE.Matrix4().makeTranslation(costume.min.x - blade.max.x - .22,
        Math.max(centred.y, costume.min.y - blade.min.y + .15), centred.z);
      return {body, kind:'floating', offset};
    }
  }
  const shared=[...source.nodes].filter(([name])=>weaponBone(name) && target.nodes.has(name));
  const side=weaponSide(weapon.name,hand);
  const alignment=[...source.nodes].find(([name])=>/^align(?:ment)?$/i.test(name))?.[1];
  // Ultron's cannon rigs are authored from the wrist, while weapon_l/r are
  // palm sockets. Moving a wrist rig to the palm leaves it below the hand.
  const wrist=alignment && [...source.nodes.keys()].some(name=>/^hand_[lr]_cannon/i.test(name));
  const socket=(wrist && target.nodes.get('hand_'+side)) || target.nodes.get('weapon_'+side);
  // Use the actual grip, which can be a child of the weapon root. Matching a
  // sword's origin to the hand would leave its handle offset by 20 cm on Magik.
  const club = daredevilShortClub.exec(weapon.name);
  const clubGrip = club && source.nodes.get('ShortStick_' + club[1].toUpperCase());
  // The Hood's ShowBP mounts each pistol component at its Root. Its child
  // Align carries the handed grip rotation and offset within that component.
  const hoodSide = /^SK_WP_1066\d{3}_Gun_([LR])$/i.exec(weapon.name)?.[1].toLowerCase();
  const pistolRoot = side === hoodSide && source.nodes.get('Root');
  const grip=clubGrip || pistolRoot || [...source.nodes].find(([name])=>/handle|grip/i.test(name))?.[1]
    || source.nodes.get('weapon_'+side)
    || alignment
    // A generic wrapper such as WP_Root is not the grip. Its first weapon
    // joint can carry the authored half-turn (Blade's WP_Sword, for example).
    || [...source.nodes].find(([name,joint])=>weaponBone(name) &&
      (!joint.node.parent?.isBone || !weaponBone(joint.node.parent.name)))?.[1]
    || shared[0]?.[1]
    || [...source.nodes.values()].find(joint=>!joint.node.parent?.isBone);
  if (hand==='auto' && shared.length) {
    const targetGrip=grip && target.nodes.get(grip.node.name);
    return {body,kind:'shared',side,socket:targetGrip?socket:null,targetGrip,grip,
      joints:shared.map(([name,joint])=>({source:joint,target:target.nodes.get(name)}))};
  }
  if (!socket) return null;
  let inverseGrip=grip?.inversePhysical || new THREE.Matrix4();
  // Rotate about the grip so the props stay seated in the palm. White Suit's
  // raised baton clears her hair. Blade's left blade faces forward and clears his coat.
  if (side==='r' && /^SK_WP_1033800_Stick_R_Anim$/i.test(weapon.name)) {
    inverseGrip=new THREE.Matrix4().makeRotationZ(.15).multiply(inverseGrip);
  } else if (side==='l' && /^SK_WP_1044\d{3}_Dagger1?$/i.test(weapon.name)) {
    inverseGrip=new THREE.Matrix4().makeRotationX(.78 - Math.PI).multiply(inverseGrip);
  }
  const fingers = clubGrip && ['index_02','pinky_02','middle_01','middle_03','ring_01','ring_03','thumb_03']
    .map(name => target.nodes.get(name + '_' + side));
  const wandFinger = side === 'r' && grip === alignment && alignment?.node.name === 'Align' &&
    weapon.name === 'SK_WP_1046302_Wand_1046302' && /^SK_1046_1046302(?:_Lobby)?$/.test(body.name) &&
    socket.node.parent?.name === 'hand_r' && target.nodes.get('middle_03_r');
  return {body,kind:'socket',side,socket,grip,inverseGrip,
    clubFingers: fingers?.every(Boolean) ? fingers : null, wandFinger};
}

export function updateWeapon(weapon, binding) {
  const root=weapon.root;
  if (!binding) return;
  binding.body.root.updateMatrixWorld(true);
  if (binding.kind !== 'shared') {
    // Shared-rig alignment changes the weapon's bones. A hand socket places
    // the whole reference rig, so clear that pose before moving its root.
    if (weapon.poseFromBody) {
      for (const joint of weapon.rig.nodes.values()) {
        joint.node.position.copy(joint.local.position);
        joint.node.quaternion.copy(joint.local.quaternion);
        joint.node.scale.copy(joint.local.scale);
      }
      weapon.poseFromBody=false;
    }
    const matrix = _worldMat;
    if (binding.kind === 'floating') {
      matrix.multiplyMatrices(binding.body.root.matrixWorld, binding.offset);
    } else if (!binding.gunFit || !fitStarLordGun(root, binding.gunFit, matrix)) {
      physicalWorldInto(binding.socket, matrix);
      if (binding.clubFingers) placeShortClub(matrix, binding.clubFingers, binding.side);
      if (binding.wandFinger) placeWarlockWand(matrix, binding.wandFinger);
      matrix.multiply(binding.inverseGrip);
    }
    if (root.parent) matrix.premultiply(_invMat.copy(root.parent.matrixWorld).invert());
    matrix.decompose(root.position,root.quaternion,root.scale); root.updateMatrixWorld(true);
    return;
  }
  weapon.poseFromBody=true;
  root.position.set(0,0,0);root.quaternion.identity();root.scale.set(1,1,1);root.updateMatrixWorld(true);
  if (binding.socket && binding.targetGrip) {
    physicalWorldInto(binding.socket, _alignMat);
    physicalWorldInto(binding.targetGrip, _invMat).invert();
    _alignMat.multiply(_invMat);
  } else {
    _alignMat.identity();
  }
  // Parents precede children in the source rig, so unmapped accessory children
  // retain their local rest offsets while matched joints follow the body.
  for (const pair of binding.joints) {
    const joint=pair.source.node;
    physicalWorldInto(pair.target, _physMat);
    _worldMat.copy(_alignMat).multiply(_physMat).multiply(pair.source.inversePhysical).multiply(pair.source.exported);
    _localMat.copy(joint.parent.matrixWorld).invert().multiply(_worldMat);
    _localMat.decompose(joint.position,joint.quaternion,joint.scale);joint.updateMatrixWorld(true);
  }
}

// Some body meshes contain a bind-pose copy of the held weapon. Replace only
// complete material sections whose vertices are weighted to that weapon's own
// articulated bones. Shared materials on skin/armour must stay visible.
export function embeddedWeaponMaterials(body, weapons) {
  const names=new Set(weapons.flatMap(weapon=>[...weapon.rig.nodes.keys()].filter(weaponBone).map(name=>name.toLowerCase())));
  const decisions=new Map();
  body.root.traverse(object=>{
    if(!object.isSkinnedMesh || !object.skeleton)return;
    const geometry=object.geometry,skin=geometry.getAttribute('skinIndex'),weights=geometry.getAttribute('skinWeight');
    if(!skin || !weights)return;
    const influences=[[skin,weights]];
    const secondarySkin=geometry.getAttribute('joints_1'),secondaryWeights=geometry.getAttribute('weights_1');
    if(secondarySkin && secondaryWeights)influences.push([secondarySkin,secondaryWeights]);
    const materials=Array.isArray(object.material)?object.material:[object.material];
    const groups=geometry.groups.length?geometry.groups:[{start:0,count:geometry.index?.count || skin.count,materialIndex:0}];
    for(const group of groups){
      const material=materials[group.materialIndex];if(!material)continue;
      const label=material.userData?.slotName || material.name;
      if(!weaponLabel.test(label))continue;
      let duplicate=group.count>0;
      for(let offset=group.start;duplicate && offset<group.start+group.count;offset++){
        const vertex=geometry.index?geometry.index.getX(offset):offset;let covered=0,total=0;
        for(const [indices,influenceWeights] of influences){
          for(let component=0;component<4;component++){
            const weight=influenceWeights.getComponent(vertex,component),index=indices.getComponent(vertex,component);
            total+=weight;if(names.has(object.skeleton.bones[index]?.name.toLowerCase()))covered+=weight;
          }
        }
        duplicate=total>.001 && covered/total>.999;
      }
      decisions.set(material,(decisions.get(material)??true)&&duplicate);
    }
  });
  return new Set([...decisions].filter(([,duplicate])=>duplicate).map(([material])=>material));
}
