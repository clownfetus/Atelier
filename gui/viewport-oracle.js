// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Read-only inspection of one explicitly selected material. The same viewport
// fields and full editor still own every draft, save, undo and discard.
import * as THREE from 'three';
import {loadOracleSurface, studioLayers} from './viewport-oracle-render.js';

const labels = {base:'Base colour', specular:'Specular tint', glow:'Static glow', normal:'Tangent normal',
  metallic:'Metallic', roughness:'Roughness', specularLevel:'Specular level', occlusion:'Ambient occlusion',
  eye:'Eye colour',
  cutout:'Cutout mask', studio:'Studio lighting'};
const oracleHint = 'Find what changes a colour';
const viewHints = {
  base:'The colour before light and shadow.',
  studio:'The model is lit. The picked colour is shown before lighting.',
  eye:'Eye colour seen straight on, before lighting.',
  glow:'Light the material adds on its own, before effects.',
  specular:'The colour of reflections.',
  specularLevel:'How strong reflections are.',
  metallic:'Lighter areas behave more like metal.',
  roughness:'Lighter areas scatter more light. Shown from the front.',
  normal:'The colours encode which way surface details tilt.',
  occlusion:'Darker areas receive less indirect light.',
  cutout:'The mask helps decide which parts show through. Effects can also change visibility.',
};
const regionColours = {ColorA:'Dye A', ColorB:'Dye B', ColorGChannel:'Green mask dye', ColorBChannel:'Blue mask dye'};
const controls = {
  HSV:'Hue, saturation and brightness', CutoutHSV:'Highlight colour', UseHighlight:'Use highlights',
  CutoutRangeLow:'Highlight start', CutoutRangeHigh:'Highlight end', BaseTint:'Overall tint',
  EmissiveColor:'Glow colour', EmissiveStrength:'Glow strength', BaseGlowPower:'Base glow strength',
  BaseGlowColor:'Base glow colour', NormalIntensity:'Surface detail', AOIntensity:'Shadow strength',
  SpecularMultiplier:'Reflection strength', IrisBaseColorMulti:'Iris tint', ScleraTint:'Whites of the eyes',
  IrisUVRadius:'Iris size', PupilShiftX:'Pupil position across', PupilShiftY:'Pupil position up and down',
  PupilScale:'Pupil size', ScleraScale:'Scale of the eye whites',
};
function explainControl(key) {
  const match = /^(Region [1-7]) - (.+)$/.exec(key);
  const field = match?.[2] || key;
  const label = regionColours[field] || controls[field] || field.replace(/([a-z])([A-Z])/g, '$1 $2');
  return {label, region:match?.[1], dye:regionColours[field] && field};
}
function explainDyes(rows) {
  // A filtered mask can mix regions. Include only colours that responded.
  const groups = new Map();
  for (const {region, dye} of rows) {
    if (!region || !dye) continue;
    if (!groups.has(region)) groups.set(region, new Set());
    groups.get(region).add(dye);
  }
  return [...groups].sort().map(([name, dyes]) => {
    const parts = [];
    if (dyes.has('ColorA')) parts.push('dye A');
    if (dyes.has('ColorB')) parts.push('dye B');
    if (dyes.has('ColorGChannel')) parts.push('the green mask');
    if (dyes.has('ColorBChannel')) parts.push('the blue mask');
    const last = parts.pop();
    return parts.length ? name + ' mixes ' + parts.join(', ') + ' and ' + last + ' here.'
      : name + ' uses ' + last + ' here.';
  }).join(' ');
}
const short = n => Number(n.toFixed(4)).toString();
const hex = (rgb, data) => '#' + new THREE.Color(...rgb)
  .getHexString(data ? THREE.LinearSRGBColorSpace : THREE.SRGBColorSpace).toUpperCase();
function element(tag, text, className) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}
function swatch(colour) {
  const chip = element('span', '', 'vp-oracle-swatch');
  chip.style.backgroundColor = colour;
  chip.title = colour.toUpperCase();
  chip.setAttribute('aria-hidden', 'true');
  return chip;
}

export function createShaderOracle(api) {
  let active = null;
  function clear() {
    const previous = active;
    active = null;
    previous?.stop();
    previous?.node.remove();
  }
  function attach(host, name, info) {
    const valid = info && info.shader_oracle && info.edit_revision && api.verified(info)
      && !info.preview_game_rel && !info.preview_hidden && !info.hidden;
    if (!valid || !active?.matches(name, info)) clear();
    if (!valid) return;
    active ||= panel(name, info);
    host.append(active.node);
    return active.node;
  }

  function panel(name, info) {
    const revision = info.edit_revision, stamp = api.stamp();
    const node = element('details', '', 'vp-oracle');
    const summary = element('summary');
    const icon = element('i');
    icon.dataset.lucide = 'pipette';
    icon.setAttribute('aria-hidden', 'true');
    const summaryValue = element('span', oracleHint);
    summary.append(icon, element('strong', 'Shader Oracle'), summaryValue);
    const status = element('p');
    status.setAttribute('role', 'status');
    const paused = element('p', 'Preview paused. Return to the edited model with Studio lighting and finish any paint preview to resume.');
    const retry = element('button', 'Try again', 'btn btn-small');
    retry.type = 'button';
    const body = element('div', '', 'vp-oracle-body');
    const select = element('select');
    const view = element('label', 'Show', 'vp-oracle-view');
    select.setAttribute('aria-label', 'Show on the model');
    view.append(select);
    const caption = element('p', '', 'vp-oracle-guide');
    const result = element('div', '', 'vp-oracle-result');
    const modeHint = element('p', '', 'vp-oracle-context');
    const inputs = element('details', '', 'vp-oracle-inputs');
    const inputValues = element('div');
    const points = element('form');
    const coordinates = ['U', 'V', 'U1', 'V1'].map(axis => {
      const label = element('label', axis);
      const field = element('input');
      field.type = 'number'; field.step = 'any'; field.value = '0.5'; field.required = true;
      field.min = '-1024'; field.max = '1024';
      label.append(field); points.append(label);
      return field;
    });
    points.append(element('button', 'Sample', 'btn btn-small'));
    inputs.append(element('summary', 'Technical details'), element('p', 'Sample a precise point using texture coordinates.'),
      points, inputValues);
    body.append(caption, view, modeHint, result, inputs);
    node.append(summary, status, retry, paused, body);
    paused.hidden = body.hidden = retry.hidden = true;
    const cache = new Map();
    let controller, recipe, output, surface, frame, point = null, secondary = null, draftKey, studio, dual;
    const matches = (n, entry) => name === n && entry === info && revision === info.edit_revision && stamp === api.stamp();
    const current = () => active?.node === node && node.open && node.isConnected && matches(name, info) && api.current(name, info);

    function stop(keepMaps = false) {
      controller?.abort();
      controller = null;
      cancelAnimationFrame(frame); frame = 0;
      surface?.dispose(); surface = null;
      if (!keepMaps) {
        cache.forEach(map => map.dispose());
        cache.clear();
      }
      paused.hidden = retry.hidden = true;
      body.hidden = !keepMaps;
      result.replaceChildren();
      inputValues.replaceChildren();
      caption.textContent = modeHint.textContent = '';
      inputs.hidden = true;
      summaryValue.textContent = oracleHint;
      api.invalidate();
    }
    function failed(message) {
      stop();
      status.textContent = message + ' The standard preview is still available.';
      retry.hidden = false;
    }
    async function open(changeOnly = false) {
      stop(changeOnly);
      if (!current()) return;
      controller = new AbortController();
      const {signal} = controller;
      status.textContent = 'Finding the settings for this part…';
      try {
        if (!changeOnly) {
          const response = await api.fetch('/api/shader_oracle', {
            method:'POST', signal, headers:{'Content-Type':'application/json'},
            body:JSON.stringify({game_rel:info.game_rel, edit_revision:revision}),
          });
          const data = await response.json();
          if (signal.aborted || !current()) return;
          if (!response.ok || !data.ok) return failed(data.reason || 'This material is unavailable.');
          if (data.schema !== 1 || data.game_rel !== info.game_rel || data.edit_revision !== revision
              || !data.outputs?.length) return failed('The material selection changed.');
          if (!api.hasUV1?.(name)) {
            data.outputs = data.outputs.filter(row => !row.inputs.some(input => input.uv === 1));
            if (!data.outputs.length) return failed('This surface needs a second UV set.');
          }
          recipe = data;
          select.replaceChildren(...data.outputs.map(row => new Option(labels[row.name], row.name)));
          if (studioLayers(data.outputs)) select.add(new Option(labels.studio, 'studio'), 1);
          view.hidden = select.length < 2;
        }
        studio = select.value === 'studio' ? studioLayers(recipe.outputs) : null;
        output = studio ? studio[0] : recipe.outputs.find(row => row.name === select.value);
        dual = output.inputs.some(row => row.uv === 1);
        points.classList.toggle('vp-oracle-dual', dual);
        for (const field of coordinates.slice(2)) field.parentElement.hidden = field.disabled = !dual;
        const bindings = (studio || [output]).flatMap(row => row.inputs);
        if (bindings.some(row => !row.custom && !row.neutral && info.tex_ver?.[row.path] && info.tex_ver[row.path] !== row.version)) {
          return failed('The source texture changed. Reload the model.');
        }
        status.textContent = 'Reading source textures…';
        const loaded = await loadOracleSurface({renderer:api.renderer(), fetch:api.fetch, output, signal,
          shader:output.shader, studio, cache});
        if (signal.aborted || !current()) { loaded.dispose(); return; }
        surface = loaded;
        body.hidden = inputs.hidden = false;
        summaryValue.textContent = view.hidden ? labels[select.value] : '';
        status.textContent = '';
        draftKey = null;
        refresh(true);
      } catch (error) {
        if (!signal.aborted && current()) failed(error.message || 'This output is unavailable.');
      }
    }

    function showPixel(sample) {
      const {pixel, changes} = sample;
      const title = element('div', '', 'vp-oracle-pixel');
      const value = output.data && output.name !== 'normal' ? short(pixel[0]) : hex(pixel, output.data);
      const kind = output.data ? labels[output.name] : 'Picked colour';
      title.append(swatch(hex(pixel, output.data)), element('strong', kind), element('code', value));
      title.title = (output.data ? 'Encoded RGB ' : 'Linear RGB ') + pixel.map(short).join(', ');
      const moreOpen = result.querySelector('details')?.open;
      result.replaceChildren(title);
      const rows = changes.map(effect => {
        const key = effect.name, parameter = output.parameters[key];
        const vector = Array.isArray(parameter.value);
        const fields = vector ? info.colors : info.scalars;
        const editable = parameter.source === info.game_rel && fields?.filter(row => row.name === key).length === 1;
        return {...explainControl(key), effect, vector, parameter, editable};
      });
      const dyeNote = output.palette && explainDyes(rows);
      if (dyeNote) result.append(element('p', dyeNote, 'vp-oracle-dyes'));
      const edit = rows.filter(row => row.editable);
      // Show editable dyes first. Within a group preserve the measured order of influence.
      edit.sort((a,b) => Number(!!b.dye) - Number(!!a.dye));
      const item = ({label, region, dye, effect, parameter, vector, editable}) => {
        const row = element('li');
        const action = element(editable ? 'button' : 'span');
        const key = effect.name;
        if (dye && vector) {
          // Input colours use the editor's HDR display curve. The picked
          // pixel above is the actual output of the selected shader.
          const dyeColour = api.edits(name)?.[key] ?? parameter.value;
          action.append(swatch(api.colourHex?.(dyeColour) ?? hex(dyeColour, false)));
        }
        action.append(element('span', label, 'vp-oracle-setting'));
        if (region) action.append(element('small', region));
        if (editable) {
          action.type = 'button';
          action.title = 'Go to ' + key;
          action.setAttribute('aria-label', 'Edit ' + label + (region ? ' in ' + region : ''));
          action.addEventListener('click', () => { if (current()) api.jump(name, key, vector); });
        } else {
          action.title = parameter.source || 'Material default';
          action.append(element('small', parameter.origin === 'default' ? 'Default' : 'Inherited'));
        }
        row.append(action);
        return row;
      };
      if (edit.length) {
        result.append(element('h4', 'Choose a setting to edit'));
        const list = element('ul');
        list.append(...edit.slice(0,3).map(item));
        result.append(list);
      } else if (rows.length) {
        result.append(element('p', 'These settings come from another material or its defaults.'));
      } else {
        result.append(element('p', output.name === 'cutout' ? 'This value comes from the red channel of the mask.'
          : 'None of the settings tested changed this spot. Try a different spot.'));
      }
      const others = [...edit.slice(3), ...rows.filter(row => !row.editable)];
      if (others.length) {
        const group = element('details'), list = element('ul');
        group.open = Boolean(moreOpen);
        list.append(...others.map(item));
        group.append(element('summary', (edit.length ? 'Other settings' : 'Source settings') + ' (' + others.length + ')'), list);
        result.append(group);
      }
      const details = output.inputs.map((binding, i) => {
        const source = binding.neutral ? 'Neutral mask' : (binding.custom ? 'Custom · ' : '') + binding.path.split('/').pop();
        const line = element('p', binding.name + ' · ' + source);
        line.append(element('code', sample.inputs[i].map(short).join(' / ')));
        line.title = binding.path + ' · ' + (binding.srgb ? 'sRGB' : 'Linear') + (binding.nearest ? ' · Nearest' : ' · Bilinear');
        return line;
      });
      if (rows.length) {
        details.push(element('h4', 'Test results'), element('p', 'Each test changes one value temporarily. Your settings stay the same.'));
        for (const {effect, vector} of rows) {
          const channels = effect.name.endsWith('HSV') ? 'HSVA' : 'RGBA';
          const channel = vector ? ' · ' + channels[effect.channel] : '';
          const line = element('p', effect.name + channel);
          const after = output.data && output.name !== 'normal' ? short(effect.colour[0]) : hex(effect.colour, output.data);
          line.append(element('code', short(effect.from) + ' → ' + short(effect.value) + ' gives ' + after));
          details.push(line);
        }
      }
      inputValues.replaceChildren(element('h4', 'Texture samples'),
        element('p', 'Linear RGBA · ' + (dual ? 'UV0 and UV1' : output.mapped ? 'Adjusted coordinates' : 'UV0') + ' · mip 0'),
        ...details, element('code', 'SM6 · ' + output.shader.slice(0, 12) + (output.name === 'cutout'
          ? ' · Depth cutoff ' + short(output.threshold) : ' · Target ' + output.target)));
    }
    function refresh(force = false) {
      if (!surface || !current()) return;
      const draft = api.edits(name) || {};
      const key = JSON.stringify(draft);
      if (!force && key === draftKey) return;
      draftKey = key;
      try {
        surface.update(draft);
        api.invalidate();
        const part = api.label?.(name) || 'this part';
        caption.textContent = point ? 'Click another spot on ' + part + ' to check it.'
          : 'Click a spot on ' + part + ' to see which settings change it. Picking a spot won’t edit it.';
        const state = Object.keys(draft).length ? 'Using your unsaved edits. ' : output.inputs.some(row => row.neutral)
          ? 'Dye is off. ' : '';
        modeHint.textContent = state + viewHints[select.value];
        if (!point) { result.replaceChildren(); inputValues.replaceChildren(); return; }
        if (dual && !secondary) {
          result.replaceChildren(element('p', 'Click a point on the mesh or enter both UV pairs.'));
          inputValues.replaceChildren();
          return;
        }
        cancelAnimationFrame(frame);
        frame = requestAnimationFrame(() => {
          if (!surface || !current()) return;
          try { showPixel(surface.sample({x:point[0], y:point[1]}, secondary)); }
          catch { failed('WebGL could not read this pixel.'); }
        });
      } catch { failed('A material value is unavailable.'); }
    }
    function pick(uv, uv1) {
      if (!Number.isFinite(uv?.x) || !Number.isFinite(uv?.y)) return;
      point = [uv.x, uv.y];
      secondary = Number.isFinite(uv1?.x) && Number.isFinite(uv1?.y) ? {x:uv1.x, y:uv1.y} : null;
      const values = [...point, secondary?.x, secondary?.y];
      coordinates.forEach((field, i) => {
        field.value = values[i] == null ? '' : String(Number(values[i].toFixed(7)));
      });
      refresh(true);
    }
    points.addEventListener('submit', event => {
      event.preventDefault();
      pick({x:coordinates[0].valueAsNumber, y:coordinates[1].valueAsNumber},
        dual ? {x:coordinates[2].valueAsNumber, y:coordinates[3].valueAsNumber} : null);
    });
    retry.addEventListener('click', () => { summary.focus(); open(); });
    node.addEventListener('toggle', () => { if (node.open) open(); else stop(); });
    select.addEventListener('change', () => open(true));
    return {
      node, matches, stop, pick, refresh,
      check() {
        if (surface && !surface.valid()) failed('WebGL could not draw this output.');
      },
      render(enabled) {
        if (!surface || !current()) return null;
        if (paused.hidden !== enabled) paused.hidden = enabled;
        return enabled ? material => material.name === name && api.owns(name, material) ? surface.material(material) : null : null;
      },
      dismiss(focus = true) {
        if (!node.open) return false;
        node.open = false;
        if (focus) summary.focus();
        return true;
      },
    };
  }
  return {attach, clear, pick:(uv, uv1) => active?.pick(uv, uv1), refresh:() => active?.refresh(),
    check:() => active?.check(),
    render:enabled => active?.render(enabled), dismiss:focus => active?.dismiss(focus)};
}
