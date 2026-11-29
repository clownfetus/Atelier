import * as THREE from 'three';
import { surfaceScalar } from './viewport-materials.js';

export function galleryShade(info, edits = {}) {
  const surface = info.surface || {};
  if (/translucent|additive|alphacomposite/i.test(surface.blend_mode || '')) {
    const opacity = surfaceScalar(info, 'glassopacity');
    const master = surface.shader_master || surface.parent || '';
    return opacity !== undefined && /(?:^|_)glass(?:_|$)/i.test(master)
      ? {glassOpacity: THREE.MathUtils.clamp(opacity, 0, 1)} : null;
  }
  const colours = new Map();
  for (const row of [...(info.inherited_colors || []), ...(info.colors || [])]) {
    colours.set(row.name.toLowerCase(), edits[row.name] || row.rgba);
  }
  const authored = [0, 1, 2].map(i => colours.get(`mc_shade_${i}`));
  const bands = authored.every(band => band?.length === 4 && band.every(Number.isFinite)) &&
      authored[0][3] > authored[1][3] && authored[1][3] > authored[2][3] && authored[2][3] >= 0 && authored[0][3] <= 1
    ? authored : null;
  const tint = colours.get('extraspeculartint')?.slice(0, 3);
  const roughness = surfaceScalar(info, 'extraspecularroughness');
  const specular = tint?.length === 3 && tint.every(Number.isFinite) && roughness !== undefined
    ? {tint, roughness: THREE.MathUtils.clamp(roughness, .0525, 1)} : null;
  const limit = surfaceScalar(info, 'specularlimit');
  const hair = limit > 0 && surfaceScalar(info, 'anisotropydirection') !== undefined ? {
    limit, direction: surfaceScalar(info, 'anisotropydirection'),
    shift: surfaceScalar(info, 'extraspecularshift') ?? 0,
    shiftPower: surfaceScalar(info, 'specularshiftpower') ?? 0,
    roughness: THREE.MathUtils.clamp(surfaceScalar(info, 'roughnesspower') ?? .6, 0, 1),
  } : null;
  if (!bands && !specular && !hair) return null;
  const widths = colours.get('mc_shadesmoothness_3') || [.2, .2];
  const softness = [0, 1].map(i => Number.isFinite(widths[i]) ? THREE.MathUtils.clamp(widths[i] * .25, .015, .2) : .05);
  return {bands, softness, specular, hair};
}

export function createGalleryShading() {
  const states = new WeakMap();

  function update(material, shade) {
    let state = states.get(material);
    const specular = shade?.specular && material.gallerySpecularMap ? material.gallerySpecularMap : null;
    const hair = shade?.hair && material.galleryHairMap ? material.galleryHairMap : null;
    const shift = hair && material.galleryHairShift ? material.galleryHairShift : null;
    const hairUV1 = Boolean(hair) && material.userData.hasShadowUV !== false;
    const flags = `${Boolean(shade?.bands)}:${Boolean(specular)}:${shade?.glassOpacity !== undefined}:${Boolean(hair)}:${Boolean(shift)}:${hairUV1}`;
    if ((!shade && !state) || (state?.flags === flags && state.shade === shade && state.uniforms.atelierExtraSpecularMap.value === specular &&
        state.uniforms.atelierHairMap.value === hair && state.uniforms.atelierHairShift.value === shift)) return;
    if (!state) {
      state = {shade: null, uniforms: {
        atelierShadeBands: {value: [new THREE.Vector4(), new THREE.Vector4(), new THREE.Vector4()]},
        atelierShadeSoftness: {value: new THREE.Vector2()},
        atelierExtraSpecularMap: {value: null},
        atelierExtraSpecularTint: {value: new THREE.Vector3()},
        atelierExtraSpecularRoughness: {value: .4},
        atelierGlassOpacity: {value: 1},
        atelierHairMap: {value: null}, atelierHairShift: {value: null},
        atelierHairShine: {value: new THREE.Vector4()}, atelierHairRoughness: {value: .6},
      }};
      states.set(material, state);
    }
    if (flags !== state.flags) material.needsUpdate = true;
    state.flags = flags;
    state.shade = shade;
    state.hairUV1 = hairUV1;
    state.uniforms.atelierExtraSpecularMap.value = specular;
    state.uniforms.atelierHairMap.value = hair;
    state.uniforms.atelierHairShift.value = shift;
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
      state.uniforms.atelierHairShine.value.set(direction, offset, shiftPower, limit);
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
    const hair = state.uniforms.atelierHairMap.value;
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
         coat.specularColorBlended = saturate(texture2D(atelierExtraSpecularMap, vAtelierSpecularUv).rgb * atelierExtraSpecularTint);
         coat.specularF90 = max3(coat.specularColorBlended);
         reflectedLight.directSpecular += irradiance * BRDF_GGX_Multiscatter(directLight.direction, geometryViewDir, geometryNormal, coat);`);
    }
    if (hair) {
      const shift = state.uniforms.atelierHairShift.value;
      declarations += 'uniform sampler2D atelierHairMap;\nuniform vec4 atelierHairShine;\nuniform float atelierHairRoughness;\nvarying vec2 vAtelierHairUv;\n';
      if (shift) declarations += 'uniform sampler2D atelierHairShift;\n';
      shader.vertexShader = 'varying vec2 vAtelierHairUv;\n' + shader.vertexShader.replace('#include <uv_vertex>',
        `#include <uv_vertex>\n${state.hairUV1 ? '#ifdef USE_UV1\nvAtelierHairUv = uv1;\n#else\nvAtelierHairUv = uv;\n#endif' : 'vAtelierHairUv = uv;'}`);
      physical = physical.replace(highlight,
        `$&
         vec2 du = dFdx(vAtelierSpecularUv), dv = dFdy(vAtelierSpecularUv);
         vec3 dx = dFdx(geometryPosition), dy = dFdy(geometryPosition);
         vec3 alongV = du.x * dy - dv.x * dx;
         vec3 alongU = dv.y * dx - du.y * dy;
         vec3 strand = alongV + alongU * atelierHairShine.x * .36;
         if (dot(strand, strand) > 1e-12) {
           vec3 halfDir = normalize(directLight.direction + geometryViewDir);
           float shift = atelierHairShine.y ${shift ? '+ (texture2D(atelierHairShift, vAtelierSpecularUv).r - .5) * atelierHairShine.z' : ''};
           float angle = dot(normalize(strand), halfDir) + shift;
           float sheen = pow(max(0.0, 1.0 - angle * angle), mix(32.0, 7.0, atelierHairRoughness));
           vec3 colour = sqrt(max(material.diffuseColor, vec3(0.0))) * .85 + vec3(.045);
           reflectedLight.directSpecular += directLight.color * colour * sheen * sqrt(dotNL)
             * texture2D(atelierHairMap, vAtelierHairUv).r * atelierHairShine.w * 5.0;
         }`);
    }
    shader.fragmentShader = declarations + shader.fragmentShader.replace('#include <lights_physical_pars_fragment>', physical);
  }

  return {update, compile, flags: material => states.get(material)?.flags || 'false:false:false:false:false:false'};
}
