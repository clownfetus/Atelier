// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// UV X-Ray is CPU-only and loaded on demand. Geometry and shared Three textures remain borrowed.
import * as THREE from 'three';
import {verifiedBinding} from './assembly-data.js';
import {hasShadowUV} from './viewport-materials.js';

const $ = id => document.getElementById(id);
const mapSlots = {basecolor:'map', emissive:'emissiveMap', opacity:'alphaMap', normal:'normalMap', orm:'roughnessMap'};
const attributeName = channel => channel === 0 ? 'uv' : `uv${channel}`;

export function uvChannels(geometry) {
  return Object.keys(geometry?.attributes || {}).filter(name => /^uv(?:[1-9]\d*)?$/.test(name))
    .map(name => name === 'uv' ? 0 : Number(name.slice(2))).sort((a,b) => a-b);
}

export function uvSection(surface) {
  const geometry = surface.object.geometry;
  const count = geometry.index?.count ?? geometry.attributes.position?.count ?? 0;
  let start = 0, end = count, section = null;
  // Three ignores groups for a single material. With an array, inspect only the hit group,
  // including when several separate groups happen to share the same material index.
  if (Array.isArray(surface.object.material)) {
    section = geometry.groups.findIndex(group => group.materialIndex === surface.face?.materialIndex
      && surface.faceIndex * 3 >= group.start && surface.faceIndex * 3 < group.start + group.count);
    if (section < 0) throw Error('The clicked triangle could not be matched to a material section.');
    const group = geometry.groups[section]; start = group.start; end = Math.min(count, start + group.count);
  }
  start = Math.max(start, geometry.drawRange.start);
  end = Math.min(end, geometry.drawRange.start + geometry.drawRange.count);
  if (!Number.isInteger(start) || !Number.isInteger(end) || start % 3 || end % 3 || end <= start)
    throw Error('This section does not contain a supported triangle layout.');
  return {start, end, section};
}

export function uvPoint(surface, channel) {
  const uv = surface.object.geometry.getAttribute(attributeName(channel)), face = surface.face, weights = surface.barycoord;
  if (!uv || !face || !weights || [face.a,face.b,face.c].some(vertex => vertex < 0 || vertex >= uv.count)) return null;
  const point = {u:uv.getX(face.a)*weights.x + uv.getX(face.b)*weights.y + uv.getX(face.c)*weights.z,
    v:uv.getY(face.a)*weights.x + uv.getY(face.b)*weights.y + uv.getY(face.c)*weights.z};
  return Number.isFinite(point.u) && Number.isFinite(point.v) ? point : null;
}

export function buildUVLayout(surface, channel, flipY = false) {
  const geometry = surface.object.geometry, attribute = geometry.getAttribute(attributeName(channel));
  if (!attribute || attribute.itemSize !== 2) throw Error(`UV${channel} has no supported two-component mesh coordinates.`);
  if (geometry.morphAttributes[attributeName(channel)]?.length) throw Error('Animated UV attributes are unsupported in v1.');
  const range = uvSection(surface), index = geometry.index;
  for (let i = range.start; i < range.end; i++) {
    const vertex = index ? index.getX(i) : i;
    if (!Number.isInteger(vertex) || vertex < 0 || vertex >= attribute.count) throw Error('UV data is incomplete for this section.');
    const u = attribute.getX(vertex), v = attribute.getY(vertex);
    if (!Number.isFinite(u) || !Number.isFinite(v)) throw Error('This UV channel contains invalid coordinates.');
    if (u < 0 || u > 1 || v < 0 || v > 1)
      throw Error('UVs extend outside the 0–1 tile. Repeating, mirrored and UDIM layouts are unsupported in v1; no wrapped approximation is shown.');
  }
  return {...range, attribute, index, flipY, triangles:(range.end-range.start)/3, point:uvPoint(surface,channel)};
}

// One spatial index per source channel and geometry section. Broad triangles
// go into one overflow list rather than fanning out into every UV tile.
const GRID_SIZE = 32;
const grids = new WeakMap();
const cell = value => Math.min(GRID_SIZE - 1, Math.max(0, Math.floor(value * GRID_SIZE)));
const corners = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
const projected = new THREE.Vector3();
function registrationGrid(layout) {
  let grid = grids.get(layout);
  if (grid) return grid;
  const cells = Array.from({length:GRID_SIZE ** 2}, () => []), broad = [];
  const {attribute, index, start, end} = layout;
  const maxTris = Math.max(0, Math.floor((end - start) / 3));
  const verts = new Uint32Array(maxTris * 3);
  const faces = new Uint32Array(maxTris);
  const data = new Float64Array(maxTris * 7);
  let triCount = 0;
  for (let offset = start; offset < end; offset += 3) {
    const a = index ? index.getX(offset) : offset;
    const b = index ? index.getX(offset + 1) : offset + 1;
    const c = index ? index.getX(offset + 2) : offset + 2;
    const ux = attribute.getX(a), uy = attribute.getY(a);
    const vx = attribute.getX(b) - ux, vy = attribute.getY(b) - uy;
    const wx = attribute.getX(c) - ux, wy = attribute.getY(c) - uy;
    const det = vx * wy - vy * wx;
    if (Math.abs(det) < 1e-10) continue;
    const tri = triCount++;
    faces[tri] = offset / 3;
    const vOff = tri * 3, dOff = tri * 7;
    verts[vOff] = a; verts[vOff + 1] = b; verts[vOff + 2] = c;
    data[dOff] = ux; data[dOff + 1] = uy;
    data[dOff + 2] = vx; data[dOff + 3] = vy;
    data[dOff + 4] = wx; data[dOff + 5] = wy;
    data[dOff + 6] = det;
    const x0 = cell(ux + Math.min(0,vx,wx) - 1e-6), x1 = cell(ux + Math.max(0,vx,wx) + 1e-6);
    const y0 = cell(uy + Math.min(0,vy,wy) - 1e-6), y1 = cell(uy + Math.max(0,vy,wy) + 1e-6);
    if ((x1 - x0 + 1) * (y1 - y0 + 1) > 16) { broad.push(tri); continue; }
    for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) cells[y * GRID_SIZE + x].push(tri);
  }
  grid = {cells, broad, verts, faces, data}; grids.set(layout, grid);
  return grid;
}

// Nearby triangles may agree on a shared edge. If overlapping UV islands
// resolve to separate points, don't put a misleading marker on either.
export function projectUVPoint(mesh, layout, u, v, target, anchor = null) {
  if (!mesh?.geometry?.attributes?.position || !layout?.attribute ||
      !(u >= 0 && u <= 1 && v >= 0 && v <= 1)) return false;
  const {cells, broad, verts, faces, data} = registrationGrid(layout);
  const local = cells[cell(v) * GRID_SIZE + cell(u)];
  // Refuse over-dense or stacked layouts rather than guessing which face won.
  if (anchor && local.length + broad.length > 4096) return false;
  let found = false;
  mesh.updateWorldMatrix(true, false);
  for (const candidates of [local, broad]) {
    for (let idx = 0; idx < candidates.length; idx++) {
      const tri = candidates[idx];
      const dOff = tri * 7;
      const x = u - data[dOff], y = v - data[dOff + 1];
      const vx = data[dOff + 2], vy = data[dOff + 3];
      const wx = data[dOff + 4], wy = data[dOff + 5];
      const det = data[dOff + 6];
      const wb = (x * wy - y * wx) / det, wc = (vx * y - vy * x) / det, wa = 1 - wb - wc;
      if (wa < -1e-6 || wb < -1e-6 || wc < -1e-6) continue;
      const vOff = tri * 3;
      mesh.getVertexPosition(verts[vOff], corners[0]);
      mesh.getVertexPosition(verts[vOff + 1], corners[1]);
      mesh.getVertexPosition(verts[vOff + 2], corners[2]);
      projected.copy(corners[0]).multiplyScalar(wa).addScaledVector(corners[1],wb)
        .addScaledVector(corners[2],wc).applyMatrix4(mesh.matrixWorld);
      if (!Number.isFinite(projected.x + projected.y + projected.z)) return false;
      if (found && projected.distanceToSquared(target) > 1e-10) return false;
      if (!found) {
        target.copy(projected); found = true;
        if (anchor) Object.assign(anchor,{object:mesh, geometry:mesh.geometry, faceIndex:faces[tri],
          vertices:[verts[vOff],verts[vOff+1],verts[vOff+2]], weights:[wa,wb,wc]});
      }
    }
  }
  return found;
}

export function drawUVLayout(context, layout, width, height) {
  const {attribute, index, start, end, flipY} = layout;
  context.strokeStyle = '#ffffff'; context.lineWidth = 1; context.lineJoin = 'round';
  context.beginPath();
  for (let i = start; i < end; i += 3) {
    for (let corner = 0; corner < 4; corner++) {
      const vertex = index ? index.getX(i + corner % 3) : i + corner % 3;
      const x = attribute.getX(vertex)*width, v = attribute.getY(vertex), y = (flipY ? 1-v : v)*height;
      if (corner === 0) context.moveTo(x,y); else context.lineTo(x,y);
    }
    // Bound temporary canvas paths on very large sections.
    if ((i-start) % 30000 === 29997) { context.stroke(); context.beginPath(); }
  }
  context.stroke();
}

export function textureSources(info, material) {
  if (info?.texture_sources?.length) return info.texture_sources;
  const roles = info?.texture_roles || {};
  const sources = Object.entries(info?.textures || {}).map(([slot,game_rel]) => {
    const role = Object.keys(roles).find(key => roles[key] === game_rel);
    return {slot, game_rel, role, texture_class:info.texture_classes?.[slot],
      url:info.texture_urls?.[role] || `/api/texture_png?game_rel=${encodeURIComponent(game_rel)}&v=${encodeURIComponent(info.tex_ver?.[game_rel] || '0')}`};
  });
  if (!sources.length) for (const [role,slot] of Object.entries(mapSlots)) {
    const texture = material?.[slot];
    if (texture?.image) sources.push({slot:`Embedded ${role}`, role, embedded:true, texture_class:texture.isCubeTexture ? 'TextureCube' : 'Texture2D'});
  }
  return sources;
}

export function mappingIssue(source, info, texture) {
  if (source.texture_class && source.texture_class !== 'Texture2D')
    return `${source.texture_class} mapping is unsupported. UV X-Ray v1 supports 2D mesh UV textures.`;
  if (!source.texture_class && !texture) return 'The texture type is unavailable; a 2D UV mapping cannot be verified.';
  if (info?.eye_preview) return 'Layered eye shader mapping is unsupported in v1. A source texture can be viewed, but its UV overlay and export are unavailable.';
  if (/triplanar|world[ _-]?(?:aligned|project)/i.test(info?.surface?.parent || ''))
    return 'World-projected or triplanar mapping is unsupported in v1.';
  if (texture) {
    if (texture.mapping !== THREE.UVMapping || texture.isCubeTexture || texture.isDataArrayTexture || texture.isData3DTexture)
      return 'This texture does not use a supported 2D mesh UV mapping.';
    if (texture.rotation !== 0 || texture.offset.x !== 0 || texture.offset.y !== 0 || texture.repeat.x !== 1 || texture.repeat.y !== 1
      || !texture.matrixAutoUpdate && !texture.matrix.equals(new THREE.Matrix3()))
      return 'Transformed texture coordinates are unsupported in v1. No untransformed overlay is substituted.';
  }
  return '';
}

// These exact material parameters are wired to the second UV by the Hair
// preview and Blender bridge. Do not infer a mapping for unnamed AO files or
// for an inherited, ambiguous, or unverified material binding.
export function hairUVSource(source, info) {
  if (!verifiedBinding(info) || source?.inferred || source?.texture_class !== 'Texture2D') return '';
  const exact = slot => String(slot || '').toLowerCase().replaceAll(' ', '');
  const authored = (info.texture_sources || []).filter(item => !item.inferred && item.game_rel && item.texture_class === 'Texture2D');
  if (!authored.some(item => item.slot === source.slot && item.game_rel === source.game_rel)) return '';
  if (exact(source.slot) === 'shadowcolor(uv1)') return 'Hair colour / shadow';
  const master = info.surface?.shader_master || info.surface?.parent || '';
  const hair = /(?:^|_)hair(?:_|$)/i.test(master) || authored.some(item => exact(item.slot) === 'shadowcolor(uv1)');
  return hair && exact(source.slot) === 'anisotropybrightness' ? 'Hair shine placement' : '';
}

// UV comparison is an optional, read-only source layer. Never composite
// the original into the edited canvas, UV wireframe or exported PNG.
function createSourceComparison(api) {
  const controls = $('viewport-uv-comparison'), split = $('viewport-uv-split');
  const sheet = $('viewport-uv-sheet'), baseline = $('viewport-uv-baseline');
  const feedback = $('viewport-uv-comparison-note');
  const buttons = {edited:$('viewport-uv-edited'), original:$('viewport-uv-original'), compare:$('viewport-uv-compare')};
  let key, source, signal, request = null, activeURL = null, wanted = 'edited';

  function setMode(mode) {
    sheet.dataset.compare = mode;
    for (const [name, button] of Object.entries(buttons)) button.setAttribute('aria-pressed', String(mode === name));
    split.hidden = $('viewport-uv-split-labels').hidden = mode !== 'compare';
    baseline.hidden = mode === 'edited';
  }
  function updateSplit() {
    sheet.style.setProperty('--uv-split', split.value + '%');
    split.setAttribute('aria-valuetext', split.value + '% original, ' + (100 - Number(split.value)) + '% edited');
  }
  function clear() {
    controls.hidden = true;
    request = source = signal = null;
    wanted = 'edited';
    setMode(wanted);
    baseline.removeAttribute('src');
    if (activeURL) URL.revokeObjectURL(activeURL);
    activeURL = null;
    feedback.textContent = '';
  }
  function attach(next, info, nextSignal) {
    if (!next.game_rel || next.embedded || next.custom || next.inferred ||
        !verifiedBinding(info) || info.preview_game_rel || info.preview_hidden) return;
    source = next; signal = nextSignal;
    const nextKey = JSON.stringify([window.atelierProject?.(), source.game_rel, source.slot]);
    if (key !== nextKey) split.value = '50';
    key = nextKey;
    updateSplit();
    controls.hidden = false;
  }
  async function choose(mode) {
    if (!source || signal.aborted) return;
    wanted = mode;
    if (mode === 'edited' || activeURL) {
      feedback.textContent = '';
      setMode(mode);
      return;
    }
    feedback.textContent = 'Loading original…';
    if (request) return;
    const pending = request = signal;
    let url;
    try {
      const response = await api.fetch('/api/texture_png?game_rel=' + encodeURIComponent(source.game_rel) +
        '&original=1&max_dim=1536', {signal:pending});
      if (!response.ok) throw Error('Original unavailable');
      const blob = await response.blob();
      if (pending.aborted || request !== pending) return;
      url = URL.createObjectURL(blob);
      baseline.src = url;
      await baseline.decode();
      if (pending.aborted || request !== pending) return;
      activeURL = url; url = null;
      feedback.textContent = '';
      setMode(wanted);
    } catch {
      if (!pending.aborted && request === pending && wanted !== 'edited') {
        feedback.textContent = 'Original unavailable. Showing the project texture. Select Compare to retry.';
        setMode('edited');
      }
    } finally {
      if (url) URL.revokeObjectURL(url);
      if (request === pending) request = null;
    }
  }
  for (const [mode, button] of Object.entries(buttons)) button.addEventListener('click', () => choose(mode));
  split.addEventListener('input', updateSplit);
  window.AtelierCompare?.bind({...buttons, range:split, surfaces:[$('viewport-uv-scroll')]});
  return {clear, attach};
}

export function createUVInspector(api) {
  const host = api.host;
  host.innerHTML = `
    <div class="vp-uv-heading"><h3>UV X-Ray <small>Read-only · Layout preview</small></h3></div>
    <p id="viewport-uv-empty">Click a mesh surface to inspect its material section, source texture and UV coordinates.</p>
    <div id="viewport-uv-content" hidden>
      <dl class="vp-uv-identity"><dt>Mesh / section</dt><dd id="viewport-uv-mesh"></dd><dt>Material</dt><dd id="viewport-uv-material"></dd></dl>
      <label class="vp-uv-field">Project source texture<select id="viewport-uv-source"></select></label>
      <p id="viewport-uv-source-path" class="vp-uv-path"></p>
      <div class="vp-uv-controls"><label class="vp-uv-field">UV channel<select id="viewport-uv-channel"></select></label>
        <label class="vp-uv-field">Zoom<select id="viewport-uv-zoom"><option value="1">Fit</option><option value="2">2×</option><option value="4">4×</option><option value="8">8×</option></select></label></div>
      <label class="vp-uv-opacity">Overlay opacity <output id="viewport-uv-opacity-value">80%</output><input id="viewport-uv-opacity" type="range" min="0" max="100" value="80" title="Preview opacity; exported UV lines are opaque"></label>
      <div id="viewport-uv-comparison" hidden>
        <div class="vp-segment" role="group" aria-label="Compare UV source textures">
          <button type="button" id="viewport-uv-edited" aria-pressed="true" title="Current project texture, unchanged if not edited">Edited</button>
          <button type="button" id="viewport-uv-original" aria-pressed="false">Original</button>
          <button type="button" id="viewport-uv-compare" aria-pressed="false">Compare</button>
        </div>
        <div id="viewport-uv-split-labels" aria-hidden="true" hidden><span>Original</span><span>Edited</span></div>
        <input type="range" id="viewport-uv-split" min="0" max="100" value="50" aria-label="Original and edited split" hidden>
        <p role="status" id="viewport-uv-comparison-note"></p>
      </div>
      <p id="viewport-uv-point" class="vp-uv-coordinate"></p>
      <p id="viewport-uv-hover" class="vp-uv-coordinate" hidden></p>
      <p id="viewport-uv-status" role="status" aria-live="polite"></p>
      <div id="viewport-uv-scroll" tabindex="0" aria-label="Texture with mesh UV wireframe. Scroll to pan when zoomed."><div id="viewport-uv-sheet" hidden><canvas id="viewport-uv-image" aria-label="Source texture"></canvas><img id="viewport-uv-baseline" alt="Original texture" hidden><canvas id="viewport-uv-wire" aria-label="Mesh UV wireframe"></canvas><span id="viewport-uv-loupe" aria-hidden="true" hidden></span></div></div>
      <p id="viewport-uv-resolution"></p>
      <div class="vp-uv-actions" role="group" aria-label="View and export">
        <button id="viewport-uv-reset-view" type="button" title="Fit the preview and restore 80% opacity. Keeps the texture and UV channel.">Reset view</button>
        <button id="viewport-uv-export" type="button" disabled>Export UV layout PNG</button>
      </div>
      <p class="vp-uv-note">Exports white UV lines on transparency at the source image’s exact resolution. The texture and click marker are excluded.</p>
      <p id="viewport-uv-mapping-note" class="vp-uv-note"></p>
      <details class="at-diagram-disclosure" data-diagram="texture-roles"><summary>Texture map roles (Diffuse, Normal, ORM)</summary><div class="at-diagram-host"></div></details>
    </div>`;
  let surface = null, info = null, sources = [], image = null, objectURL = null, layout = null, hoverPoint = null;
  let revision = 0, controller = null, exporting = false, previewFrame = 0;
  const comparison = createSourceComparison(api);
  const imageCanvas = $('viewport-uv-image'), wireCanvas = $('viewport-uv-wire');
  const sourceSelect = $('viewport-uv-source'), channelSelect = $('viewport-uv-channel');
  const dimensions = () => ({width:image?.naturalWidth || image?.width || 0, height:image?.naturalHeight || image?.height || 0});
  const selectedSource = () => sources[Number(sourceSelect.value)];
  const scroll = $('viewport-uv-scroll'), path = $('viewport-uv-source-path');
  const loupe = $('viewport-uv-loupe'), sharedPoint = new THREE.Vector3();
  const clearSourceCue = () => window.AtelierMotion?.choiceDetent?.clear(path);
  let pendingPan = null, registrationFrame = 0, sheetWidth = 1, sheetHeight = 1;
  function viewPosition() {
    if (!image || $('viewport-uv-sheet').hidden) return pendingPan;
    return {x:scroll.scrollLeft / Math.max(1,scroll.scrollWidth-scroll.clientWidth),
      y:scroll.scrollTop / Math.max(1,scroll.scrollHeight-scroll.clientHeight)};
  }
  function resetLoupe() {
    cancelAnimationFrame(registrationFrame);
    registrationFrame = 0;
    hoverPoint = null;
    loupe.hidden = true;
    loupe.classList.remove('is-uv-echo');
    $('viewport-uv-hover').textContent = '';
    $('viewport-uv-hover').hidden = true;
    scroll.classList.remove('has-uv-reticle');
    $('viewport-uv-point').classList.remove('is-uv-locked');
    $('viewport-uv-hover').classList.remove('is-uv-locked');
    api.onUvReset?.();
  }
  function exportSizeSupported() {
    const {width,height} = dimensions();
    return width > 0 && height > 0 && width <= 16384 && height <= 16384 && width*height <= 67108864;
  }
  function refreshExport() {
    const wrongHairUV = hairUVSource(selectedSource(),info) && Number(channelSelect.value) !== 1;
    $('viewport-uv-export').disabled = exporting || !layout || wrongHairUV || !exportSizeSupported();
  }
  function sourceMap(source) {
    // Dye/eye maps are generated composites, not the source image identified by a texture slot.
    if (source?.role === 'basecolor' && (info?.dyeable || info?.eye_preview)) return null;
    const role = source && 'preview_role' in source ? source.preview_role : source?.role;
    // Only these slots are assigned from project metadata by Model Studio. Other maps can
    // still belong to the imported glTF, so borrowing them would misidentify the source.
    if (!source?.embedded && !['basecolor','emissive','opacity'].includes(role)) return null;
    return surface?.material?.[mapSlots[role]] || null;
  }
  function status(text, error = false) {
    $('viewport-uv-status').textContent = text; $('viewport-uv-status').dataset.kind = error ? 'warning' : 'info';
  }
  function releaseImage() {
    clearSourceCue();
    comparison.clear();
    image = null; path.removeAttribute('data-current-slot');
    if (objectURL) URL.revokeObjectURL(objectURL);
    objectURL = null; imageCanvas.width = imageCanvas.height = wireCanvas.width = wireCanvas.height = 1;
    $('viewport-uv-sheet').hidden = true;
  }
  function clear() {
    revision++; controller?.abort(); controller = null; surface = info = layout = hoverPoint = null; sources = [];
    resetLoupe(); pendingPan = null;
    cancelAnimationFrame(previewFrame); releaseImage();
    sourceSelect.replaceChildren(); channelSelect.replaceChildren();
    for (const id of ['viewport-uv-source-path','viewport-uv-point','viewport-uv-hover','viewport-uv-resolution','viewport-uv-status','viewport-uv-mapping-note']) $(id).textContent = '';
    $('viewport-uv-empty').hidden = false; $('viewport-uv-content').hidden = true; $('viewport-uv-export').disabled = true;
  }
  function render() {
    if (!image || host.hidden) return;
    const {width,height} = dimensions(), scroll = $('viewport-uv-scroll'), sheet = $('viewport-uv-sheet');
    const fit = Math.min(Math.max(1,scroll.clientWidth-20)/width, Math.max(160,scroll.clientHeight-20)/height, 1);
    const zoom = Number($('viewport-uv-zoom').value), cssWidth = Math.max(1,Math.round(width*fit*zoom)), cssHeight = Math.max(1,Math.round(height*fit*zoom));
    // Preview backing stores are capped; export gets its own full-resolution canvas only on demand.
    const scale = Math.min(window.devicePixelRatio || 1, 1536/Math.max(cssWidth,cssHeight));
    const targetW = Math.max(1, Math.round(cssWidth * scale));
    const targetH = Math.max(1, Math.round(cssHeight * scale));
    for (const canvas of [imageCanvas, wireCanvas]) {
      if (canvas.width !== targetW) canvas.width = targetW;
      if (canvas.height !== targetH) canvas.height = targetH;
    }
    sheetWidth = cssWidth; sheetHeight = cssHeight;
    sheet.style.width = `${cssWidth}px`; sheet.style.height = `${cssHeight}px`; sheet.hidden = false;
    if (hoverPoint) placeLoupe(hoverPoint);
    if (pendingPan) {
      scroll.scrollTo(pendingPan.x * (scroll.scrollWidth-scroll.clientWidth),
        pendingPan.y * (scroll.scrollHeight-scroll.clientHeight));
      pendingPan = null;
    }
    const context = imageCanvas.getContext('2d');
    if (context) {
      context.clearRect(0, 0, imageCanvas.width, imageCanvas.height);
      context.drawImage(image, 0, 0, imageCanvas.width, imageCanvas.height);
    }
    const wire = wireCanvas.getContext('2d');
    if (wire) wire.clearRect(0, 0, wireCanvas.width, wireCanvas.height);
    if (layout && wire) {
      drawUVLayout(wire,layout,wireCanvas.width,wireCanvas.height);
      if (layout.point) {
        const x = layout.point.u*wireCanvas.width, y = (layout.flipY ? 1-layout.point.v : layout.point.v)*wireCanvas.height;
        wire.strokeStyle = '#000'; wire.lineWidth = 4; wire.beginPath(); wire.arc(x,y,5*scale,0,Math.PI*2); wire.stroke();
        wire.strokeStyle = '#ffcf45'; wire.lineWidth = 2; wire.stroke();
      }
    }
  }
  function scheduleRender() { cancelAnimationFrame(previewFrame); previewFrame = requestAnimationFrame(render); }
  function updatePoint() {
    if (!surface) return;
    const channel = Number(channelSelect.value), point = uvPoint(surface,channel);
    const pointEl = $('viewport-uv-point');
    pointEl.textContent = point ? `Clicked UV${channel}: U ${point.u.toFixed(6)} · V ${point.v.toFixed(6)}` : 'Clicked coordinates unavailable for this channel.';
  }
  function updateLayout(acknowledgeSource = false) {
    clearSourceCue();
    path.removeAttribute('data-current-slot');
    layout = null; $('viewport-uv-export').disabled = true; $('viewport-uv-resolution').textContent = '';
    updatePoint();
    if (!surface || !image) return;
    const source = selectedSource(), texture = sourceMap(source), channel = Number(channelSelect.value);
    const {width,height} = dimensions();
    $('viewport-uv-resolution').textContent = `${width.toLocaleString()} × ${height.toLocaleString()} px · ${source.custom ? 'Project custom texture' : source.embedded ? 'Embedded model image' : 'Project / decoded source image'}`;
    let issue = mappingIssue(source,info,texture);
    const hair = hairUVSource(source,info);
    if (hair && !hasShadowUV(surface.object.geometry)) issue = 'This hair section has no usable second UV (UV1). No layout is substituted.';
    if (!uvChannels(surface.object.geometry).length) issue = 'This mesh has no decoded UV channels. Overlay and export are unavailable.';
    if (!issue) try { layout = buildUVLayout(surface,channel,texture?.flipY ?? false); } catch (error) { issue = error.message; }
    if (issue) status(issue,true);
    else {
      status(hair && channel !== 1 ? 'Inspection only. Select UV1 to export the matching hair layout.' : `${layout.triangles.toLocaleString()} triangle${layout.triangles === 1 ? '' : 's'} · Mesh UV layout. Cooked shader mapping unavailable.`);
      // Identify the selected file, not a guessed shader mapping or an unverified island.
      if (source.game_rel && !info.mapping_error && !source.embedded &&
          (hair ? channel === 1 : !texture || channel === texture.channel)) {
        path.setAttribute('data-current-slot', source.slot);
        if (acknowledgeSource && path.getClientRects().length) {
          window.AtelierMotion?.choiceDetent?.mark(path, path, 'uv-source');
        } else if (layout.point && window.AtelierMotionPolicy?.mode() === 'full') {
          window.AtelierAIMotion?.pulseClass?.($('viewport-uv-point'), 'is-uv-locked', 480);
        }
      }
      refreshExport();
      if (!exportSizeSupported()) status('This source exceeds the v1 export limit (16,384 px per side / 64 megapixels). Its resolution will not be reduced.',true);
    }
    const note = hair ? `${hair} uses the second UV (UV1) in Atelier’s hair preview. Keep base UVs and opacity masks intact. `
      : texture && channel !== texture.channel ? `UV${channel} is selected for inspection; the viewport texture uses UV${texture.channel}. ` : '';
    $('viewport-uv-mapping-note').textContent = `${note}This is the decoded mesh UV layout. Cooked shader UV transformations are unavailable and are not reconstructed.`;
    render();
  }
  async function loadSource(acknowledgeSource = false) {
    const stamp = ++revision; controller?.abort(); controller = new AbortController();
    pendingPan = viewPosition();
    resetLoupe();
    releaseImage(); layout = null; $('viewport-uv-export').disabled = true;
    $('viewport-uv-mapping-note').textContent = '';
    path.textContent = '';
    $('viewport-uv-point').textContent = ''; $('viewport-uv-resolution').textContent = '';
    const source = selectedSource();
    if (!surface) return;
    const texture = sourceMap(source), channels = uvChannels(surface.object.geometry);
    const preferred = hairUVSource(source,info) ? 1 : texture?.channel;
    channelSelect.replaceChildren(...channels.map(channel => new Option(`UV${channel}`,String(channel))));
    channelSelect.disabled = channels.length < 2;
    channelSelect.value = String(channels.includes(preferred) ? preferred : channels[0] ?? '');
    updatePoint();
    if (!source) { status(info?.mapping_error || 'This section has no identifiable source textures. Overlay and export are unavailable.',true); return; }
    $('viewport-uv-source-path').textContent = source.game_rel || 'Embedded model image · no separate project asset identity';
    status('Loading source texture…');
    let pendingURL = null;
    try {
      if (source.texture_class && source.texture_class !== 'Texture2D') { status(mappingIssue(source,info,texture),true); return; }
      const shared = texture?.image;
      if (shared && (shared.naturalWidth || shared.width) && !shared.data) image = shared;
      else {
        if (!source.url) throw Error('The embedded texture has no readable 2D source image.');
        const response = await api.fetch(source.url,{signal:controller.signal});
        if (!response.ok) throw Error(`Source texture unavailable (HTTP ${response.status}).`);
        const blob = await response.blob();
        if (stamp !== revision) return;
        pendingURL = URL.createObjectURL(blob);
        const decoded = new Image(), signal = controller.signal;
        const abortDecode = () => decoded.removeAttribute('src');
        signal.addEventListener('abort',abortDecode,{once:true});
        try { decoded.src = pendingURL; await decoded.decode(); }
        finally { signal.removeEventListener('abort',abortDecode); }
        if (stamp !== revision) return;
        image = decoded; objectURL = pendingURL; pendingURL = null;
      }
      comparison.attach(source, info, controller.signal);
      updateLayout(acknowledgeSource);
    } catch (error) { if (stamp === revision && error.name !== 'AbortError') status(error.message,true); }
    finally { if (pendingURL) URL.revokeObjectURL(pendingURL); }
  }
  function select(hit) {
    const keepView = !!surface && !!hit;
    const previousPan = keepView ? viewPosition() : null;
    const previousSource = selectedSource();
    clear(); surface = hit; pendingPan = previousPan;
    if (!surface) return;
    info = api.materials().data[hit.name] || {};
    $('viewport-uv-empty').hidden = true; $('viewport-uv-content').hidden = false;
    let section = '';
    try { const range = uvSection(hit); section = range.section === null ? 'Mesh section' : `Geometry section ${range.section}`; } catch (error) { section = error.message; }
    $('viewport-uv-mesh').textContent = `${hit.object.name || 'Mesh'} · ${section}${Number.isInteger(info.slot_index) ? ` · Cooked slot ${info.slot_index}` : ''}${info.mesh_game_rel ? `\n${info.mesh_game_rel}` : ''}`;
    $('viewport-uv-material').textContent = `${api.label(hit.name)}\n${info.game_rel || info.mapping_error || hit.material.userData.slotName || hit.name}`;
    sources = textureSources(info,hit.material);
    sourceSelect.replaceChildren(...sources.map((source,index) => {
      const hair = hairUVSource(source,info);
      return new Option(`${source.slot}${source.custom ? ' · Custom' : ''}${hair ? ' · UV1' : ''}`,String(index));
    }));
    sourceSelect.disabled = sources.length < 2;
    const sameSlot = previousSource?.game_rel ? sources.findIndex(source =>
      source.game_rel === previousSource.game_rel && source.slot === previousSource.slot) : -1;
    sourceSelect.value = String(sameSlot >= 0 ? sameSlot : Math.max(0,sources.findIndex(source => source.role === 'basecolor')));
    if (!keepView) { $('viewport-uv-zoom').value = '1'; scroll.scrollTo(0,0); }
    loadSource();
  }
  async function exportLayout() {
    if (!layout || !image || exporting || $('viewport-uv-export').disabled) return;
    const stamp = revision, {width,height} = dimensions(), source = selectedSource(), canvas = document.createElement('canvas');
    exporting = true; $('viewport-uv-export').disabled = true; status('Exporting transparent UV layout…');
    try {
      canvas.width = width; canvas.height = height;
      const context = canvas.getContext('2d');
      if (!context) throw Error('A canvas at the exact source resolution could not be allocated.');
      drawUVLayout(context,layout,width,height);
      const blob = await new Promise((resolve,reject) => canvas.toBlob(value => value ? resolve(value) : reject(Error('PNG encoding failed at the source resolution.')),'image/png'));
      if (stamp !== revision) return;
      const url = URL.createObjectURL(blob), anchor = document.createElement('a');
      anchor.href = url;
      const name = (source.game_rel?.split('/').pop() || source.slot).replace(/[^a-z0-9_-]/gi,'_');
      anchor.download = `${name}_UV${channelSelect.value}_${width}x${height}.png`; anchor.click();
      setTimeout(() => URL.revokeObjectURL(url),1000);
      status(`Exported ${width} × ${height} transparent PNG.`);
    } catch (error) { if (stamp === revision) status(error.message,true); }
    finally {
      // Encoding cannot be cancelled. Retain the guard across selection/close until this
      // full-resolution canvas is released, then use the current selection's eligibility.
      canvas.width = canvas.height = 1; exporting = false; refreshExport();
    }
  }
  function placeLoupe(point) {
    loupe.style.translate = `${sheetWidth * point.u}px ${sheetHeight * (layout.flipY ? 1 - point.v : point.v)}px`;
  }
  function setHoverPoint(point) {
    hoverPoint = point;
    const label = $('viewport-uv-hover');
    if (point) {
      const channel = Number(channelSelect.value) || 0;
      const text = `Loupe UV${channel}: U ${point.u.toFixed(4)} · V ${point.v.toFixed(4)}`;
      if (label.textContent !== text) label.textContent = text;
      label.hidden = false;
      placeLoupe(point);
      loupe.hidden = false;
    } else {
      label.textContent = '';
      label.hidden = true;
      loupe.hidden = true;
    }
  }
  function hover(hit) {
    if (!surface || !layout || !hit || hit.object !== surface.object || hit.name !== surface.name ||
        !Number.isInteger(hit.faceIndex) || hit.faceIndex * 3 < layout.start || hit.faceIndex * 3 >= layout.end) {
      if (hoverPoint) setHoverPoint(null);
      return;
    }
    const point = uvPoint(hit, Number(channelSelect.value));
    setHoverPoint(point);
  }
  function registerPoint(u,v) {
    const anchor = {material:surface.material};
    return projectUVPoint(surface.object,layout,u,v,sharedPoint,anchor) ? anchor : null;
  }
  wireCanvas.style.pointerEvents = 'auto';
  wireCanvas.style.cursor = 'crosshair';
  wireCanvas.addEventListener('pointermove', event => {
    if (!layout || !surface) return;
    const rect = wireCanvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const u = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const rawV = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
    const v = layout.flipY ? 1 - rawV : rawV;
    const scroll = $('viewport-uv-scroll');
    const sRect = scroll?.getBoundingClientRect();
    if (scroll && sRect?.width && sRect?.height) {
      const cx = Math.max(6, Math.min(sRect.width - 6, event.clientX - sRect.left)) + scroll.scrollLeft;
      const cy = Math.max(6, Math.min(sRect.height - 6, event.clientY - sRect.top)) + scroll.scrollTop;
      scroll.style.setProperty('--uv-cursor-x', `${cx.toFixed(1)}px`);
      scroll.style.setProperty('--uv-cursor-y', `${cy.toFixed(1)}px`);
      scroll.style.setProperty('--uv-scroll-x', `${scroll.scrollLeft}px`);
      scroll.style.setProperty('--uv-scroll-y', `${scroll.scrollTop}px`);
      scroll.classList.add('has-uv-reticle');
    }
    setHoverPoint({ u, v });
    if (!registrationFrame) registrationFrame = requestAnimationFrame(() => {
      registrationFrame = 0;
      if (!hoverPoint || !surface || !layout || host.hidden) return;
      const {u, v} = hoverPoint;
      api.onUvHover?.(registerPoint(u,v));
    });
  });
  wireCanvas.addEventListener('click', event => {
    if (!surface || !layout || host.hidden) return;
    const rect = wireCanvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const u = Math.max(0, Math.min(1, (event.clientX-rect.left)/rect.width));
    const y = Math.max(0, Math.min(1, (event.clientY-rect.top)/rect.height));
    const v = layout.flipY ? 1-y : y;
    cancelAnimationFrame(registrationFrame);
    registrationFrame = 0;
    setHoverPoint({u,v});
    window.AtelierAIMotion?.pulseClass?.($('viewport-uv-hover'), 'is-uv-locked', 480);
    const anchor = registerPoint(u,v);
    if (anchor && api.onUvConfirm?.(anchor)) {
      if (window.AtelierMotionPolicy?.mode?.() === 'full') {
        window.AtelierAIMotion?.pulseClass?.(loupe, 'is-uv-echo', 260);
      }
    } else api.onUvHover?.(null);
  });
  wireCanvas.addEventListener('pointerleave', () => {
    cancelAnimationFrame(registrationFrame);
    registrationFrame = 0;
    $('viewport-uv-scroll')?.classList.remove('has-uv-reticle');
    if (hoverPoint) setHoverPoint(null);
    api.onUvHover?.(null);
  });
  sourceSelect.addEventListener('change',() => loadSource(true));
  channelSelect.addEventListener('change',() => {
    resetLoupe();
    if (image) revision++;
    updateLayout(true);
  });
  $('viewport-uv-zoom').addEventListener('change',render);
  $('viewport-uv-opacity').addEventListener('input',event => {
    wireCanvas.style.opacity = String(Number(event.target.value)/100); $('viewport-uv-opacity-value').value = `${event.target.value}%`;
  });
  wireCanvas.style.opacity = '.8';
  $('viewport-uv-reset-view').addEventListener('click', () => {
    // Only reset the inspection camera. Never switch the source, alter its UV
    // mapping, or substitute a different channel for an unsupported export.
    resetLoupe();
    pendingPan = null;
    $('viewport-uv-zoom').value = '1';
    $('viewport-uv-opacity').value = '80';
    $('viewport-uv-opacity-value').value = '80%';
    wireCanvas.style.opacity = '.8';
    scroll.scrollTo(0, 0);
    render();
  });
  $('viewport-uv-export').addEventListener('click',exportLayout);
  new ResizeObserver(scheduleRender).observe($('viewport-uv-scroll'));
  return {select,clear,hover};
}
