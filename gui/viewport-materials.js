import * as THREE from 'three';

const aliases = {
  basecolor:['basecolor','base','diffuse','albedo','basecolormap','basecolortexture','diffusemap'],
  emissive:['emissive','emissivemap','emission','emissivetexture','emissivecolor'],
  opacity:['opacity','opacitymap','opacitymask','opacitytexture','alphamap','alphamask'],
  normal:['normal','normalmap','normaltexture','normaltex','base_normal','basenormal','n'],
  ao:['shadowcoloruv1'],
  orm:['orm','ormmap','rma','rmamap','arm','mra','roughnessmetallic','metallicroughness','metallicmap','roughnessmap','maskmap','m','s'],
};

const pathSuffixRoles = {
  normal: /(?:^|_)(?:n|normal)$/i,
  orm: /(?:^|_)(?:m|orm|rma|arm|mra)$/i,
};

const canonical = name => name.toLowerCase().replace(/[^a-z0-9]/g, '');

function usesHairMaster(info) {
  if (/(?:^|_)hair(?:_|$)/i.test(info.surface?.parent || '')) return true;
  const names = Object.keys(info.textures || {}).map(canonical);
  return names.includes('shadowcoloruv1') && (names.includes('specularshift') || isHairSlot(info));
}

export function isHairSlot(info) {
  return /(?:^|_)hair(?:_|\d|$)/i.test(info.slot_name || String(info.game_rel || '').split('/').pop());
}

export function textureRoles(info) {
  const roles = {...info.texture_roles};
  const entries = Object.entries(info.textures || {});
  const hair = usesHairMaster(info);
  for (const [name,path] of entries) {
    const canon = canonical(name);
    for (const [role,names] of Object.entries(aliases)) if (!roles[role] && names.includes(canon)) roles[role]=path;
  }
  for (const [,path] of entries) {
    if (!path) continue;
    const base = String(path).replace(/\\/g, '/').split('/').pop() || '';
    for (const [role, pattern] of Object.entries(pathSuffixRoles)) {
      if (role === 'orm' && hair && /_m$/i.test(base)) continue;
      if (!roles[role] && path !== roles.opacity && pattern.test(base)) roles[role] = path;
    }
  }
  return roles;
}

export function hairTextureRoles(info, roles) {
  if (!usesHairMaster(info)) return {};
  const shadow = Object.entries(info.textures || {}).find(([name]) => canonical(name) === 'shadowcoloruv1')?.[1];
  return {normal: (roles || textureRoles(info)).normal, ao: shadow};
}

export function hairShadowSources(materials) {
  const sources = new Map(), pairs = new Map(), pending = [];
  for (const [name, info] of Object.entries(materials)) {
    const roles = textureRoles(info);
    const path = hairTextureRoles(info, roles).ao;
    const urls = info.texture_urls;
    const colour = urls?.basecolor || roles.basecolor;
    const opacity = urls?.opacity || roles.opacity;
    const key = colour && opacity && JSON.stringify([info.mesh_game_rel, colour, opacity]);
    if (path) {
      const source = {path, url: urls?.ao, version: info.tex_ver?.[path]};
      sources.set(name, source);
      if (key && /masked/i.test(info.surface?.blend_mode || '')) {
        const previous = pairs.get(key);
        if (!pairs.has(key)) pairs.set(key, source);
        else if (previous && (previous.path !== path || previous.url !== source.url)) pairs.set(key, null);
      }
    } else if (key && !info.hidden && /translucent/i.test(info.surface?.blend_mode || '')) {
      pending.push([name, key]);
    }
  }
  // Matching colour and opacity maps on the same mesh identify companion strands.
  // A hair section with its own shadow input always keeps it.
  for (const [name, key] of pending) {
    const source = pairs.get(key);
    if (source) sources.set(name, source);
  }
  return sources;
}

export function hasShadowUV(geometry) {
  const uv = geometry.getAttribute('uv1');
  if (!uv) return false;
  const u = uv.getX(0), v = uv.getY(0);
  for (let i = 1; i < uv.count; i++) {
    if (uv.getX(i) !== u || uv.getY(i) !== v) return true;
  }
  return false;
}

export function applyHairShadowShader(shader, material) {
  if (!material.aoMap?.userData.hairDetail) return;
  // Three provides the sampler and secondary UV through its AO slot. The game's
  // RGB shadow colour modulates the diffuse input, including under direct light.
  const colour = material.userData.hasShadowUV === false
    ? 'textureLod(aoMap, vec2(0.5), 16.0).rgb' // Blend the whole map for cards with dummy UV1.
    : 'texture2D(aoMap, vAoMapUv).rgb';
  shader.fragmentShader = shader.fragmentShader
    .replace('#include <aomap_fragment>', '')
    .replace('#include <color_fragment>', `#include <color_fragment>\n#ifdef USE_AOMAP\ndiffuseColor.rgb *= ${colour};\n#endif`);
}

export function hairShadowShaderKey(material) {
  return material.aoMap?.userData.hairDetail ? (material.userData.hasShadowUV === false ? 'hair-shadow-average' : 'hair-shadow-uv') : '';
}

export function preparePreviewTexture(texture, slot, renderer) {
  if (slot === 'normalMap') {
    // Rivals can ship BC5 with no blue channel. Use Three's packed RG normal
    // path to reconstruct positive Z after filtering, including lower mips.
    const {width, height} = texture.image;
    const canvas = document.createElement('canvas');
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext('2d', {willReadFrequently: true});
    context.drawImage(texture.image, 0, 0);
    const rgba = context.getImageData(0, 0, width, height).data;
    const rg = new Uint8Array(width * height * 2);
    for (let i = 0, j = 0; i < rgba.length; i += 4, j += 2) {
      rg[j] = rgba[i]; rg[j + 1] = rgba[i + 1];
    }
    texture.dispose();
    texture = new THREE.DataTexture(rg, width, height, THREE.RGFormat);
    texture.generateMipmaps = true;
    texture.minFilter = THREE.LinearMipmapLinearFilter;
    texture.magFilter = THREE.LinearFilter;
  }
  const usesColour = slot === 'map' || slot === 'emissiveMap' || slot === 'aoMap';
  texture.colorSpace = usesColour ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  if (slot === 'normalMap' || slot === 'aoMap') texture.userData.hairDetail = true;
  texture.channel = slot === 'aoMap' ? 1 : 0;
  texture.flipY = false;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  if (renderer) texture.anisotropy = renderer.capabilities.getMaxAnisotropy();
  texture.needsUpdate = true;
  return texture;
}

export function emissiveColorIndex(colors = []) {
  colors = colors || [];
  // BaseGlowColor is a different effect on skin materials. The emissive mask
  // uses EmissiveColor even when the unrelated glow colour is listed first.
  const exact = colors.findIndex(color => /^emissive(?:color|tint)$/i.test((color.name || '').replace(/[^a-z0-9]/gi, '')));
  if (exact >= 0) return exact;
  const emissive = colors.findIndex(color => /emiss/i.test(color.name || ''));
  return emissive >= 0 ? emissive : colors.findIndex(color => /glow/i.test(color.name || ''));
}

export function applyEmissive(material, info, rgb) {
  material.emissive.setHex(0x000000);
  material.emissiveIntensity = 0;
  if (!material.emissiveMap) return;
  const color = rgb ?? info.colors?.[emissiveColorIndex(info.colors)]?.rgba ?? [1, 1, 1];
  material.emissive.setRGB(...color.slice(0, 3).map(value => Math.max(0, value)), THREE.LinearSRGBColorSpace);
  const scalar = info.scalars?.find(scalar => /^emissivestrength$/i.test((scalar.name || '').replace(/[^a-z0-9]/gi, '')))
    ?? info.scalars?.find(scalar => /emiss.*stre|glow.*stre/i.test(scalar.name || ''));
  const strength = scalar?.value;
  // Zero disables emission. A minimum brightness turns unused skin masks into
  // white tattoos, and also brightens effects authored with a small strength.
  material.emissiveIntensity = Number.isFinite(strength) ? Math.max(0, strength) : 1;
}

export function applySurface(material, info) {
  const surface=info.surface;
  if (!surface) return;
  material.transparent=/translucent|additive|alphacomposite/i.test(surface.blend_mode || '');
  material.opacity=surface.opacity ?? 1;
  material.alphaTest=/masked/i.test(surface.blend_mode || '') ? surface.mask_clip ?? .3333 : 0;
  material.depthWrite=!material.transparent;
  material.side=surface.two_sided ? THREE.DoubleSide : THREE.FrontSide;
  material.blending=/additive/i.test(surface.blend_mode || '') ? THREE.AdditiveBlending : THREE.NormalBlending;
  if (hairTextureRoles(info).normal) {
    const strength = info.scalars?.find(({name}) => canonical(name || '') === 'normalintensity')?.value;
    const scale = Number.isFinite(strength) ? Math.max(0, strength) : 1;
    material.normalScale.set(scale, -scale); // DirectX green channel convention
  }
  material.needsUpdate=true;
}
