// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { characterSurfaceDetails, surfaceScalar } from './viewport-materials.js';

const ironPharaohWeapon = /^Characters\/1034\/1034302\/Weapons\/(?:EnergyBeamEmitter\/Materials\/MI_1034302_EnergyBeamEmitter_Weapon|FloatingGun\/Materials\/(?:Lobby\/)?MI_1034302_FloatingGun_Weapon_02)$/i;

const dyedMirageCoat = /^Characters\/1050\/(105000[45])\/Material\/(?:Lobby\/)?MI_\1_Equip_0[12]$/i;

export function galleryShade(info, edits = {}) {
  const surface = info.surface || {};
  const master = surface.shader_master || surface.parent || '';
  const translucent = /translucent|additive|alphacomposite/i.test(surface.blend_mode || '');
  const details = characterSurfaceDetails(info);
  if (translucent && !details.specular) {
    const opacity = surfaceScalar(info, 'glassopacity');
    return opacity !== undefined && /(?:^|_)glass(?:_|$)/i.test(master)
      ? {glassOpacity: THREE.MathUtils.clamp(opacity, 0, 1)} : null;
  }
  const colours = new Map();
  for (const row of [...(info.inherited_colors || []), ...(info.colors || [])]) {
    colours.set(row.name.toLowerCase().replace(/[^a-z0-9]/g, ''), edits[row.name] || row.rgba);
  }
  const tint = colours.get('extraspeculartint')?.slice(0, 3);
  const roughness = surfaceScalar(info, 'extraspecularroughness');
  const specular = tint?.length === 3 && tint.every(Number.isFinite) && roughness !== undefined
    ? {tint, roughness: THREE.MathUtils.clamp(roughness, .0525, 1)} : null;
  // Take the hue from the weapon paint. Dyed coats also need its value:
  // normalising dark paint turns Noir Nightfall's black cloth silver.
  if (specular && /^M_1034001_Weapon01$/i.test(master) && ironPharaohWeapon.test(info.game_rel || '')) {
    specular.tintFromPaint = 'hue';
  } else if (specular && info.dyeable && /^M_(?:1050001|Common)_Body$/i.test(master) && dyedMirageCoat.test(info.game_rel || '')) {
    specular.tintFromPaint = 'colour';
  }
  if (translucent) return specular ? {specular} : null;
  const authored = [0, 1, 2].map(i => colours.get(`mcshade${i}`));
  const bands = authored.every(band => band?.length === 4 && band.every(Number.isFinite)) &&
      authored[0][3] > authored[1][3] && authored[1][3] > authored[2][3] && authored[2][3] >= 0 && authored[0][3] <= 1
    ? authored : null;
  const hasStrands = details.hair && Boolean(details.normal || details.anisotropy || details.noise);
  const direction = surfaceScalar(info, 'anisotropydirection');
  const limit = surfaceScalar(info, 'specularlimit') ?? (hasStrands ? .028 : 0);
  const hair = limit > 0 && (hasStrands || direction !== undefined) ? {
    limit, direction: direction ?? -.87,
    shift: surfaceScalar(info, 'extraspecularshift') ?? 0,
    shiftPower: surfaceScalar(info, 'specularshiftpower') ?? 0,
    roughness: THREE.MathUtils.clamp(surfaceScalar(info, 'roughnesspower') ?? .6, 0, 1),
  } : null;
  if (!bands && !specular && !hair) return null;
  const widths = colours.get('mcshadesmoothness3') || [.2, .2];
  const softness = [0, 1].map(i => Number.isFinite(widths[i]) ? THREE.MathUtils.clamp(widths[i] * .25, .015, .2) : .05);
  return {bands, softness, specular, hair};
}

// Share the authored highlights with Studio, without the Gallery colour
// grade, shade bands or glass treatment. A filename guess is not a light map.
export function studioHighlights(info, shade) {
  if (!shade || info.eye_preview || info.preview_hidden || info.mapping_error || info.material_error || info.material_warning ||
      info.surface?.preview_omitted || !/^(?:blend_)?(?:opaque|masked)$/i.test(info.surface?.blend_mode)) return null;
  const detail = characterSurfaceDetails(info);
  const textures = Object.entries(info.textures || {});
  function isolated(pattern, path) {
    if (!path) return false;
    const inputs = textures.filter(([key]) => pattern.test(key.toLowerCase().replace(/[^a-z0-9]/g,'')));
    if (inputs.length !== 1 || inputs[0][1] !== path || textures.filter(([,value]) => value === path).length !== 1) return false;
    const key = inputs[0][0];
    const type = info.texture_sources?.find(slot => slot.slot === key)?.texture_class || info.texture_classes?.[key];
    return !type || type === 'Texture2D';
  }
  if (detail.hair && shade.hair && isolated(/^anisotropybrightness$/, detail.anisotropy) &&
      (!detail.shift || isolated(/^specularshift$/, detail.shift)) &&
      (!detail.noise || isolated(/^anisotropynoise$/, detail.noise))) return {hair:shade.hair};
  if (shade.specular && isolated(/^specular(?:texture|map)$/, detail.specular)) return {specular:shade.specular};
  return null;
}

export function createGalleryShading() {
  const states = new WeakMap();

  function update(material, shade) {
    let state = states.get(material);
    const specular = shade?.specular && material.gallerySpecularMap ? material.gallerySpecularMap : null;
    const hair = Boolean(shade?.hair);
    const brightness = hair ? material.galleryHairMap ?? null : null;
    const shift = hair ? material.galleryHairShift ?? null : null;
    const noise = hair ? material.galleryHairNoise ?? null : null;
    const hairUV1 = Boolean(brightness) && material.userData.hasShadowUV !== false;
    const coat = specular ? (shade.specular.tintFromPaint || 'rgb') : false;
    const flags = [Boolean(shade?.bands), coat, shade?.glassOpacity !== undefined,
      hair, Boolean(brightness), Boolean(shift), Boolean(noise), hairUV1].join(':');
    if ((!shade && !state) || (state?.flags === flags && state.shade === shade && state.uniforms.atelierExtraSpecularMap.value === specular &&
        state.uniforms.atelierHairMap.value === brightness && state.uniforms.atelierHairShift.value === shift &&
        state.uniforms.atelierHairNoise.value === noise)) return;
    if (!state) {
      state = {shade: null, uniforms: {
        atelierShadeBands: {value: [new THREE.Vector4(), new THREE.Vector4(), new THREE.Vector4()]},
        atelierShadeSoftness: {value: new THREE.Vector2()},
        atelierExtraSpecularMap: {value: null},
        atelierExtraSpecularTint: {value: new THREE.Vector3()},
        atelierExtraSpecularRoughness: {value: .4},
        atelierGlassOpacity: {value: 1},
        atelierHairMap: {value: null}, atelierHairShift: {value: null}, atelierHairNoise: {value: null},
        atelierHairShine: {value: new THREE.Vector4()}, atelierHairRoughness: {value: .6},
      }};
      states.set(material, state);
    }
    if (flags !== state.flags) material.needsUpdate = true;
    state.flags = flags;
    state.shade = shade;
    state.hairUV1 = hairUV1;
    state.uniforms.atelierExtraSpecularMap.value = specular;
    state.uniforms.atelierHairMap.value = brightness;
    state.uniforms.atelierHairShift.value = shift;
    state.uniforms.atelierHairNoise.value = noise;
    if (!shade) return;
    if (shade.bands) state.uniforms.atelierShadeBands.value.forEach((v, i) => v.fromArray(shade.bands[i]));
    if (shade.softness) state.uniforms.atelierShadeSoftness.value.fromArray(shade.softness);
    if (shade.glassOpacity !== undefined) state.uniforms.atelierGlassOpacity.value = shade.glassOpacity;
    if (specular) {
      state.uniforms.atelierExtraSpecularTint.value.fromArray(shade.specular.tint);
      state.uniforms.atelierExtraSpecularRoughness.value = shade.specular.roughness;
    }
    if (hair) {
      const {direction, shift: offset, shiftPower, limit, roughness} = shade.hair;
      // Compress high limits so the sheen preserves the strand colour at bright angles.
      state.uniforms.atelierHairShine.value.set(direction, offset, shiftPower, limit / (1 + 4 * limit));
      state.uniforms.atelierHairRoughness.value = roughness;
    }
  }

  function compile(shader, material) {
    const state = states.get(material);
    if (!state?.shade) return;
    Object.assign(shader.uniforms, state.uniforms);
    if (state.shade.glassOpacity !== undefined) {
      // Thin coloured glass reads through face-on and gains coverage at grazing angles.
      shader.fragmentShader = 'uniform float atelierGlassOpacity;\n' + shader.fragmentShader.replace(
        '#include <normal_fragment_maps>', `#include <normal_fragment_maps>
         float edge = pow(1.0 - abs(dot(normal, normalize(vViewPosition))), 3.0);
         diffuseColor.a *= atelierGlassOpacity * mix(.58, 1.0, edge);`);
      return;
    }
    // Apply the character's shade bands to diffuse light. The specular lobe
    // keeps its continuous PBR response as the light and camera move.
    let physical = THREE.ShaderChunk.lights_physical_pars_fragment;
    let declarations = '';
    if (state.shade.bands) {
      declarations += 'uniform vec4 atelierShadeBands[3];\nuniform vec2 atelierShadeSoftness;\n';
      physical = physical.replace(
      'reflectedLight.directDiffuse += irradiance * BRDF_Lambert( material.diffuseContribution );',
      `vec4 lit = atelierShadeBands[0];
       vec4 mid = atelierShadeBands[1];
       vec4 dark = atelierShadeBands[2];
       float middle = smoothstep(mid.a - atelierShadeSoftness.y, mid.a + atelierShadeSoftness.y, dotNL);
       float bright = smoothstep(lit.a - atelierShadeSoftness.x, lit.a + atelierShadeSoftness.x, dotNL);
       vec3 shade = mix(mix(dark.rgb, mid.rgb, middle), lit.rgb, bright);
       vec3 diffuseLight = directLight.color * max(shade, vec3(0.0)) * smoothstep(0.0, max(.01, dark.a), dotNL);
       reflectedLight.directDiffuse += diffuseLight * BRDF_Lambert( material.diffuseContribution );`);
    }
    const specular = state.uniforms.atelierExtraSpecularMap.value;
    const hair = state.shade.hair;
    if (specular || hair) {
      declarations += 'varying vec2 vAtelierSpecularUv;\n';
      shader.vertexShader = 'varying vec2 vAtelierSpecularUv;\n' + shader.vertexShader.replace('#include <uv_vertex>', '#include <uv_vertex>\nvAtelierSpecularUv = uv;');
    }
    const highlight = 'reflectedLight.directSpecular += irradiance * BRDF_GGX_Multiscatter( directLight.direction, geometryViewDir, geometryNormal, material );';
    if (specular) {
      declarations += 'uniform sampler2D atelierExtraSpecularMap;\nuniform vec3 atelierExtraSpecularTint;\nuniform float atelierExtraSpecularRoughness;\n';
      physical = physical.replace(highlight,
        `$&
         PhysicalMaterial coat = material;
         coat.roughness = atelierExtraSpecularRoughness;
         vec3 coatSample = texture2D(atelierExtraSpecularMap, vAtelierSpecularUv).rgb;
         ${state.shade.specular.tintFromPaint ? `
         vec3 coatPaintColour = material.diffuseColor + .02;
         coatSample = max3(coatSample) * coatPaintColour${state.shade.specular.tintFromPaint === 'hue' ? ' / max3(coatPaintColour)' : ''};
         ` : ''}
         coat.specularColorBlended = saturate(coatSample * atelierExtraSpecularTint);
         coat.specularF90 = max3(coat.specularColorBlended);
         reflectedLight.directSpecular += irradiance * BRDF_GGX_Multiscatter(directLight.direction, geometryViewDir, geometryNormal, coat);`);
    }
    if (hair) {
      const brightness = state.uniforms.atelierHairMap.value;
      const shift = state.uniforms.atelierHairShift.value;
      const noise = state.uniforms.atelierHairNoise.value;
      declarations += 'uniform vec4 atelierHairShine;\nuniform float atelierHairRoughness;\n';
      if (shift) declarations += 'uniform sampler2D atelierHairShift;\n';
      if (noise) declarations += 'uniform sampler2D atelierHairNoise;\n';
      if (brightness && state.hairUV1) {
        declarations += 'varying vec2 vAtelierHairUv;\n';
        shader.vertexShader = 'varying vec2 vAtelierHairUv;\n' + shader.vertexShader.replace('#include <uv_vertex>',
          '#include <uv_vertex>\n#ifdef USE_UV1\nvAtelierHairUv = uv1;\n#else\nvAtelierHairUv = uv;\n#endif');
      }
      if (brightness) declarations += 'uniform sampler2D atelierHairMap;\n';
      const coverage = brightness ? `texture2D(atelierHairMap, ${state.hairUV1 ? 'vAtelierHairUv' : 'vAtelierSpecularUv'}).r` : '.55';
      physical = physical.replace(highlight,
        `$&
         vec2 du = dFdx(vAtelierSpecularUv), dv = dFdy(vAtelierSpecularUv);
         vec3 dx = dFdx(geometryPosition), dy = dFdy(geometryPosition);
         vec3 alongV = du.x * dy - dv.x * dx;
         vec3 alongU = dv.y * dx - du.y * dy;
         vec3 strand = alongV + alongU * atelierHairShine.x * .36;
         if (dot(strand, strand) > 1e-12) {
           vec3 halfDir = normalize(directLight.direction + geometryViewDir);
           float strandNoise = ${noise ? 'texture2D(atelierHairNoise, vAtelierSpecularUv).r' : '.5'};
           float shift = atelierHairShine.y ${shift ? '+ (texture2D(atelierHairShift, vAtelierSpecularUv).r - .5) * atelierHairShine.z' : ''};
           float angle = dot(normalize(strand), halfDir) + shift + (strandNoise - .5) * .12;
           float sheen = pow(max(0.0, 1.0 - angle * angle), mix(32.0, 7.0, atelierHairRoughness));
           vec3 colour = sqrt(max(material.diffuseColor, vec3(0.0))) * .85 + vec3(.045);
           reflectedLight.directSpecular += directLight.color * colour * sheen * sqrt(dotNL)
             * ${coverage} * mix(.68, 1.32, strandNoise) * atelierHairShine.w * 5.0;
         }`);
    }
    shader.fragmentShader = declarations + shader.fragmentShader.replace('#include <lights_physical_pars_fragment>', physical);
  }

  return {update, compile, flags: material => states.get(material)?.flags || 'false:false:false:false:false:false:false:false'};
}
