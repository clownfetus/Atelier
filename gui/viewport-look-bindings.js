// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Compare only independently verified cooked mesh/slot/material identities.
import {materialProofRows} from './viewport-proof.js';
import {assetKey, boundTextures, verifiedBinding} from './assembly-data.js';

export function lookBinding(info) {
  if (!verifiedBinding(info) || !info.mesh_game_rel || !Number.isSafeInteger(info.slot_index) || info.slot_index < 0 ||
      info.preview_game_rel || info.preview_hidden || info.hidden || info.shared_slots?.length) return null;
  const maps = boundTextures(info).map(source => ({slot:source.slot, path:source.game_rel,
    version:String(info.tex_ver?.[source.game_rel] ?? ''),
    custom:!!source.custom})).filter(row => row.slot);
  return {mesh:info.mesh_game_rel, slot:info.slot_index, maps};
}

const numberNear = (a,b) => Number.isFinite(a) && Number.isFinite(b) && Math.abs(a-b) <= 1e-5;
const vectorNear = (a,b) => a?.length === 3 && b?.length === 3 && a.every((value,i) => numberNear(value,b[i]));
function frameMatches(left,right) {
  const a = left.camera, b = right.camera;
  return left.geometry && left.geometry === right.geometry &&
    JSON.stringify(left.parts) === JSON.stringify(right.parts) &&
    left.pose && right.pose && left.pose.clip === right.pose.clip && numberNear(left.pose.time,right.pose.time) &&
    a && b && vectorNear(a.position,b.position) && vectorNear(a.target,b.target) && vectorNear(a.up,b.up) &&
    numberNear(a.aspect,b.aspect) && numberNear(a.zoom,b.zoom) && JSON.stringify(a.view) === JSON.stringify(b.view);
}

function byUnique(rows, keyOf) {
  const found = new Map();
  for (const row of rows || []) {
    const key = keyOf(row);
    if (key) found.set(key, found.has(key) ? null : row);
  }
  return found;
}

export function matchedLookBindings(left,right) {
  if (!frameMatches(left,right)) return {matched:false, rows:[], note:'Material slots aren’t linked: camera, pose or visible geometry differ.'};
  const key = row => row?.visible && row?.binding?.mesh && row.path &&
    Number.isSafeInteger(row.binding.slot) && row.binding.slot >= 0 &&
    JSON.stringify([assetKey(row.binding.mesh),row.binding.slot]);
  const before = byUnique(left.materials,key), after = byUnique(right.materials,key), rows = [];
  let unmatched = false;
  for (const key of new Set([...before.keys(),...after.keys()])) {
    const a = before.get(key), b = after.get(key);
    if (!a || !b || assetKey(a.path) !== assetKey(b.path)) { unmatched = true; continue; }
    const maps = [];
    const leftMaps = byUnique(a.binding.maps,map=>map?.slot), rightMaps = byUnique(b.binding.maps,map=>map?.slot);
    for (const parameter of new Set([...leftMaps.keys(),...rightMaps.keys()])) {
      const first = leftMaps.get(parameter), second = rightMaps.get(parameter);
      if (!first?.path || !second?.path || assetKey(first.path) !== assetKey(second.path) ||
          first.custom !== second.custom) { unmatched = true; continue; }
      maps.push({slot:parameter,path:second.path,changed:!!(first.version && second.version && first.version !== second.version)});
    }
    const changed = maps.some(map => map.changed) || materialProofRows(a,b).length > 0;
    rows.push({name:b.name,path:b.path, mesh:b.binding.mesh,slot:b.binding.slot,maps,changed});
  }
  if ([...left.materials,...right.materials].some(row=>row.visible && !key(row))) unmatched = true;
  return {matched:rows.length > 0, rows, note:!rows.length
    ? 'No exact material slots could be matched. Older looks may need to be saved again.'
    : unmatched ? 'Only verified matches are listed. Unmatched materials or maps aren’t linked.' : 'Verified against the same camera, pose and visible geometry.'};
}
