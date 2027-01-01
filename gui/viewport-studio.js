// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';

// Rotate the directional lights for this draw only. The hemisphere and world
// environment stay level. The next pass, tween or saved view gets the base rig.
export function createViewLights(lights, camera) {
  const rig = lights.filter(light => light?.isDirectionalLight)
    .map(light => ({light, position:new THREE.Vector3()}));
  const rotation = new THREE.Quaternion();
  return function withViewLights(amount, draw) {
    if (!amount) return draw();
    rotation.identity().slerp(camera.quaternion, amount);
    for (const {light, position} of rig) {
      position.copy(light.position);
      light.position.applyQuaternion(rotation);
    }
    try { return draw(); }
    finally {
      for (const {light, position} of rig) {
        light.position.copy(position);
        light.updateMatrixWorld();
      }
    }
  };
}

// A head joint may be an animation control far from the visible face. Use
// the posed surface already identified by Studio's eye preview instead.
export function portraitSubject(objects, data, pathFor) {
  const visible = objects.filter(o => o.kind === 'body' && o.root.visible);
  if (visible.length !== 1 || !visible[0].loaded) return null;
  const body = visible[0], path = pathFor(body);
  if (!path) return null;
  const eyes = Object.entries(data).filter(([,info]) =>
    info.mesh_game_rel === path && info.eye_preview && !info.eye_atlas &&
    !info.hidden && !info.preview_hidden && !info.material_error && !info.mapping_error);
  return eyes.length === 1 ? {root:body.root, name:eyes[0][0]} : null;
}

export function portraitBox(subject) {
  if (!subject) return null;
  const {root,name} = subject;
  root.parent?.updateWorldMatrix(true, false);
  root.updateMatrixWorld(true);
  const box = new THREE.Box3(), vertex = new THREE.Vector3();
  let valid = true;
  root.traverseVisible(mesh => {
    if (!valid || !mesh.isSkinnedMesh) return;
    const {geometry,material} = mesh;
    const count = geometry.attributes.position?.count ?? 0;
    const limit = geometry.index?.count ?? count;
    const {start, count:drawCount} = geometry.drawRange;
    const groups = Array.isArray(material) ? geometry.groups : [{start:0, count:limit}];
    const seen = new Set();
    for (const group of groups) {
      const layer = Array.isArray(material) ? material[group.materialIndex] : material;
      if (!layer?.visible || layer.name !== name) continue;
      const end = Math.min(limit, start + drawCount, group.start + group.count);
      for (let i = Math.max(start, group.start); i < end; i++) {
        const index = geometry.index ? geometry.index.getX(i) : i;
        if (seen.has(index)) continue;
        if (!Number.isInteger(index) || index < 0 || index >= count) { valid = false; return; }
        seen.add(index);
        mesh.getVertexPosition(index, vertex).applyMatrix4(mesh.matrixWorld);
        box.expandByPoint(vertex);
      }
    }
  });
  if (!valid || box.isEmpty()) return null;
  const size = box.getSize(vertex);
  const span = Math.max(size.x,size.y,size.z);
  if (!Number.isFinite(span) || span <= 0 || Math.min(size.x,size.y) <= 0) return null;
  const centre = box.getCenter(new THREE.Vector3());
  centre.y -= span * .055;
  return box.setFromCenterAndSize(centre, vertex.set(3.95,3.95,1).multiplyScalar(span));
}
