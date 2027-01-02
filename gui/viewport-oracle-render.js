// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// One sampling function for the visible mesh and the small counterfactual render.
// Keep all maps private. The ordinary viewer may already have composited or
// premultiplied its copy of a texture, losing the mask channels at alpha zero.
import * as THREE from 'three';

async function loadMap(fetch, input, signal) {
  if (input.neutral) {
    // The exporter stages a uniform RGBA-zero mask. A single texel is sufficient.
    const mask = new THREE.DataTexture(new Uint8Array(4), 1, 1);
    mask.needsUpdate = true;
    return mask;
  }
  const route = input.custom ? '/api/material_custom_texture/preview?' : '/api/texture_png?';
  const query = new URLSearchParams({game_rel:input.custom ? input.owner : input.path, rgba:'1', oracle_version:input.version});
  if (input.custom) query.set('slot', input.name);
  const response = await fetch(route + query, {signal});
  if (!response.ok) throw Error('The source texture is unavailable or changed. Reload the model.');
  const width = Number(response.headers.get('X-Atelier-Width'));
  const height = Number(response.headers.get('X-Atelier-Height'));
  if (width !== input.width || height !== input.height) throw Error('The texture size differs from the cooked material.');
  const data = new Uint8Array(await response.arrayBuffer());
  signal.throwIfAborted();
  if (data.length !== width * height * 4) throw Error('Incomplete texture.');
  const map = new THREE.DataTexture(data, width, height);
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  map.magFilter = map.minFilter = input.nearest ? THREE.NearestFilter : THREE.LinearFilter;
  map.colorSpace = input.srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  map.needsUpdate = true;
  return map;
}

// A zero and a one exercise clamps and switches. A smaller step also tests
// periodic inputs such as hue, where a whole turn can leave the pixel unchanged.
export function probePlan(output) {
  const stride = Math.max(4, Math.ceil(output.lanes.length / 4) * 4);
  const controls = new Map();
  output.lanes.forEach(([name, channel], index) => {
    const key = JSON.stringify([name, channel]);
    if (!controls.has(key)) controls.set(key, {name, channel, indices:[]});
    controls.get(key).indices.push(index);
  });
  const tests = [...controls.values()].flatMap(control =>
    [0, 1, null].map(to => ({...control, to})));
  const rows = new Float32Array(stride * (tests.length + 1));
  const values = rows.subarray(0, stride);
  function update(draft = {}) {
    output.lanes.forEach(([key, channel], index) => {
      const param = output.parameters[key];
      const value = Object.hasOwn(draft, key) ? draft[key] : param.value;
      values[index] = typeof value === 'number' ? value : value[channel];
      if (!Number.isFinite(values[index])) throw Error('Invalid shader parameter.');
    });
    tests.forEach((test, i) => {
      const base = (i + 1) * stride;
      rows.set(values, base);
      const from = values[test.indices[0]];
      test.value = test.to ?? from + .125;
      for (const index of test.indices) rows[base + index] = test.value;
    });
  }
  update();
  return {stride, values, rows, tests, update};
}

function results(data, width, plan, scale) {
  const rgb = i => Array.from(data.subarray(i, i + 3), value => value / scale);
  if (data[3] !== scale) throw Error('WebGL could not evaluate this output.');
  const pixel = rgb(0), changes = new Map();
  if (!pixel.every(Number.isFinite)) throw Error('The shader returned an invalid colour.');
  plan.tests.forEach(({name, channel, value}, i) => {
    const offset = (i + 1) * width * 4;
    // Invalid preshader tests leave the target's cleared alpha at zero.
    if (data[offset + 3] !== scale) return;
    const colour = rgb(offset);
    const delta = Math.max(...colour.map((v, c) => Math.abs(v - pixel[c])));
    if (Number.isFinite(delta) && delta > 1e-5 && delta > (changes.get(name)?.delta || 0)) {
      changes.set(name, {name, channel, value, colour, delta, from:plan.values[plan.tests[i].indices[0]]});
    }
  });
  const inputs = Array.from({length:width - 1}, (_, i) =>
    Array.from(data.subarray(4 + i * 4, 8 + i * 4), value => value / scale));
  return {pixel, inputs, changes:[...changes.values()].sort((a, b) => b.delta - a.delta)};
}

function inspector(renderer, expression, textures, plan, output) {
  const {inputs, mapped} = output;
  const height = plan.tests.length + 1, width = textures.length + 1;
  const full = renderer.extensions.has('EXT_color_buffer_float');
  const type = full ? THREE.FloatType : THREE.UnsignedByteType;
  const read = full ? new Float32Array(width * height * 4) : new Uint8Array(width * height * 4);
  const target = new THREE.WebGLRenderTarget(width, height, {type, depthBuffer:false,
    minFilter:THREE.NearestFilter, magFilter:THREE.NearestFilter});
  const rows = new THREE.DataTexture(plan.rows, plan.stride / 4, height, THREE.RGBAFormat, THREE.FloatType);
  const uv = new THREE.Vector4();
  const second = inputs.some(input => input.uv === 1);
  // Dependent reads may shift UVs in response to a control or an earlier
  // texel. Record the samples from the evaluated graph in that case.
  const sampleInputs = textures.map(([name], i) => {
    const sample = mapped ? `oracleSamples[${i}]`
      : `textureLod(${name}, oraclePoint.${inputs[i].uv ? 'zw' : 'xy'}, 0.0)`;
    return `if (int(gl_FragCoord.x) == ${i+1}) { gl_FragColor = ${sample}; return; }`;
  }).join('\n');
  const material = new THREE.ShaderMaterial({
    defines:{ORACLE_PROBE:1},
    uniforms:{...Object.fromEntries(textures), oracleRows:{value:rows}, oraclePoint:{value:uv}},
    vertexShader:'void main() { gl_Position = vec4(position.xy, 0.0, 1.0); }',
    fragmentShader:expression + `
      uniform vec4 oraclePoint;
      void main() {
        ${mapped ? 'vec3 colour = oracleAt(oraclePoint);' : ''}
        ${sampleInputs}
        gl_FragColor = vec4(${mapped ? 'colour' : 'oracleAt(oraclePoint)'}, 1.0);
      }`,
    blending:THREE.NoBlending, toneMapped:false, depthWrite:false, depthTest:false,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), material);
  mesh.frustumCulled = false;
  const scene = new THREE.Scene(), camera = new THREE.Camera();
  scene.add(mesh);
  return {
    sample(point, uv1) {
      if (second && !uv1) throw Error('This pixel needs two sets of texture coordinates.');
      uv.set(point.x, point.y, uv1?.x || 0, uv1?.y || 0);
      rows.needsUpdate = true;
      const previous = renderer.getRenderTarget(), alpha = renderer.getClearAlpha();
      const clear = renderer.getClearColor(new THREE.Color());
      try {
        renderer.setRenderTarget(target);
        renderer.setClearColor(0, 0);
        renderer.clear();
        renderer.render(scene, camera);
        read.fill(0);
        renderer.readRenderTargetPixels(target, 0, 0, width, height, read);
      } finally {
        renderer.setClearColor(clear, alpha);
        renderer.setRenderTarget(previous);
      }
      return results(read, width, plan, full ? 1 : 255);
    },
    dispose() { target.dispose(); rows.dispose(); material.dispose(); mesh.geometry.dispose(); },
  };
}

// Feed the independently verified channels into Model Studio's PBR lighting.
// UE scene lighting and time-dependent effects are deliberately outside this pass.
export function studioLayers(outputs) {
  const roles = ['base', 'normal', 'metallic', 'roughness', 'occlusion', 'specularLevel', 'glow'];
  const layers = roles.map(name => outputs.find(output => output.name === name));
  return layers.every(Boolean) ? layers : null;
}

function studioShader(layers, plans, textures, indices) {
  const uniforms = Object.fromEntries(textures);
  let code = textures.map(([name]) => 'uniform highp sampler2D ' + name + ';').join('\n') + '\n';
  const expr = {};
  layers.forEach((row, i) => {
    const prefix = 'layer' + i + '_';
    // Each generated function has a private uniform table. Reuse the same raw
    // texture wherever multiple outputs read a given asset.
    code += row.glsl.replace(/\b(uOracle|oraSat|oracleColour)\b/g, prefix + '$1') + '\n';
    uniforms[prefix + 'uOracle'] = {value:plans[i].values};
    const args = indices[i].map(n => 'textureLod(oracleTex' + n + ', vOracleUV, 0.0)');
    if (row.camera) args.push('oracleView');
    expr[row.name] = prefix + 'oracleColour(' + args.join(',') + ')';
  });
  const map = name => textures[indices[layers.findIndex(row => row.name === name)][0]][1].value;
  return source => {
    const material = new THREE.MeshPhysicalMaterial({side:source.side, transparent:source.transparent,
      opacity:source.opacity, alphaMap:source.alphaMap, alphaTest:source.alphaTest, depthWrite:source.depthWrite,
      normalMap:map('normal'), aoMap:map('occlusion')});
    material.normalScale.set(1, -1);
    material.onBeforeCompile = stage => {
      Object.assign(stage.uniforms, uniforms);
      stage.vertexShader = 'varying vec2 vOracleUV;\n' + stage.vertexShader.replace(
        '#include <uv_vertex>', '#include <uv_vertex>\n vOracleUV = uv;');
      const normal = THREE.ShaderChunk.normal_fragment_maps.replace('texture2D( normalMap, vNormalMapUv ).xyz', expr.normal);
      const ambient = THREE.ShaderChunk.aomap_fragment.replace('texture2D( aoMap, vAoMapUv ).r', expr.occlusion + '.r');
      const physical = THREE.ShaderChunk.lights_physical_fragment.replace(
        'float specularIntensityFactor = specularIntensity;', 'float specularIntensityFactor = 2.0 * ' + expr.specularLevel + '.r;');
      stage.fragmentShader = 'varying vec2 vOracleUV;\n' + code + stage.fragmentShader
        .replace('#include <map_fragment>', 'diffuseColor.rgb = ' + expr.base + ';')
        .replace('#include <roughnessmap_fragment>', '')
        .replace('#include <metalnessmap_fragment>', 'float metalnessFactor = ' + expr.metallic + '.r;')
        .replace('#include <normal_fragment_begin>', `#include <normal_fragment_begin>
          // Transform the camera ray into the same DirectX tangent frame as the normal sample.
          vec3 oracleEye = isOrthographic ? vec3(0., 0., 1.) : normalize(vViewPosition);
          vec3 oracleView = (oracleEye * tbn) * vec3(-1., 1., -1.);
          oracleView = dot(oracleView, oracleView) > 1e-10 ? normalize(oracleView) : vec3(0., 0., -1.);
          float roughnessFactor = ${expr.roughness}.r;`)
        .replace('#include <normal_fragment_maps>', normal)
        .replace('#include <emissivemap_fragment>', 'totalEmissiveRadiance = ' + expr.glow + ';')
        .replace('#include <lights_physical_fragment>', physical)
        .replace('#include <aomap_fragment>', ambient);
    };
    material.customProgramCacheKey = () => 'atelier-oracle-studio-' + layers[0].shader;
    return material;
  };
}

export async function loadOracleSurface({renderer, fetch, output, signal, shader, studio = null, cache = null}) {
  const maps = [], surfaces = new Map(), sources = new Map();
  const layers = studio || [output];
  let probe;
  function dispose() {
    if (!cache) maps.forEach(map => map.dispose());
    surfaces.forEach(mat => mat.dispose());
    probe?.dispose();
  }
  try {
    const indices = [];
    for (const layer of layers) {
      const bindings = [];
      for (const input of layer.inputs) {
        const key = JSON.stringify([input.path, input.version, input.nearest, input.srgb]);
        if (!sources.has(key)) {
          if (Math.max(input.width, input.height) > renderer.capabilities.maxTextureSize) throw Error('Texture too large for WebGL.');
          const map = cache?.get(key) || await loadMap(fetch, input, signal);
          if (signal.aborted && !cache?.has(key)) map.dispose();
          signal.throwIfAborted();
          cache?.set(key, map);
          sources.set(key, maps.length);
          maps.push(map);
        }
        bindings.push(sources.get(key));
      }
      indices.push(bindings);
    }
    signal.throwIfAborted();
    const textures = maps.map((map, index) => ['oracleTex' + index, {value:map}]);
    const second = output.inputs.some(input => input.uv === 1);
    const samples = output.mapped ? [...indices[0].map(i => 'oracleTex' + i), 'coord.xy'] : indices[0].map((i, j) =>
      'textureLod(oracleTex' + i + ', coord.' + (output.inputs[j].uv ? 'zw' : 'xy') + ', 0.0)');
    if (output.camera) samples.push('vec3(0., 0., -1.)');
    const primary = indices[0].map(i => textures[i]);
    const expression = [...new Set(primary)].map(([name]) => 'uniform highp sampler2D ' + name + ';').join('\n') +
      '\n' + output.glsl + '\nvec3 oracleAt(vec4 coord) { return oracleColour(' + samples.join(', ') + '); }\n';
    const plans = layers.map(probePlan), plan = plans[0];
    const lit = studio && studioShader(layers, plans, textures, indices);
    probe = inspector(renderer, expression, primary, plan, output);
    // Check compilation and readback before ever substituting the standard preview.
    probe.sample({x:.5, y:.5}, {x:.5, y:.5});
    function material(source) {
      if (lit && !surfaces.has(source)) surfaces.set(source, lit(source));
      if (!surfaces.has(source)) {
        // Keep Three's own morph, skinning and output colour-space stages.
        const surface = new THREE.MeshBasicMaterial({side:source.side, toneMapped:false, fog:false,
          transparent:source.transparent, opacity:source.opacity, alphaMap:output.name === 'cutout' ? null : source.alphaMap,
          alphaTest:output.name === 'cutout' ? 0 : source.alphaTest, depthWrite:source.depthWrite});
        surface.onBeforeCompile = stage => {
          Object.assign(stage.uniforms, Object.fromEntries(textures), {uOracle:{value:plan.values}});
          const extra = second ? '#ifndef USE_UV1\nattribute vec2 uv1;\n#endif\n' : '';
          const pair = second ? 'vec4(uv, uv1)' : 'vec4(uv, 0.0, 0.0)';
          stage.vertexShader = extra + 'varying vec4 vOracleUV;\n' + stage.vertexShader.replace(
            '#include <uv_vertex>', '#include <uv_vertex>\n vOracleUV = ' + pair + ';');
          stage.fragmentShader = 'varying vec4 vOracleUV;\n' + expression + stage.fragmentShader.replace(
            '#include <map_fragment>', 'diffuseColor.rgb = oracleAt(vOracleUV);');
          // Display encoded normal channels and scalar values as data without a second transfer curve.
          if (output.data) stage.fragmentShader = stage.fragmentShader.replace('#include <colorspace_fragment>', '');
        };
        surface.customProgramCacheKey = () => 'atelier-oracle-' + shader + '-' + output.name;
        surfaces.set(source, surface);
      }
      return surfaces.get(source);
    }
    function valid() {
      // The full mesh can still hit a driver limit after the simpler point
      // probe succeeds. Three keeps link diagnostics on the material's variants.
      for (const mat of surfaces.values()) {
        const programs = renderer.properties.get(mat).programs;
        if (programs) for (const program of programs.values()) {
          if (program.diagnostics?.runnable === false) return false;
        }
      }
      return true;
    }
    return {dispose, material, valid, update:draft => plans.forEach(p => p.update(draft)), sample:probe.sample};
  } catch (error) {
    dispose();
    throw error;
  }
}
