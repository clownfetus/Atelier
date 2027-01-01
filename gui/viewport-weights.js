// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Three.js substitutes a full weight on the first joint for an empty vertex.
// Keep the original count with the loaded attribute without retaining the mesh.
const originalCounts = new WeakMap();

export function recordUnweighted(weights, count) {
  if (!originalCounts.has(weights)) originalCounts.set(weights, count);
}

export function unweightedCount({ skinWeight, joints_1, weights_1 }) {
  if (originalCounts.has(skinWeight)) return originalCounts.get(skinWeight);
  const secondary = joints_1 && weights_1;
  let count = 0;
  for (let i = 0; i < skinWeight.count; i++) {
    let sum = 0;
    for (let component = 0; component < 4; component++) {
      sum += Math.abs(skinWeight.getComponent(i, component));
      if (secondary) sum += Math.abs(secondary.getComponent(i, component));
    }
    if (!(sum >= 0.01)) count++;
  }
  return count;
}
