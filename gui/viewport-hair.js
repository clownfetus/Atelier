import {isHairSlot, previewTextureUrl, textureRoles} from './viewport-materials.js';

const hair = info => info.hair_swap || isHairSlot(info) ||
  (/^MI_\d+_Highpoly$/i.test(info.slot_name) && isHairSlot({game_rel:info.game_rel}));

// Showcase uses the original body. Re-read its own hair as one group so that
// strand shadows can only come from the same costume. Added slots have no
// counterpart on that body. Never put a donor surface on the stock mesh.
export function stockHairRows(data, byName, mesh) {
  const rows = Object.entries(data).filter(([,info])=>info.mesh_game_rel === mesh);
  if (!rows.some(([,info])=>info.hair_swap)) return null;
  const result = {data:{}, byName:{}};
  const unavailable = () => { throw new Error('Cannot verify the original hair on this model.'); };
  for (const [name,info] of rows) {
    if (!hair(info)) continue;
    if (info.hair_added) {
      if (!info.hair_swap || info.slot_index != null) unavailable();
      continue;
    }
    const path = info.hair_swap ? info.hair_stock_game_rel : info.game_rel;
    if (info.mapping_error || info.material_set_override || info.preview_game_rel ||
        info.mapping_via !== 'imports' || (Array.isArray(info.shared_slots) ? info.shared_slots.length : info.shared_slots) ||
        !Number.isSafeInteger(info.slot_index) || info.slot_index < 0 || !info.slot_name || !byName[name]?.length ||
        typeof path !== 'string' || !path.trim() ||
        rows.some(([other,row])=>other !== name && row.slot_index === info.slot_index)) unavailable();
    result.data[name] = {mesh_game_rel:mesh, slot_index:info.slot_index, slot_name:info.slot_name,
      game_rel:path, mapping_via:'imports', hair_swap:false};
    result.byName[name] = byName[name];
  }
  return result;
}

// A split can leave face triangles in the previous hair slot. Avoid putting
// the next colour edit there merely because the slot number still exists.
export function selectionAfterSwap(data, previous) {
  if (!previous) return null;
  const rows = Object.entries(data).filter(([,row])=>row.mesh_game_rel === previous.mesh_game_rel);
  const only = list => list.length === 1 ? list[0][0] : null;
  const same = rows.filter(([,row])=>Number.isSafeInteger(previous.slot_index)
    ? row.slot_index === previous.slot_index : row.slot_name === previous.slot_name);
  if (!hair(previous) || same.some(([,row])=>row.hair_swap)) return only(same);
  const changed = rows.filter(([,row])=>row.hair_swap && !row.mapping_error);
  const strands = changed.filter(([,row])=>row.hair_part === 'strands');
  return only(strands.length ? strands : changed.filter(([,row])=>row.hair_part !== 'outline'));
}

export function donorPaths(data, targets) {
  const shared = new Set(Object.values(data).filter(info=>info.hair_swap && info.game_rel).map(info=>info.game_rel));
  return [...new Set(targets.map(target=>target?.game_rel).filter(path=>shared.has(path)))];
}

// A shared image and a shared material have different editing consequences.
// A project substitution does not use the original image for that parameter.
export function hairColourScope(info, rows) {
  const others = rows.filter(row => row !== info && row.mesh_game_rel === info.mesh_game_rel && hair(row));
  if (info.game_rel && others.some(row=>row.game_rel === info.game_rel)) return 'material';
  const path = textureRoles(info).basecolor;
  const usesImage = row => path && !previewTextureUrl(row, 'basecolor', path) && textureRoles(row).basecolor === path;
  return usesImage(info) && others.some(usesImage) ? 'texture' : null;
}

export async function confirmHairEdit(paths, owner) {
  if (!paths.length) return true;
  return await window.AtelierDialog.confirm({title:'Change shared hair colours?',
    body:'Editing these materials also affects the donor costume and other swaps that use them. On some costumes this includes facial details.\n\n'+paths.join('\n'),
    confirmLabel:'Change shared colours', owner});
}
