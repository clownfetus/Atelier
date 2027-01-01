// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import {characterSurfaceDetails, isHairSlot, preparePreviewTexture, previewMetalness,
  previewNormalStrength, previewOpacityMap, textureRoles} from './viewport-materials.js';

// The optional inspection layer has no shader graph. Require a unique, named
// input with a known layout. Generic masks, reordered packs and texture suffixes
// remain useful for browsing but cannot authorise an ORM or normal binding.
const layouts = [
  ['normal', 'normalMap', /^(?:normal|normals|normalmap|normaltexture)$/],
  ['orm', 'roughnessMap', /^(?:orm|ormmap|ormtexture)$/],
];

const canonical = key => key.toLowerCase().replace(/[^a-z0-9]/g, '');

export function optionalSurfaceMaps(info, original = false) {
  const surface = info?.surface;
  if (!info?.game_rel || info.preview_hidden || info.eye_preview || info.material_warning || info.material_error || info.mapping_error ||
      !surface || surface.preview_omitted || !/^(?:blend_)?(?:opaque|masked)$/i.test(surface.blend_mode) ||
      isHairSlot(info) || /(?:^|_)(?:eye[s]?|glass|hair)(?:_|$)/i.test(surface.shader_master || surface.parent || '')) return [];
  const roles = textureRoles(info);
  const active = characterSurfaceDetails(info, roles);
  if (active.hair) return [];
  const inputs = Object.entries(info.textures || {});
  if (inputs.some(([key]) => /^(?:basecoloriris|basecoloreye|irisbasecolor(?:left|right)?|sclerabasecolor)$/
    .test(canonical(key)))) return [];
  const opacity = previewOpacityMap(info, roles).path;
  const maps = [];
  for (const [role, slot, layout] of layouts) {
    if (active[role]) continue;
    // Original has raw parameters only. The edited payload can also name
    // the first broad alias as ORM. Reject collisions in either input order.
    if (role === 'orm' && inputs.some(([key]) => /^(?:maskmap|mrao|arm)$/.test(canonical(key)))) continue;
    const matches = inputs.filter(([key]) => layout.test(canonical(key)));
    if (matches.length !== 1) continue;
    const [key, path] = matches[0];
    if (!path || path === opacity || path === roles.basecolor || path === roles.emissive ||
        inputs.some(([other, value]) => key !== other && value === path) ||
        (info.texture_roles?.[role] && info.texture_roles[role] !== path) ||
        /(?:^|\/)T_Common_(?:Linear)?Black$/i.test(path)) continue;
    const source = info.texture_sources?.find(input => input.slot === key);
    const textureClass = source?.texture_class || info.texture_classes?.[key];
    if (textureClass && textureClass !== 'Texture2D') continue;
    const custom = !original && (source?.custom ? source.url :
      info.texture_roles?.[role] === path && info.texture_urls?.[role]);
    if (!original && source?.custom && !custom) continue;
    if (custom && (typeof custom !== 'string' || !custom.startsWith('/api/material_custom_texture/preview?'))) continue;
    const version = original ? 'original=1' : 'v=' + encodeURIComponent(info.tex_ver?.[path] || '0');
    const url = custom || '/api/texture_png?game_rel=' + encodeURIComponent(path) + '&' + version;
    maps.push({role, slot, path, url: url + '&max_dim=1024'});
  }
  return maps;
}

// Use independent layers for the edited and original display copies. Never
// attach a temporary map to a model material: Original starts from a clone.
export function createSurfaceDetail({texture, renderer}) {
  const bindings = new Map(), painted = new Map(), owned = new Set();
  let revision = 0;

  function clear() {
    revision++;
    for (const [target, base] of painted) {
      if (owned.has(target.normalMap)) {
        target.normalMap = base.normalMap;
        target.normalScale.copy(base.normalScale);
      }
      if (owned.has(target.aoMap)) target.aoMap = base.aoMap;
      if (owned.has(target.roughnessMap)) {
        target.roughnessMap = base.roughnessMap;
        target.metalnessMap = base.metalnessMap;
        target.roughness = base.roughness;
        target.metalness = base.metalness;
      }
      target.needsUpdate = true;
    }
    painted.clear();
    bindings.clear();
    for (const map of owned) map.dispose();
    owned.clear();
  }

  async function load(entries, original = false, current = () => true) {
    clear();
    const request = revision;
    const active = () => request === revision && current();
    const groups = new Map();
    for (const {info, materials} of entries) {
      if (!materials?.length) continue;
      for (const {role, slot, url} of optionalSurfaceMaps(info, original)) {
        const targets = materials.filter(m => role === 'normal' ? !m.normalMap : !m.roughnessMap && !m.metalnessMap);
        if (!targets.length) continue;
        const key = slot + ':' + url;
        if (!groups.has(key)) groups.set(key, {slot, url, targets:[]});
        for (const material of targets) groups.get(key).targets.push({material, info});
      }
    }
    const results = await Promise.allSettled(Array.from(groups.values(), async ({slot, url, targets}) => {
      const decoded = await texture(url);
      if (!active()) { decoded.dispose(); return; }
      let map;
      try { map = preparePreviewTexture(decoded, slot, renderer()); }
      catch (error) { decoded.dispose(); throw error; }
      owned.add(map);
      for (const {material, info} of targets) {
        if (!bindings.has(material)) bindings.set(material, {});
        const detail = bindings.get(material);
        if (slot === 'normalMap') {
          detail.normal = map;
          detail.strength = previewNormalStrength(info);
        } else {
          detail.orm = map;
          detail.metalness = previewMetalness(info);
        }
      }
    }));
    if (!active()) {
      if (request === revision) clear();
      return null;
    }
    return {total: groups.size, loaded: results.filter(item => item.status === 'fulfilled').length};
  }

  function apply(base, target) {
    const detail = bindings.get(base);
    if (!detail || target === base) return;
    if (detail.normal && !base.normalMap) {
      target.normalMap = detail.normal;
      target.normalScale.set(detail.strength, -detail.strength);
    }
    if (detail.orm && target.isMeshStandardMaterial && !base.roughnessMap && !base.metalnessMap) {
      if (!base.aoMap) target.aoMap = detail.orm;
      target.roughnessMap = target.metalnessMap = detail.orm;
      target.roughness = 1;
      target.metalness = detail.metalness;
    }
    painted.set(target, base);
  }
  function restore() {
    for (const map of owned) map.needsUpdate = true;
  }
  return {clear, load, apply, restore};
}
