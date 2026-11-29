import * as THREE from 'three';

export function createTranslucentShading() {
  const states = new WeakMap();
  const time = {value: 0};

  function update(material, source, seconds) {
    time.value = seconds;
    const effect = material.isMeshStandardMaterial && source.translucency;
    const maps = source.translucentMaps;
    const previous = states.get(material);
    if ((!effect && !previous) || (previous?.effect === effect && previous.maps === maps)) return;
    const keys = effect ? Object.keys(effect.maps).filter(name => maps?.[name]).sort() : [];
    const flags = effect ? JSON.stringify([effect.cloak, effect.optics, effect.fireOnly, keys]) : '';
    if ((previous?.flags || '') !== flags) material.needsUpdate = true;
    const uniforms = previous?.uniforms || {atelierFxTime: time};
    const set = (name, value) => { (uniforms[name] ||= {}).value = value; };
    for (const name of new Set([...(previous?.keys || []), ...keys])) set(`atelier_${name}`, maps?.[name] || null);
    states.set(material, {effect, maps, flags, keys, uniforms});
    if (!flags) return;
    for (const [name, values] of Object.entries({
      atelierFlowUV: effect.flowUV, atelierFlowTint: effect.flowTint, atelierCloakDark: effect.opaqueTint,
      atelierCloakLight: effect.brightTint, atelierGlass: effect.glass, atelierGlassTint: effect.glassTint,
      atelierHighlightTint: effect.highlightTint, atelierFlipbook: effect.sequence, atelierFireUV: effect.fireUV,
      atelierFireTint: effect.fireTint, atelierFireHot: effect.fireHot,
    })) {
      if (values) set(name, name === 'atelierFlowUV' || name === 'atelierFlipbook' || name === 'atelierFireUV'
        ? new THREE.Vector4().fromArray(values) : new THREE.Vector3().fromArray(values));
    }
    set('atelierFlowAmount', effect.flowAmount);
  }

  function compile(shader, material) {
    const state = states.get(material);
    if (!state?.flags) return;
    const {effect, keys} = state;
    const has = name => keys.includes(name);
    let declarations = `varying vec2 vAtelierFxUV;\nuniform float atelierFxTime;\n${keys
      .map(name => `uniform sampler2D atelier_${name};`).join('\n')}\n`;
    let surface = '', emission = '';
    if (has('flow')) {
      declarations += 'uniform vec4 atelierFlowUV;\nuniform vec3 atelierFlowTint;\nuniform float atelierFlowAmount;\n';
      surface += `
        vec2 flowUV = vAtelierFxUV * atelierFlowUV.xy + atelierFlowUV.zw * atelierFxTime;
        ${has('flowNoise') ? 'flowUV += (texture2D(atelier_flowNoise, vAtelierFxUV - atelierFlowUV.zw * atelierFxTime * .5).rg - .5) * .12;' : ''}
        float flowMask = ${has('flowMask') ? 'texture2D(atelier_flowMask, vAtelierFxUV).r' : '1.0'};
        float flow = texture2D(atelier_flow, flowUV).r * flowMask;
      `;
      if (effect.cloak) {
        declarations += 'uniform vec3 atelierCloakDark;\nuniform vec3 atelierCloakLight;\n';
        surface += `diffuseColor.rgb = mix(atelierCloakDark, atelierCloakLight, clamp(.18 + flow * atelierFlowAmount, 0., 1.));
          diffuseColor.a *= .50 + .50 * flowMask;
        `;
      } else {
        surface += 'diffuseColor.rgb += atelierFlowTint * flow * atelierFlowAmount;\n';
      }
    }
    if (effect.optics && (has('matcap') || has('reflection'))) {
      declarations += 'uniform vec3 atelierGlass;\nuniform vec3 atelierGlassTint;\nuniform vec3 atelierHighlightTint;\n';
      surface += `
        vec3 viewDir = normalize(vViewPosition);
        float glassEdge = pow(1.0 - clamp(abs(dot(normal, viewDir)), 0., 1.), max(.1, atelierGlass.y));
        diffuseColor.a *= mix(.48, 1.0, glassEdge);
        vec3 glassLight = vec3(0.0);
        ${has('matcap') ? 'glassLight += texture2D(atelier_matcap, normal.xy * vec2(.49, -.49) + .5).rgb;' : ''}
        ${has('reflection') ? `vec3 reflected = reflect(-viewDir, normal);
          vec2 reflectionUV = vec2(atan(reflected.z, reflected.x) / (2. * PI) + .5 + atelierGlass.z,
                                    acos(clamp(reflected.y, -1., 1.)) / PI);
          glassLight += texture2D(atelier_reflection, reflectionUV).rgb;` : ''}
        float glassHighlight = ${has('highlight') ? 'texture2D(atelier_highlight, vAtelierFxUV).r' : '0.0'};
        diffuseColor.rgb *= mix(.22, .65, glassEdge);
      `;
      emission += 'totalEmissiveRadiance += glassLight * atelierGlassTint * atelierGlass.x + atelierHighlightTint * glassHighlight * .25;\n';
    }
    if (has('flipbook')) {
      declarations += 'uniform vec4 atelierFlipbook, atelierFireUV;\nuniform vec3 atelierFireTint, atelierFireHot;\n';
      surface += `
        vec2 atlasGrid = atelierFlipbook.xy;
        float frameIndex = floor(fract(atelierFxTime * atelierFlipbook.z) * atlasGrid.x * atlasGrid.y);
        vec2 cell = vec2(mod(frameIndex, atlasGrid.x), floor(frameIndex / atlasGrid.x));
        vec2 inset = min(vec2(.49), .5 * atlasGrid / vec2(textureSize(atelier_flipbook, 0)));
        vec2 fireUV = clamp(vAtelierFxUV * atelierFireUV.xy + atelierFireUV.zw, inset, 1. - inset);
        vec4 flame = texture2D(atelier_flipbook, (cell + fireUV) / atlasGrid);
        float fireMask = ${has('flipbookMask') ? 'texture2D(atelier_flipbookMask, vAtelierFxUV).r' : '1.0'};
        ${effect.fireOnly ? 'diffuseColor.rgb = vec3(0.0); diffuseColor.a *= flame.a * fireMask;' : ''}
      `;
      emission += `totalEmissiveRadiance += mix(atelierFireTint, atelierFireHot, smoothstep(.08, .8, flame.r))
        * (.4 + flame.r * 2.) * ${effect.fireOnly ? '1.0' : 'flame.a * fireMask'} * atelierFlipbook.w;\n`;
    } else if (effect.fireOnly) surface += 'diffuseColor.a = 0.0;\n';
    Object.assign(shader.uniforms, state.uniforms);
    shader.vertexShader = 'varying vec2 vAtelierFxUV;\n' + shader.vertexShader.replace(
      '#include <uv_vertex>', '#include <uv_vertex>\nvAtelierFxUV = uv;');
    shader.fragmentShader = declarations + shader.fragmentShader
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>\n${surface}`)
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>\n${emission}`);
  }

  return {update, compile, flags: material => states.get(material)?.flags || ''};
}
