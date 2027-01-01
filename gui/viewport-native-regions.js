// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import { addColourRegionHelp } from './viewport-colour-help.js';

const regionIndex = name => Number(/^Region\s+([1-7])\s*-\s*ColorA$/i.exec(name)?.[1]) || 0;
const nativeKey = info => JSON.stringify([info.game_rel, info.textures.DyeingTexture, info.textures.BaseColor, info.dye_ver]);
const assetKey = path => String(path || '').toLowerCase().replaceAll('\\', '/');

export function nativeRegionRows(info, decoded) {
  const mask = assetKey(info.textures?.DyeingTexture), diffuse = assetKey(info.textures?.BaseColor);
  if (!decoded?.dyeable || !mask || !diffuse || mask !== assetKey(decoded.mask) || diffuse !== assetKey(decoded.diffuse)) return null;
  return (info.colors || []).map((colour, index) => ({index, id:regionIndex(colour.name)}))
    .filter(({id}) => id && Number(decoded.used?.[id]) > 0)
    .sort((a,b) => a.id - b.id);
}

export function createNativeRegions(api) {
  const cache = new Map();
  let scope, job = null;
  function clear(preserveWarm = false) {
    if (preserveWarm && job?.warm) return;
    job?.controller.abort();
    cancelAnimationFrame(job?.frame);
    job = null;
  }
  function owns(info) {
    return !!(info?.dyeable && info.game_rel && info.textures?.DyeingTexture && info.textures?.BaseColor);
  }
  function sourceLoaded(name, info, warm = false) {
    if (scope !== api.scope()) {
      clear(); cache.clear(); scope = api.scope();
    }
    if (!owns(info) || info.dye_off || !api.sourceReady(name, info)) { clear(); return; }
    const key = nativeKey(info);
    if (job?.key === key && job.name === name) { job.warm = job.warm && warm; return; }
    clear();
    if (cache.has(key)) return;
    const current = job = {key,name,warm,controller:new AbortController(),frame:0};
    current.frame = requestAnimationFrame(() => {
      current.frame = requestAnimationFrame(async () => {
        if (job !== current || !api.sourceReady(name, info)) { if (job === current) job = null; return; }
        let rows = null;
        try {
          const response = await api.fetch('/api/dye_info?game_rel=' + encodeURIComponent(info.game_rel), {signal:current.controller.signal});
          if (response.ok) rows = await response.json();
        } catch { /* Native mapping unavailable: retain exact shader controls below. */ }
        if (job !== current || !api.sourceReady(name, info)) return;
        job = null;
        cache.set(key, rows);
        if (api.selected(name)) api.rebuild();
      });
    });
  }

  function section(name, info, colourField) {
    if (!owns(info)) return null;
    const key = nativeKey(info);
    const cached = !info.dye_off && scope === api.scope() ? cache.get(key) : undefined;
    const value = cached === undefined ? undefined : nativeRegionRows(info, cached);
    const node = document.createElement('section'); node.className = 'vp-recolour vp-native-colour-regions';
    node.setAttribute('aria-label', 'Colour regions');
    const heading = document.createElement('div'); heading.className = 'vp-recolour-heading';
    const title = document.createElement('h4'); title.textContent = 'Colour regions'; heading.append(title);
    node.append(heading, addColourRegionHelp(heading, 'native'));
    const summary = document.createElement('p'); summary.className = 'vp-inspector-hint';
    if (info.dye_off) {
      summary.textContent = 'Dyeing is off. Turn it back on in the full material editor to see region colours.';
    } else if (value === undefined) {
      summary.textContent = api.sourceReady(name, info) ? 'Reading the native Colour ID map.' : 'Waiting for the native Colour ID preview.';
    } else if (!value) {
      summary.textContent = 'The Colour ID map could not be verified. Shader colours are available below.';
    } else if (!value.length) {
      summary.textContent = 'This Colour ID map has no matching editable dye regions.';
    } else {
      summary.textContent = 'From the native Colour ID map. Saves material colours, not the mask texture.';
      title.dataset.colourRegionsTarget = '';
    }
    node.append(summary);
    for (const {index,id} of value || []) {
      const row = colourField(info.colors[index], 'Region ' + id + ' colour');
      if (row) row.dataset.dyeRegion = String(id);
      node.append(row);
    }
    return {node, indices:new Set((value || []).map(({index}) => index))};
  }
  return {section, sourceLoaded, clear, owns};
}
