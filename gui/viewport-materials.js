import * as THREE from 'three';

const aliases = {
  basecolor:['basecolor','base','diffuse','albedo','basecolormap','basecolortexture','diffusemap'],
  emissive:['emissive','emissivemap','emission','emissivetexture','emissivecolor'],
  opacity:['opacity','opacitymap','opacitymask','opacitytexture','alphamap','alphamask'],
  normal:['normal','normalmap','normaltexture','normaltex','base_normal','basenormal','n'],
  ao:['shadowcoloruv1'],
  specular:['speculartexture','specularmap'],
  anisotropy:['anisotropybrightness'],
  anisotropy_noise:['anisotropynoise'],
  anisotropy_rotation:['specularshift'],
  highlight:['highlightmask'],
  orm:['orm','ormmap','rma','rmamap','arm','mra','roughnessmetallic','metallicroughness','metallicmap','roughnessmap','maskmap','m','s'],
};

const pathSuffixRoles = {
  normal: /(?:^|_)(?:n|normal)$/i,
  orm: /(?:^|_)(?:m|orm|rma|arm|mra)$/i,
};

const canonical = name => name.toLowerCase().replace(/[^a-z0-9]/g, '');

export function surfaceScalar(info, name) {
  for (const rows of [info.scalars, info.inherited_scalars]) {
    const value = rows?.find(row => canonical(row.name) === name)?.value;
    if (Number.isFinite(value)) return value;
  }
  return undefined;
}

function surfaceColour(info, name) {
  for (const rows of [info.colors, info.inherited_colors]) {
    const value = rows?.find(row => canonical(row.name) === name)?.rgba;
    if (value?.length >= 3 && value.every(Number.isFinite)) return value;
  }
  return undefined;
}

export function cosmicSurface(info) {
  const textures = new Map(Object.entries(info.textures || {}).map(([name, path]) => [canonical(name), path]));
  const galaxy = textures.get('xktex2');
  const baseParam = ['charactersdiffuse', 'basetex', 'bgtex'].find(name => textures.get(name));
  const base = textures.get(baseParam);
  // These authored inputs are shared by the starry body, cloak and jewellery graphs.
  if (!galaxy || !textures.get('xktexmask') || !base) return null;
  return {base, baseParam, galaxy, cloak: baseParam === 'basetex' && Boolean(base) && /translucent/i.test(info.surface?.blend_mode || '')};
}

export function characterSurfaceDetails(info, roles = textureRoles(info)) {
  const hair = hairTextureRoles(info, roles);
  if (hair.normal || hair.ao || usesHairMaster(info)) return {hair: true, normal: hair.normal,
    anisotropy: roles.anisotropy, noise: roles.anisotropy_noise, shift: roles.anisotropy_rotation};
  const master = info.surface?.shader_master || info.surface?.parent || '';
  if (/(?:^|_)glass(?:_|$)/i.test(master)) return {normal: roles.normal};
  const cosmicBody = cosmicSurface(info)?.base && /starrybody/i.test(master);
  if (!(cosmicBody || /(?:^|_)(?:skin|body|fluff)(?:_|$)/i.test(master)) || /translucent|additive/i.test(info.surface?.blend_mode || '')) return {};
  const explicitOrm = Object.entries(info.textures || {}).find(([param]) => /^(?:orm|ormmap|ormtexture|arm)$/.test(canonical(param)))?.[1];
  const orm = explicitOrm && explicitOrm !== roles.opacity && !/(?:^|\/)T_Common_(?:Linear)?Black$/i.test(explicitOrm) ? explicitOrm : null;
  return {normal: roles.normal, orm, specular: roles.specular};
}

export function applyPreviewOrm(material, texture, info) {
  material.roughnessMap = material.metalnessMap = texture;
  if (!material.aoMap?.userData.hairDetail) material.aoMap = texture;
  material.roughness = 1;
  const metallic = surfaceScalar(info, 'metallic') ?? surfaceScalar(info, 'metailic') ?? 1;
  material.metalness = THREE.MathUtils.clamp(metallic, 0, 1);
}

function usesHairMaster(info) {
  if (/(?:^|_)hair(?:_|$)/i.test(info.surface?.shader_master || info.surface?.parent || '')) return true;
  const names = Object.keys(info.textures || {}).map(canonical);
  const shadow = names.includes('shadowcoloruv1');
  const strands = ['anisotropybrightness', 'anisotropynoise', 'specularshift'].some(name => names.includes(name));
  return isHairSlot(info) ? shadow || strands : shadow && strands;
}

export function isHairSlot(info) {
  return /(?:^|_)hair(?:_|\d|$)/i.test(info.slot_name || String(info.game_rel || '').split('/').pop());
}

export function eyeShadowLayer(info) {
  const name = info.slot_name || info.game_rel || '';
  const master = info.surface?.shader_master || info.surface?.parent || '';
  const textures = textureRoles(info);
  return /(?:^|_)fakeeyeshadow(?:_|$)/i.test(master) || /(?:^|_)eyes?_?shadow(?:_|$)/i.test(name) || Boolean(textures.opacity &&
    /(?:^|\/)T_Common_White$/i.test(textures.basecolor || '') && /_eyes?(?:_|\d)/i.test(textures.opacity));
}

export function previewOpacityMap(info, roles = textureRoles(info)) {
  const master = info.surface?.shader_master || info.surface?.parent || '';
  const eyeHighlight = /eyes?_?highlight/i.test(master) && surfaceScalar(info, 'opacityhighlight') !== undefined;
  return eyeHighlight && roles.highlight ? {path: roles.highlight, role: 'highlight'} : {path: roles.opacity, role: 'opacity'};
}

export function applyEyeOverlay(material, info) {
  if (!material.transparent) return;
  if (eyeShadowLayer(info)) {
    material.color.setHex(0x0b0710);
    const heightOpacity = surfaceScalar(info, 'heighttotalopacity');
    // The procedural height fade has no texture. Represent its coverage with a soft tint.
    material.opacity = heightOpacity === undefined ? (info.surface?.opacity ?? 1) * .48 : THREE.MathUtils.clamp(heightOpacity, 0, 1) * .25;
  } else if (previewOpacityMap(info).role === 'highlight') {
    material.color.setHex(0xfcf8ff);
    material.opacity = THREE.MathUtils.clamp(surfaceScalar(info, 'opacityhighlight'), 0, 1);
  }
}

export function textureRoles(info) {
  const roles = {...info.texture_roles};
  const entries = Object.entries(info.textures || {});
  const hair = usesHairMaster(info);
  for (const [name,path] of entries) {
    const canon = canonical(name);
    for (const [role,names] of Object.entries(aliases)) if (!roles[role] && names.includes(canon)) roles[role]=path;
  }
  const cosmic = cosmicSurface(info);
  if (cosmic?.base && !roles.basecolor) roles.basecolor = cosmic.base;
  if (cosmic && !roles.emissive) roles.emissive = cosmic.galaxy;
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
  const usesColour = ['map', 'emissiveMap', 'aoMap', 'gallerySpecularMap'].includes(slot);
  texture.colorSpace = usesColour ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  if (slot === 'aoMap') texture.userData.hairDetail = true;
  if (['normalMap', 'roughnessMap', 'gallerySpecularMap', 'aoMap'].includes(slot)) texture.userData.surfaceDetail = true;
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
  delete material.userData.cosmicUV;
  if (!material.emissiveMap) return;
  const cosmic = cosmicSurface(info);
  if (cosmic && textureRoles(info).emissive === cosmic.galaxy) {
    const tint = surfaceColour(info, 'xktex2refcolor') || [1, 1, 1];
    const peak = Math.max(.001, ...tint.slice(0, 3));
    material.emissive.setRGB(...tint.slice(0, 3).map(value => .45 + .55 * Math.max(0, value) / peak));
    material.emissiveIntensity = THREE.MathUtils.clamp(surfaceScalar(info, 'starlghtpower') ?? 1, 0, 5);
    const uv = surfaceColour(info, 'xktex2uv');
    material.userData.cosmicUV = uv?.length >= 4 ? uv.slice(0, 4) : [1, 1, 0, 0];
    return;
  }
  const color = rgb ?? info.colors?.[emissiveColorIndex(info.colors)]?.rgba ??
    info.inherited_colors?.[emissiveColorIndex(info.inherited_colors)]?.rgba ?? [1, 1, 1];
  material.emissive.setRGB(...color.slice(0, 3).map(value => Math.max(0, value)), THREE.LinearSRGBColorSpace);
  const scalar = info.scalars?.find(scalar => /^emissivestrength$/i.test((scalar.name || '').replace(/[^a-z0-9]/gi, '')))
    ?? info.scalars?.find(scalar => /emiss.*stre|glow.*stre/i.test(scalar.name || ''));
  const strength = scalar?.value ?? surfaceScalar(info, 'emissivestrength');
  // Zero disables emission. A minimum brightness turns unused skin masks into
  // white tattoos, and also brightens effects authored with a small strength.
  material.emissiveIntensity = Number.isFinite(strength) ? Math.max(0, strength) : 1;
}

export function applySurface(material, info) {
  const details = characterSurfaceDetails(info);
  material.userData.hairSurface = Boolean(details.hair);
  const surface=info.surface;
  if (!surface) return;
  material.transparent=/translucent|additive|alphacomposite/i.test(surface.blend_mode || '');
  material.opacity=surface.opacity ?? 1;
  if (cosmicSurface(info)?.cloak) material.opacity *= THREE.MathUtils.clamp(surfaceScalar(info, 'overallalpha') ?? 1, 0, 1);
  material.alphaTest=/masked/i.test(surface.blend_mode || '') ? surface.mask_clip ?? .3333 : 0;
  material.depthWrite=!material.transparent;
  material.side=surface.two_sided ? THREE.DoubleSide : THREE.FrontSide;
  material.blending=/additive/i.test(surface.blend_mode || '') ? THREE.AdditiveBlending : THREE.NormalBlending;
  if (details.normal) {
    const strength = surfaceScalar(info, 'normalintensity');
    const scale = Number.isFinite(strength) ? Math.max(0, strength) : 1;
    material.normalScale.set(scale, -scale); // DirectX green channel convention
  }
  material.needsUpdate=true;
}
