// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import { Box3, Sphere, Vector2, Vector3 } from 'three';

const selectable = material => material?.visible && !material.userData.heldDuplicate;
const version = attribute => attribute?.version ?? attribute?.data?.version ?? 0;
const deformationAttributes = ['position', 'skinIndex', 'skinWeight', 'joints_1', 'weights_1', 'atelierSkinIndex1'];

function samePose(mesh, cached) {
  if (!cached || cached.geometry !== mesh.geometry || cached.skeleton !== mesh.skeleton) return false;
  const { attributes, morphAttributes, morphTargetsRelative } = mesh.geometry;
  const morph = morphAttributes.position || [];
  const influence = mesh.morphTargetInfluences || [];
  const { bones, boneInverses } = mesh.skeleton;
  if (cached.morphTargetsRelative !== morphTargetsRelative || cached.morphCount !== morph.length ||
      cached.influence.length !== influence.length || cached.bones.length !== bones.length) return false;
  for (let i = 0; i < cached.attributes.length; i++) {
    const [attribute, stamp] = cached.attributes[i];
    const source = i < deformationAttributes.length ? attributes[deformationAttributes[i]] : morph[i - deformationAttributes.length];
    if (attribute !== source || stamp !== version(source)) return false;
  }
  if (!mesh.bindMatrix.equals(cached.bind) || !mesh.bindMatrixInverse.equals(cached.inverse)) return false;
  return cached.influence.every((value, i) => value === influence[i]) &&
    cached.bones.every(([identity, world, inverse], i) => bones[i] === identity &&
      world.equals(bones[i].matrixWorld) && inverse.equals(boneInverses[i]));
}

// Renderer matrices stay authoritative. Cache a CPU copy only for exact picking of the current
// pose; click, UV inspection and colour sampling still get Three's real triangle/UV intersections.
export function createViewportPicking(raycaster, root) {
  const poses = new WeakMap(), vertex = new Vector3();
  const hits = [];
  function posed(mesh) {
    const previous = poses.get(mesh);
    if (samePose(mesh, previous)) return previous;
    const { attributes, morphAttributes, morphTargetsRelative } = mesh.geometry;
    const morph = morphAttributes.position || [];
    const count = attributes.position.count;
    const positions = previous?.positions.length === count * 3 ? previous.positions : new Float64Array(count * 3);
    const box = previous?.box.makeEmpty() || new Box3(), sphere = previous?.sphere || new Sphere();
    for (let i = 0; i < count; i++) {
      mesh.getVertexPosition(i, vertex).toArray(positions, i * 3);
      box.expandByPoint(vertex);
    }
    if (box.isEmpty()) sphere.makeEmpty();
    else {
      box.getCenter(sphere.center);
      let radiusSq = 0;
      for (let i = 0; i < count; i++) {
        vertex.fromArray(positions, i * 3);
        radiusSq = Math.max(radiusSq, sphere.center.distanceToSquared(vertex));
      }
      sphere.radius = Math.sqrt(radiusSq);
    }
    const cache = {
      geometry: mesh.geometry, skeleton: mesh.skeleton, positions, box, sphere,
      attributes: [...deformationAttributes.map(key => attributes[key]), ...morph].map(attr => [attr, version(attr)]),
      morphCount: morph.length, morphTargetsRelative, influence: [...(mesh.morphTargetInfluences || [])],
      bind: mesh.bindMatrix.clone(), inverse: mesh.bindMatrixInverse.clone(),
      bones: mesh.skeleton.bones.map((bone, i) => [bone, bone.matrixWorld.clone(), mesh.skeleton.boneInverses[i].clone()]),
      getVertexPosition: (index, target) => target.fromArray(positions, index * 3),
    };
    poses.set(mesh, cache);
    return cache;
  }
  function intersect(mesh) {
    if (!mesh.isSkinnedMesh || !mesh.skeleton || !mesh.geometry.attributes.position) {
      mesh.raycast(raycaster, hits);
      return;
    }
    // Only override during the synchronous raycast; no changes to the renderer's geometry,
    // frustum bounds or other consumers of skinned vertices.
    const cache = posed(mesh);
    const ownVertex = Object.hasOwn(mesh, 'getVertexPosition'), original = mesh.getVertexPosition;
    const box = mesh.boundingBox, sphere = mesh.boundingSphere;
    mesh.getVertexPosition = cache.getVertexPosition;
    mesh.boundingBox = cache.box; mesh.boundingSphere = cache.sphere;
    try { mesh.raycast(raycaster, hits); }
    finally {
      if (ownVertex) mesh.getVertexPosition = original;
      else delete mesh.getVertexPosition;
      mesh.boundingBox = box; mesh.boundingSphere = sphere;
    }
  }
  return function pick() {
    root.updateMatrixWorld(true);
    hits.length = 0;
    root.traverseVisible(mesh => {
      if (mesh.isMesh && mesh.layers.test(raycaster.layers) &&
          (Array.isArray(mesh.material) ? mesh.material.some(selectable) : selectable(mesh.material))) intersect(mesh);
    });
    hits.sort((a, b) => a.distance - b.distance);
    let result = null;
    for (const hit of hits) {
      const {material: materials} = hit.object;
      const material = Array.isArray(materials) ? materials[hit.face?.materialIndex || 0] : materials;
      if (selectable(material)) {
        result = {...hit, name: material.name, material};
        break;
      }
    }
    hits.length = 0; // Do not pin an old costume until the next pointer interaction.
    return result;
  };
}

// Resolve the exact registered triangle against the renderer's current pose and
// nearest visible triangle. Do not guess through transparent/cutout materials.
export function createSurfaceAnchorProbe(camera, raycaster, root, pick) {
  const vertex = new Vector3(), ndc = new Vector3(), pointer = new Vector2();
  return (anchor, target) => {
    if (!anchor) return false;
    const {object, geometry, material, vertices, weights, faceIndex} = anchor;
    if (object.geometry !== geometry || !material?.visible ||
        material.transparent || material.alphaTest || material.alphaMap) return false;
    root.updateMatrixWorld(true);
    object.updateWorldMatrix(true,false);
    camera.updateMatrixWorld();
    target.set(0,0,0);
    for (let i=0;i<3;i++) target.addScaledVector(object.getVertexPosition(vertices[i],vertex),weights[i]);
    target.applyMatrix4(object.matrixWorld);
    ndc.copy(target).project(camera);
    if (![ndc.x,ndc.y,ndc.z].every(value => Number.isFinite(value) && Math.abs(value) < 1)) return false;
    pointer.set(ndc.x,ndc.y);
    raycaster.setFromCamera(pointer,camera);
    const nearest = pick();
    return nearest?.object === object && nearest.material === material && nearest.faceIndex === faceIndex &&
      nearest.point.distanceToSquared(target) < 1e-10;
  };
}
