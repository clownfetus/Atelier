// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import { BufferAttribute, Matrix4, ShaderChunk, SkinnedMesh, Vector4 } from 'three';
import { recordUnweighted, unweightedCount } from './viewport-weights.js';

const normalizePrimary = SkinnedMesh.prototype.normalizeSkinWeights;
const applyPrimary = SkinnedMesh.prototype.applyBoneTransform;
const primary = new Vector4();
const secondary = new Vector4();

// GLTFLoader calls this before returning each mesh. Normalise both sets together
// while the original accessor values are still available, including integer weights.
SkinnedMesh.prototype.normalizeSkinWeights = function () {
  const geometry = this.geometry;
  const { skinWeight, joints_1: joints, weights_1: weights } = geometry.attributes;
  if (!joints || !weights) {
    recordUnweighted(skinWeight, unweightedCount(geometry.attributes));
    return normalizePrimary.call(this);
  }
  if (geometry.hasAttribute('atelierSkinIndex1')) return;

  const first = new BufferAttribute(new Float32Array(skinWeight.count * 4), 4);
  const second = new BufferAttribute(new Float32Array(skinWeight.count * 4), 4);
  const indices = new BufferAttribute(new Float32Array(skinWeight.count * 4), 4);
  let unweighted = 0;
  for (let i = 0; i < skinWeight.count; i++) {
    primary.fromBufferAttribute(skinWeight, i);
    secondary.fromBufferAttribute(weights, i);
    const sum = primary.manhattanLength() + secondary.manhattanLength();
    if (!(sum >= 0.01)) unweighted++;
    if (sum > 0) {
      primary.divideScalar(sum);
      secondary.divideScalar(sum);
    } else {
      primary.set(1, 0, 0, 0);
      secondary.set(0, 0, 0, 0);
    }
    first.setXYZW(i, primary.x, primary.y, primary.z, primary.w);
    second.setXYZW(i, secondary.x, secondary.y, secondary.z, secondary.w);
    // WebGL supplies x=0 when this attribute is absent. Shift the first index
    // so the shader can distinguish the optional set on a shared material.
    indices.setXYZW(i, joints.getX(i) + 1, joints.getY(i), joints.getZ(i), joints.getW(i));
  }
  recordUnweighted(first, unweighted);
  geometry.setAttribute('skinWeight', first);
  geometry.setAttribute('weights_1', second);
  geometry.setAttribute('atelierSkinIndex1', indices);
};

const bindVertex = new Vector4();
const posedVertex = new Vector4();
const boneVertex = new Vector4();
const boneMatrix = new Matrix4();

function addInfluences(vertex, indices, weights, skeleton) {
  for (let component = 0; component < 4; component++) {
    const weight = weights.getComponent(vertex, component);
    if (!weight) continue;
    const joint = indices.getComponent(vertex, component);
    boneMatrix.multiplyMatrices(skeleton.bones[joint].matrixWorld, skeleton.boneInverses[joint]);
    posedVertex.addScaledVector(boneVertex.copy(bindVertex).applyMatrix4(boneMatrix), weight);
  }
}

// Match the rendered pose for raycasts and animated bounding boxes.
SkinnedMesh.prototype.applyBoneTransform = function (index, target) {
  const { skinIndex, skinWeight, joints_1: joints, weights_1: weights, atelierSkinIndex1 } = this.geometry.attributes;
  if (!atelierSkinIndex1) return applyPrimary.call(this, index, target);
  bindVertex.set(target.x, target.y, target.z, target.isVector4 ? target.w : 1).applyMatrix4(this.bindMatrix);
  posedVertex.set(0, 0, 0, 0);
  addInfluences(index, skinIndex, skinWeight, this.skeleton);
  addInfluences(index, joints, weights, this.skeleton);
  posedVertex.w = bindVertex.w;
  posedVertex.applyMatrix4(this.bindMatrixInverse);
  if (target.isVector4) return target.copy(posedVertex);
  return target.set(posedVertex.x, posedVertex.y, posedVertex.z);
};

// Shared Three.js chunks also cover material swaps, normals, outlines and depth passes.
ShaderChunk.skinning_pars_vertex += `
#ifdef USE_SKINNING
  attribute vec4 atelierSkinIndex1;
  attribute vec4 weights_1;
#endif`;
ShaderChunk.skinbase_vertex += `
#ifdef USE_SKINNING
  mat4 atelierSkinMatrix1 = mat4(0.0);
  if (atelierSkinIndex1.x > 0.0) {
    if (weights_1.x > 0.0) atelierSkinMatrix1 += weights_1.x * getBoneMatrix(atelierSkinIndex1.x - 1.0);
    if (weights_1.y > 0.0) atelierSkinMatrix1 += weights_1.y * getBoneMatrix(atelierSkinIndex1.y);
    if (weights_1.z > 0.0) atelierSkinMatrix1 += weights_1.z * getBoneMatrix(atelierSkinIndex1.z);
    if (weights_1.w > 0.0) atelierSkinMatrix1 += weights_1.w * getBoneMatrix(atelierSkinIndex1.w);
  }
#endif`;
ShaderChunk.skinnormal_vertex = ShaderChunk.skinnormal_vertex.replace(
  'skinMatrix = bindMatrixInverse', 'skinMatrix += atelierSkinMatrix1;\n\tskinMatrix = bindMatrixInverse'
);
ShaderChunk.skinning_vertex = ShaderChunk.skinning_vertex.replace(
  'transformed = ( bindMatrixInverse', 'skinned += atelierSkinMatrix1 * skinVertex;\n\ttransformed = ( bindMatrixInverse'
);
