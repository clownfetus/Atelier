// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Persist only verified, primitive-level identity. No scene objects, camera,
// colours, preview recipes or selections belonging to another project.
import {hitSection, modelSections, verifiedBinding} from './assembly-data.js';

export function createStudioSelection(read, pick) {
  let hit = null, revision = 0;

  function snapshot(state, section) {
    if (!section) return null;
    const info = state.materials[section.name];
    if (!state.skin || !verifiedBinding(info) || info.preview_game_rel || info.preview_hidden ||
        !Number.isInteger(info.slot_index) || info.mesh_game_rel !== section.mesh_game_rel) return null;
    // UUIDs are regenerated on decode. Use the primitive's ordinal inside
    // this exact mesh (not a global section number) and verify its draw range.
    let index = 0, objectIndex;
    section.owner.root.traverse(node => {
      if (!node.isMesh || node.userData?.previewEffect) return;
      if (node === section.object) objectIndex = index;
      index++;
    });
    if (objectIndex == null) return null;
    return {project:state.project, skin_id:state.skin, material_set:state.chroma || '',
      form:state.form, mesh_game_rel:section.mesh_game_rel, game_rel:info.game_rel, slot_index:info.slot_index,
      slot_name:info.slot_name || '', group_index:section.groupIndex, object_index:objectIndex,
      object_name:section.object.name, start:section.start, end:section.end};
  }

  function sessionSelection() {
    const state = read();
    if (!state.active || !state.selected || !state.project) return null;
    const sections = modelSections(state.objects, state.metadata);
    const clicked = hitSection(sections, hit);
    const section = clicked?.name === state.selected ? clicked : sections.find(part => part.name === state.selected);
    return snapshot(state, section);
  }

  function selected(surface) {
    hit = surface; revision++;
    const detail = sessionSelection();
    if (detail) document.dispatchEvent(new CustomEvent('atelier:studio-selection', {detail}));
  }

  function checkpoint() {
    const ticket = revision;
    return () => ticket === revision;
  }

  async function restoreSelection(saved, current = () => true) {
    const previous = read(), ticket = revision;
    if (!current() || !saved || !previous.active || previous.project !== saved.project || previous.skin !== saved.skin_id) return false;
    try { await previous.loading; } catch { return false; }
    const state = read();
    if (!current() || ticket !== revision || previous.generation !== state.generation || !state.active || state.pending ||
        state.loading || state.project !== saved.project || state.skin !== saved.skin_id) return false;
    const candidates = modelSections(state.objects, state.metadata).filter(section =>
      section.mesh_game_rel === saved.mesh_game_rel && section.groupIndex === saved.group_index &&
      state.materials[section.name]?.slot_index === saved.slot_index);
    const matches = candidates.filter(section => {
      const live = snapshot(state, section);
      return live && Object.keys(live).every(key => live[key] === saved[key]);
    });
    if (matches.length !== 1) return false;
    pick(matches[0]);
    return true;
  }

  return {selected, sessionSelection, restoreSelection, checkpoint, clear() { hit = null; revision++; }};
}
