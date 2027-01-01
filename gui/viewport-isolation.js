// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Preview filter only. Model visibility, material values and the camera stay authoritative.
export function createViewportIsolation({root, scope, changed}) {
  let current = null, masking = false;

  function candidate(section, context) {
    if (!context.enabled || !section?.mesh_game_rel || !section?.triangles ||
        !section.material?.visible || section.material.userData?.heldDuplicate) return null;
    const scene = root(), object = section.object, owner = section.owner;
    const idx = context.meshes.indexOf(owner);
    if (!scene || !object?.isMesh || object.userData?.previewEffect || !object.layers.mask ||
        idx < 0 || !owner.loaded || context.metadata[idx]?.game_rel !== section.mesh_game_rel) return null;
    let underOwner = false, underScene = false;
    for (let node = object; node; node = node.parent) {
      if (!node.visible) return null;
      underOwner ||= node === owner.root;
      if (node === scene) { underScene = true; break; }
    }
    if (!underOwner || !underScene) return null;
    const geometry = object.geometry;
    const count = geometry.index?.count ?? geometry.attributes.position?.count ?? 0;
    const grouped = Array.isArray(object.material);
    const group = grouped ? geometry.groups[section.groupIndex] : null;
    if (grouped && !group || !grouped && section.groupIndex !== 0) return null;
    const materialIndex = group?.materialIndex ?? 0;
    if ((grouped ? object.material[materialIndex] : object.material) !== section.material ||
        materialIndex !== section.face?.materialIndex) return null;
    const start = Math.max(group?.start ?? 0, geometry.drawRange.start);
    const end = Math.min(group ? group.start + group.count : count, geometry.drawRange.start + geometry.drawRange.count, count);
    if (start !== section.start || end !== section.end || end <= start ||
        !Number.isInteger(start) || !Number.isInteger(end) || start % 3 || end % 3) return null;
    // Overlapping groups with the same slot make a hit's group ambiguous.
    if (group && geometry.groups.some(other => other !== group && other.materialIndex === materialIndex &&
        other.start < end && other.start + other.count > start)) return null;
    return {scene, geometry, group};
  }

  function clear() {
    if (!current) return false;
    current = null;
    changed?.();
    return true;
  }

  function active() {
    if (!current || masking) return current?.section ?? null;
    const context = scope();
    const target = candidate(current.section, context);
    if (!target || target.scene !== current.scene || target.geometry !== current.geometry ||
        target.group !== current.group || context.project !== current.project ||
        context.generation !== current.generation || context.form !== current.form) {
      clear();
    }
    return current?.section ?? null;
  }

  function set(section) {
    const context = scope(), target = candidate(section, context);
    if (!target) return false;
    const {scene, geometry, group} = target;
    const {project, generation, form} = context;
    current = {section, scene, geometry, group, project, generation, form};
    changed?.();
    return true;
  }

  function run(draw) {
    if (masking || !active()) return draw();
    const {section, scene, geometry, group} = current;
    const groups = geometry.groups, masks = [];
    masking = true;
    try {
      scene.traverseVisible(node => {
        if (node !== section.object && node.isMesh && node.layers.mask) {
          masks.push([node, node.layers.mask]);
          node.layers.mask = 0;  // Keep ancestors, attachments and shared materials intact.
        }
      });
      if (group) geometry.groups = [group];
      return draw();
    } finally {
      if (group) geometry.groups = groups;
      for (const [node, mask] of masks) node.layers.mask = mask;
      masking = false;
    }
  }

  return {active, clear, set, run, canSet:section => !!candidate(section, scope())};
}
