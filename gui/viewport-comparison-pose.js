// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Both the native GLB and an Atelier replacement preview use the same local
// animation space. Check the complete bind before copying any evaluated pose.
// A second mixer at the scrub time would miss blends and socket adjustments.
export function bindComparisonPose(edited, original) {
  const source = edited?.rig?.nodes;
  const pairs = new Map();
  const mismatch = () => { throw Error('The original and edited rigs cannot show the same pose.'); };
  original.traverse(node => {
    if (!node.isBone) return;
    const joint = source?.get(node.name);
    if (!joint || pairs.has(joint.node)) mismatch();
    const {local} = joint;
    if ((node.parent.isBone ? node.parent.name : null) !==
        (joint.node.parent.isBone ? joint.node.parent.name : null) ||
        local.position.distanceToSquared(node.position) > 1e-8 ||
        local.scale.distanceToSquared(node.scale) > 1e-8 ||
        Math.abs(local.quaternion.dot(node.quaternion)) < .999999) mismatch();
    pairs.set(joint.node, node);
  });
  if (pairs.size !== (source?.size || 0)) mismatch();
  return () => {
    for (const [from, to] of pairs) {
      to.position.copy(from.position);
      to.quaternion.copy(from.quaternion);
      to.scale.copy(from.scale);
    }
  };
}
