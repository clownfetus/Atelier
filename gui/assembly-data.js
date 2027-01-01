// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Relationship identity is a package path, never a display label or basename.
export const assetKey = path => String(path || '').replaceAll('\\', '/').toLowerCase();

export function verifiedBinding(info) {
  if (!info?.game_rel || info.mapping_error) return false;
  return info.mapping_via === 'component' || (info.mapping_via === 'imports' && !info.material_set_override);
}

export function bindingNotice(info) {
  if (info?.mapping_via === 'ambiguous' && info.material_warning) return info.material_warning;
  if (info?.material_set_override) return 'This preview material was matched by name. Its link to the mesh is unverified.';
  if (info?.mapping_error) return info.mapping_error;
  if (info?.mapping_via === 'name') return 'Material matched by name. The mesh’s package reference could not be verified.';
  return 'The material reference for this surface is unavailable.';
}

export function boundTextures(info) {
  if (!verifiedBinding(info)) return [];
  // These records retain the exact parameter, package, custom-image URL and type.
  return (info.texture_sources || []).filter(source => source.game_rel && source.url && !source.inferred);
}

// A file can describe several surfaces. A Library handoff starts with one
// explicitly selected primitive and a cooked slot on that primitive's mesh.
export function libraryBinding(section, info, texture = null) {
  if (!section?.mesh_game_rel || !section.id || !section.material.visible || !verifiedBinding(info)
      || info.preview_game_rel || info.preview_hidden || info.shared_slots?.length
      || info.mesh_game_rel !== section.mesh_game_rel || !Number.isInteger(info.slot_index)
      || info.slot_index < 0 || !info.slot_name) return null;
  if (texture) {
    if (!texture.slot || texture.custom || texture.inferred) return null;
    const slots = boundTextures(info).filter(source => source.slot === texture.slot);
    if (slots.length !== 1 || slots[0].custom || slots[0].game_rel !== texture.game_rel) return null;
  }
  return {sectionId:section.id, mesh:section.mesh_game_rel, material:info.game_rel,
    slot:info.slot_name, slotIndex:info.slot_index, textureSlot:texture?.slot || null,
    gameRel:texture?.game_rel || info.game_rel, fileType:texture ? 'texture' : 'material'};
}

// A reviewed slot may be drawn by several independent groups.
export function reviewedSections(sections, data, target) {
  const matches = [];
  for (const section of sections) {
    if (section.mesh_game_rel !== target.mesh) continue;
    const info = data[section.name];
    if (info?.slot_name !== target.slot || info.slot_index !== target.slotIndex) continue;
    const source = target.textureSlot && boundTextures(info).find(item =>
      item.slot === target.textureSlot && item.game_rel === target.gameRel);
    if (target.textureSlot && !source) continue;
    const actual = libraryBinding(section, info, source || null);
    if (!actual || actual.material !== target.material || actual.gameRel !== target.gameRel ||
        actual.fileType !== target.fileType || actual.textureSlot !== (target.textureSlot ?? null)) continue;
    matches.push({section, source});
  }
  return matches;
}

export function reviewedBinding(sections, data, target) {
  const matches = reviewedSections(sections, data, target);
  return matches.length === 1 ? matches[0] : null;
}

export function relatedMaterials(data, path) {
  const key = assetKey(path);
  return Object.keys(data).filter(name => verifiedBinding(data[name]) && assetKey(data[name].game_rel) === key);
}

export function textureUsers(data, source) {
  const key = assetKey(source?.game_rel);
  if (!key) return [];
  return Object.keys(data).filter(name => boundTextures(data[name]).some(texture => assetKey(texture.game_rel) === key));
}

// A single material can appear in multiple primitives or multiple geometry groups.
// Keep the clicked group distinct even when all of them sample the same material.
export function modelSections(objects, metadata) {
  const sections = [];
  for (const [index, owner] of objects.entries()) {
    if (!owner.root.visible || owner.loaded === false) continue;
    owner.root.traverseVisible(mesh => {
      if (!mesh.isMesh || mesh.userData?.previewEffect) return;
      const geometry = mesh.geometry;
      const count = geometry.index?.count ?? geometry.attributes.position?.count ?? 0;
      const groups = Array.isArray(mesh.material) ? geometry.groups : [{start:0, count, materialIndex:0}];
      for (const [groupIndex, group] of groups.entries()) {
        const material = Array.isArray(mesh.material) ? mesh.material[group.materialIndex] : mesh.material;
        if (!material || material.userData?.heldDuplicate) continue;
        const start = Math.max(group.start, geometry.drawRange.start);
        const end = Math.min(group.start + group.count, geometry.drawRange.start + geometry.drawRange.count, count);
        if (end <= start) continue;
        sections.push({id:`${mesh.uuid}:${groupIndex}`, owner, object:mesh, material, name:material.name,
          mesh_game_rel:metadata[index]?.game_rel, groupIndex, start, end, triangles:Math.floor((end-start)/3),
          face:{materialIndex:group.materialIndex}, faceIndex:Math.floor(start/3)});
      }
    });
  }
  return sections;
}

export function isolatedMaterialSection(sections, name, info, hit = null) {
  // A texture source is evidence that this surface depends on authored UVs.
  if (info?.hidden || (!Object.values(info?.textures || {}).some(Boolean) && !boundTextures(info).length)) return null;
  const matches = sections.filter(section => section.name === name && libraryBinding(section, info) &&
    !section.material.userData?.heldDuplicate && Number.isInteger(section.start) && section.start >= 0 &&
    Number.isInteger(section.end) && section.end > section.start && !(section.start % 3) && !(section.end % 3));
  if (hit) {
    const picked = hitSection(matches, hit);
    return picked || null;
  }
  // No first-match guess when several model pieces share the material.
  return matches.length === 1 ? matches[0] : null;
}

export function hitSection(sections, hit) {
  if (!hit?.object || !Number.isInteger(hit.faceIndex) || hit.faceIndex < 0 ||
      !Number.isInteger(hit.face?.materialIndex) || hit.face.materialIndex < 0) return null;
  const matches = sections.filter(section => section.object === hit.object &&
    section.face.materialIndex === hit.face.materialIndex &&
    hit.faceIndex * 3 >= section.start && hit.faceIndex * 3 < section.end);
  return matches.length === 1 ? matches[0] : null;
}
