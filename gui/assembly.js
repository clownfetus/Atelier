// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import {assetKey, verifiedBinding, bindingNotice, boundTextures, libraryBinding, reviewedBinding, reviewedSections, relatedMaterials, textureUsers, modelSections, hitSection, isolatedMaterialSection} from './assembly-data.js';
import {drawWorklight, worklightTarget} from './assembly-worklight.js';
import {createCostumeEffects} from './assembly-effects.js';

const $ = id => document.getElementById(id);
const make = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
function pieceLabel(tag, text, piece) {
  const node = make(tag, text, 'assembly-piece');
  if (piece) node.dataset.piece = piece;
  return node;
}
const leaf = path => String(path || '').split('/').pop();
const roleLabel = source => ({basecolor:'Diffuse', specular:'Specular', normal:'Normal', orm:'Packed mask',
  dye:'ColorID', emissive:'Emissive', opacity:'Opacity', ao:'Occlusion'}[source.role] || source.slot);

export function createAssemblyView(api) {
  const box = $('viewport-box'), body = $('viewport-body'), stage = $('viewport-stage');
  const panels = $('viewport-panels'), materialBrowse = $('assembly-material-browse');
  let active = false, sections = [], surface = null, texture = null, lastMaterial = null;
  let pendingReview = null;
  let candidateMaterial = null;
  let query = '', effectsKey = '', effectsRequest = null, effectResults = new Map(), materialFocus = false;
  let thumbnails = new Map(), thumbPending = new Map(), thumbQueue = [], thumbReaders = 0, thumbGeneration = 0;
  let imageObserver = null, shelfSignature = '', shelfOwner = '', syncFrame = 0;
  let worklight = null, cueSurface = null, returnedBinding = null, returnedCard = null;
  let meshHandoff = null, cancelMeshFlight = null;
  let labelHit = null, labelPinned = false;
  let geometryCollapsed = false, compactSidebarOpen = false, texturesCollapsed = false, resizeState = null;
  let lastGeometrySection = null, isolationOpener = null;
  const compactSidebar = matchMedia('(max-width:960px)');
  // Honour an explicit shelf choice, otherwise give short windows the canvas first.
  const shortStudio = matchMedia('(max-height:680px)');
  let shelfChoice = null;
  const stillWorklight = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  const geometry = make('aside', null, 'assembly-geometry'); geometry.id = 'assembly-geometry';
  geometry.setAttribute('aria-label', 'Geometry and effects');
  geometry.innerHTML = `
    <div class="assembly-sidebar-head">
      <div class="assembly-sidebar-tabs" role="tablist" aria-label="Model sidebar">
        <button id="assembly-geometry-tab" type="button" role="tab" aria-selected="true" aria-controls="assembly-geometry-content">Geometry</button>
        <button id="assembly-effects-tab" type="button" role="tab" aria-selected="false" aria-controls="assembly-effects" tabindex="-1">Effects</button>
      </div>
      <button id="assembly-geometry-collapse" class="assembly-icon" type="button" aria-label="Collapse model sidebar"><i data-lucide="chevron-left" size="16" aria-hidden="true"></i></button>
    </div>
    <div id="assembly-geometry-content" class="assembly-sidebar-content assembly-geometry-content" role="tabpanel" aria-labelledby="assembly-geometry-tab">
      <div class="assembly-project"><i data-lucide="folder" size="14"></i><span id="assembly-project"></span></div>
      <label class="assembly-search"><i data-lucide="search" size="15"></i><input id="assembly-search" type="search" placeholder="Find a part" aria-label="Find a surface or material"></label>
      <div class="assembly-list-heading"><span>Visible surfaces</span><span id="assembly-section-count"></span></div>
      <div id="assembly-sections" role="group" aria-label="Mesh sections"></div>
      <div id="assembly-geometry-selection"></div>
      <p class="assembly-footnote">Select a surface to follow its material and texture bindings.</p>
    </div>
    <div id="assembly-effects" class="assembly-sidebar-content" role="tabpanel" aria-labelledby="assembly-effects-tab" tabindex="0" hidden>
      <div id="assembly-effect-content"></div>
      <section id="assembly-costume-effects" aria-label="Costume effects"></section>
    </div>`;
  const geometryResize = make('div', null, 'assembly-resize assembly-geometry-resize');
  geometryResize.setAttribute('role', 'separator'); geometryResize.tabIndex = 0;
  geometryResize.setAttribute('aria-label', 'Resize geometry panel'); geometryResize.setAttribute('aria-orientation', 'vertical');
  geometry.append(geometryResize); body.prepend(geometry);
  const geometryContent = $('assembly-geometry-content'), effectsPanel = $('assembly-effects');
  const costumeEffects = createCostumeEffects($('assembly-costume-effects'), api.state);
  const geometryTab = $('assembly-geometry-tab'), effectsTab = $('assembly-effects-tab');
  const sidebarTabs = [geometryTab, effectsTab];
  const sidebarTabBar = geometry.querySelector('.assembly-sidebar-tabs');
  if (sidebarTabBar) window.AtelierMotion?.detent?.attach(sidebarTabBar, 'button');

  const shelf = make('section', null, 'assembly-textures'); shelf.id = 'assembly-textures';
  shelf.setAttribute('aria-label', 'Connected textures');
  shelf.innerHTML = `<div class="assembly-panel-head"><h3 class="assembly-piece">Textures</h3><span id="assembly-texture-count" class="assembly-count"></span><span id="assembly-texture-context"></span><button id="assembly-textures-collapse" class="assembly-icon" aria-label="Collapse textures" aria-expanded="true"><i data-lucide="chevron-down" size="16"></i></button></div>
    <div id="assembly-texture-cards" role="group" aria-label="Material texture bindings"></div>
    <div id="assembly-texture-actions" role="group" aria-label="Texture actions" hidden></div>`;
  body.append(shelf);
  window.AtelierIcons?.createIcons({nodes:[shelf]});
  const textureHeading = shelf.querySelector('h3');

  const context = make('div'); context.id = 'assembly-material-context';
  $('viewport-material-editor').before(context);
  // Edit status belongs to the inspector. A new signal must not shrink the stage.
  $('viewport-materials').append($('viewport-signal'));
  const resourceResize = geometryResize.cloneNode(); resourceResize.className = 'assembly-resize assembly-material-resize';
  resourceResize.setAttribute('aria-label', 'Resize material panel'); $('viewport-materials').prepend(resourceResize);

  const selection = make('div', null, 'assembly-stage-selection'); selection.id = 'assembly-stage-selection';
  const selectionRoute = make('div', null, 'assembly-selection-route');
  selectionRoute.setAttribute('aria-live', 'polite');
  const labelToggle = make('button', 'Surface label'); labelToggle.id = 'assembly-surface-toggle';
  labelToggle.type = 'button'; labelToggle.hidden = true;
  labelToggle.setAttribute('aria-pressed', 'false');
  const surfaceLabel = make('div', null, 'assembly-surface-marker');
  surfaceLabel.id = 'assembly-surface-label'; surfaceLabel.hidden = true;
  const isolationStatus = make('span', null, 'assembly-isolation-status');
  isolationStatus.id = 'assembly-isolation-status';
  isolationStatus.setAttribute('role', 'status');
  isolationStatus.hidden = true;
  const restorePreview = make('button', 'Restore view');
  restorePreview.id = 'assembly-isolation-restore';
  restorePreview.type = 'button'; restorePreview.hidden = true;
  restorePreview.setAttribute('aria-describedby', 'assembly-isolation-status');
  restorePreview.addEventListener('click', () => restoreIsolation(true));
  selection.append(selectionRoute, isolationStatus, restorePreview, labelToggle); stage.append(selection, surfaceLabel);
  const focusPanel = make('button', 'Geometry & Effects', 'assembly-geometry-reopen'); focusPanel.id = 'assembly-geometry-reopen';
  focusPanel.type = 'button'; focusPanel.setAttribute('aria-controls', geometry.id); stage.append(focusPanel);

  function button(label, action, cls = '') {
    const control = make('button', label, cls); control.type = 'button'; control.addEventListener('click', action); return control;
  }
  function referenceWarning(message, detail) {
    const line = make('p', null, 'assembly-reference-warning'), icon = make('i'), text = make('span', message);
    icon.dataset.lucide = 'alert-triangle'; icon.setAttribute('size', '18'); icon.setAttribute('aria-hidden', 'true');
    if (detail) text.append(make('code', detail, 'assembly-error-detail'));
    line.append(icon, text);
    window.AtelierIcons?.createIcons({nodes:[line]});
    return line;
  }
  function chip(text, changed = false) { return make('span', text, 'assembly-badge' + (changed ? ' is-project' : '')); }
  function projectRecord(path) { return api.projectAssets?.().find(item => assetKey(item.game_rel) === assetKey(path)); }
  function ownership(path, custom = false) { return custom ? 'Project image' : projectRecord(path) ? 'In project' : 'Game original'; }
  function currentSection() { return hitSection(sections, surface) || sections.find(section => section.name === api.state().selected) || null; }
  function selectedInfo() { return api.state().data[api.state().selected]; }

  function syncIsolation() {
    const section = api.previewIsolation?.active();
    const draft = section && Object.keys(api.state().edited[section.name] || {}).length;
    const text = section ? 'Preview only · ' + (section.object.name || section.owner.name || api.label(section.name)) +
      ' · Group ' + (section.groupIndex + 1) + (draft ? ' · Unsaved model changes' : ' · Saved values') : '';
    isolationStatus.hidden = restorePreview.hidden = !section;
    selectionRoute.hidden = !!section;
    stage.toggleAttribute('data-surface-isolated', !!section);
    if (isolationStatus.textContent !== text) {
      isolationStatus.textContent = text;
      isolationStatus.title = text;
    }
    if (!section) isolationOpener = null;
  }

  function restoreIsolation(returnFocus = false) {
    const origin = isolationOpener;
    if (!api.previewIsolation?.clear()) return false;
    if (returnFocus) {
      const row = [...$('assembly-sections').querySelectorAll('.assembly-section')].find(control => control.dataset.section === origin);
      (row?.checkVisibility() ? row : $('viewport-canvas')).focus({preventScroll:true});
    }
    return true;
  }
  function choose(section, fromRow = false) {
    if (api.canSelectMaterial?.(section.name) === false) return;
    const changedSection = currentSection()?.id !== section.id;
    surface = section; texture = null; materialFocus = false;
    api.choose(section.name, section);
    if (fromRow && changedSection && section.material.visible && !compactSidebar.matches &&
        window.AtelierMotionPolicy?.mode() === 'full' && !stillWorklight.matches) {
      meshHandoff = {id:section.id, project:api.state().project};
      schedule();
    }
    if (compactSidebar.matches && compactSidebarOpen) {
      compactSidebarOpen = false; layout();
      focusPanel.focus({preventScroll:true});
    }
  }
  function selectTexture(source) {
    texture = source; updateRelationships(); renderTextureActions(); api.signalChanged?.(); pulse();
    echoLinkedRows(source);
  }

  const surfaceKey = value => String(value || '').toLowerCase().replace(/[\s_.-]+/g, '');
  function renderGeometry() {
    if (geometryContent.hidden) return;
    const {data, selected, project} = api.state();
    $('assembly-project').textContent = project || 'Current project';
    const list = $('assembly-sections'), picked = currentSection(), focused = document.activeElement?.closest('.assembly-section')?.dataset.section;
    const scroll = list.scrollTop;
    list.replaceChildren();
    const groups = new Map();
    let matches = 0;
    if (pendingReview) {
      const prompt = make('p', 'Choose a section for ' + pendingReview.target.slot + '.', 'assembly-empty');
      prompt.setAttribute('role', 'status');
      prompt.id = 'assembly-review-choice';
      list.append(prompt, button('Show all sections', () => {
        pendingReview = null;
        renderGeometry();
        $('assembly-search').focus();
      }, 'btn'));
    }
    for (const section of sections) {
      if (pendingReview && !pendingReview.ids.has(section.id)) continue;
      if (query && ![api.label(section.name), api.group(section.name), section.object.name,
        section.owner.name, section.mesh_game_rel, data[section.name]?.slot_name, data[section.name]?.game_rel]
        .some(value => surfaceKey(value).includes(query))) continue;
      matches++;
      if (!groups.has(section.owner)) groups.set(section.owner, []);
      groups.get(section.owner).push(section);
    }
    $('assembly-section-count').textContent = query || pendingReview ? `${matches} of ${sections.length}` : String(sections.length);
    for (const [owner, entries] of groups) {
      const heading = make('div', null, 'assembly-mesh-heading');
      heading.append(make('span', owner.kind === 'weapon' ? 'Held weapon' : 'Mesh'), make('strong', owner.name));
      heading.title = entries[0].mesh_game_rel; list.append(heading);
      for (const section of entries) {
        const review = pendingReview;
        const row = button('', event => review ? chooseReviewed(section, review) : choose(section, event.isTrusted), 'assembly-section');
        row.dataset.section = section.id; row.dataset.material = section.name;
        const isPicked = picked?.id === section.id && selected === section.name;
        row.setAttribute('aria-pressed', String(isPicked));
        const dot = make('span', null, 'assembly-section-dot');
        const info = data[section.name];
        if (info?.colors?.length) dot.style.background = api.swatch(section.name, info);
        const name = make('span', api.label(section.name));
        const number = String(sections.indexOf(section)+1).padStart(2,'0');
        row.append(dot, name, pieceLabel('small', number, isPicked ? 'mesh' : ''));
        row.title = `${section.owner.name} · Preview section ${section.groupIndex + 1} · ${info?.slot_name || section.name}`;
        if (review) {
          name.textContent = section.object.name || api.label(section.name);
          if (section.object.name) row.title = section.object.name + ' · ' + row.title;
          row.setAttribute('aria-describedby', 'assembly-review-choice');
          row.setAttribute('aria-label', row.title + ' · ' + number);
        }
        row.classList.toggle('is-hidden', !section.material.visible);
        list.append(row);
        if (focused === section.id) row.focus({preventScroll:true});
      }
    }
    if (!list.childElementCount) list.append(make('p', query ? 'No matching surfaces.' : 'Surfaces appear as the model loads.', 'assembly-empty'));
    list.scrollTop = scroll;
    const detail = $('assembly-geometry-selection');
    const sameSurface = detail.dataset.section === picked?.id;
    const propertiesOpen = sameSurface && detail.querySelector('.assembly-geometry-properties')?.open;
    const actionsOpen = sameSurface && detail.querySelector('.assembly-model-actions')?.open;
    detail.replaceChildren(); detail.dataset.section = picked?.id || '';
    if (!picked || !selected) { lastGeometrySection = null; return; }
    const info = data[selected];
    const heading = make('div', null, 'assembly-selected-surface');
    heading.append(make('strong', api.label(selected)));
    const eye = verifiedBinding(info) ? api.sectionControl(selected) : null;
    if (eye) heading.append(eye);
    detail.append(heading);
    const dl = make('dl', null, 'assembly-properties');
    const values = [['Surface', String(sections.indexOf(picked)+1)], ['Mesh part', picked.object.name || 'Unnamed primitive'],
      ['Geometry group', String(picked.groupIndex+1)], ['Triangles', picked.triangles.toLocaleString()],
      ['Material slot', Number.isInteger(info?.slot_index) ? String(info.slot_index) : info?.shared_slots ? `${info.shared_slots.length} shared slots` : 'Unverified']];
    for (const [label, value] of values) dl.append(make('dt', label), make('dd', value));
    const properties = make('details', null, 'assembly-geometry-properties'); properties.open = !!propertiesOpen;
    const slot = Number.isInteger(info?.slot_index) ? `Slot ${info.slot_index}` : info?.shared_slots ? 'Shared slots' : 'Unverified slot';
    properties.append(make('summary', `${slot} · ${picked.triangles.toLocaleString()} triangles`), dl,
      chip(ownership(picked.mesh_game_rel), !!projectRecord(picked.mesh_game_rel)));
    detail.append(properties);
    const actions = make('div', null, 'assembly-geometry-actions');
    const uv = button('Inspect UVs', () => api.uv(surface || picked));
    const uvToggle = $('viewport-uv-toggle');
    uv.disabled = !picked.material.visible || uvToggle.disabled;
    if (uvToggle.disabled) uv.title = uvToggle.title;
    const blender = button('Edit in Blender', () => api.blender(picked.mesh_game_rel));
    const replace = button('Replace model', () => api.replaceMesh(picked.mesh_game_rel));
    const modelActions = make('details', null, 'assembly-model-actions'); modelActions.open = !!actionsOpen;
    const edits = make('div', null, 'assembly-model-edits'); edits.append(blender, replace);
    modelActions.append(make('summary', 'Model actions'), edits);
    if (api.canSwapHair?.(info) && info.mesh_game_rel === picked.mesh_game_rel)
      edits.prepend(button('Swap hair', () => api.replaceMesh(picked.mesh_game_rel, true)));
    actions.append(uv);
    const exact = hitSection(sections, surface);
    if (exact?.id === picked.id && api.previewIsolation?.canSet(exact)) {
      const isolate = button('Isolate surface in preview', () => {
        if (!api.previewIsolation.set(exact)) return;
        isolationOpener = exact.id;
        clearLink(); clearSurfaceLabel();
        restorePreview.focus({preventScroll:true});
      });
      isolate.title = 'Show only this surface without changing the mod';
      isolate.disabled = api.previewIsolation.active()?.id === exact.id;
      actions.append(isolate);
    }
    actions.append(modelActions); detail.append(actions);

    // The selected-surface controls take room from the list. Reveal the chosen row after they have been laid out.
    const row = list.querySelector('.assembly-section[aria-pressed="true"]');
    if (row && list.clientHeight && picked.id !== lastGeometrySection) {
      const region = list.getBoundingClientRect(), bounds = row.getBoundingClientRect();
      if (bounds.top < region.top) list.scrollTop -= region.top - bounds.top;
      else if (bounds.bottom > region.bottom) list.scrollTop += bounds.bottom - region.bottom;
    }
    lastGeometrySection = row && list.clientHeight ? picked.id : null;
  }

  function canEditCandidate(info) {
    return !!info?.game_rel && candidateMaterial === info;
  }

  function renderMaterial() {
    const {data, selected, edited} = api.state(), info = data[selected];
    const section = currentSection(), trusted = verifiedBinding(info);
    const editingCandidate = canEditCandidate(info);
    const detailsOpen = context.dataset.material === selected && context.querySelector('.assembly-material-details')?.open;
    context.dataset.material = selected || '';
    context.replaceChildren();
    box.classList.toggle('assembly-unverified', !!selected && !trusted && !editingCandidate);
    if (!selected) {
      context.append(make('h3', 'Select a surface'),
        make('p', 'Select a surface on the model or browse materials above.', 'assembly-empty'));
      return;
    }
    const summary = make('div', null, 'vp-selection-summary assembly-selection-summary');
    const meta = make('div', null, 'assembly-selection-meta');
    meta.append(make('span', section ? 'Selected surface' : 'Selected material', 'vp-selection-label'));
    if (edited[selected]) meta.append(make('span', 'Unsaved changes', 'vp-selection-state vp-draft-state'));
    else if (trusted) meta.append(make('span', ownership(info.game_rel), 'vp-selection-state'));
    summary.append(meta, pieceLabel('h3', api.label(selected), trusted ? 'material' : ''));
    context.append(summary);
    if (!info && api.state().loading) {
      context.append(make('p', 'Reading material references…', 'assembly-empty'));
      return;
    }

    const card = button('', () => {
      materialFocus = true; texture = null; updateRelationships(); renderTextureActions(); api.signalChanged?.(); pulse();
      echoLinkedRows();
    }, 'assembly-material-card');
    card.disabled = !trusted;
    if (trusted) card.dataset.asset = info.game_rel;
    const swatch = make('span', null, 'assembly-material-swatch');
    const description = make('span', null, 'assembly-material-description');
    description.id = 'assembly-material-description';
    if (info) swatch.style.background = api.swatch(selected, info);
    description.append(make('strong', trusted ? leaf(info.game_rel) : info?.slot_name || api.label(selected)));
    card.append(swatch, description); context.append(card);
    if (!trusted) {
      context.append(chip('Reference unverified'), referenceWarning(
        info?.mapping_error ? 'Could not verify this surface’s material link.' : bindingNotice(info), info?.mapping_error));
      if (info?.game_rel) {
        context.append(make('p', info.game_rel, 'assembly-path'),
          make('p', 'Saved colours apply to this material in your project.', 'assembly-empty'));
        if (!editingCandidate) context.append(button('Show colour controls', () => {
          if (selectedInfo() !== info) return;
          candidateMaterial = info;
          renderMaterial();
          $('viewport-material-editor').querySelector('input, summary')?.focus();
        }, 'assembly-primary'));
      }
      return;
    }
    if (info.material_error) context.append(referenceWarning('Could not read this material’s properties. Reopen the preview to retry.', info.material_error));
    const path = make('p', info.game_rel, 'assembly-path'); path.title = info.game_rel;
    const materialNames = relatedMaterials(data, info.game_rel), affected = sections.filter(s => materialNames.includes(s.name));
    const visible = affected.filter(section => section.material.visible).length;
    description.append(make('span', `Affects ${visible} visible section${visible === 1 ? '' : 's'}`, 'assembly-material-scope'));
    const action = make('span', 'Highlight sections using this material');
    action.id = 'assembly-material-action';
    action.hidden = true;
    card.append(action);
    card.setAttribute('aria-labelledby', description.id + ' ' + action.id);
    const used = make('div', null, 'assembly-affected');
    used.hidden = !affected.length;
    for (const other of affected) {
      const control = button(`${api.label(other.name)} · ${sections.indexOf(other)+1}`, () => choose(other));
      control.title = `${other.owner.name} · Section ${other.groupIndex + 1}`;
      control.setAttribute('aria-pressed', String(other.id === section?.id)); used.append(control);
    }
    const shader = make('dl', null, 'assembly-properties');
    shader.append(make('dt', 'Shader'), make('dd', info.surface?.parent || 'Not reported'),
      make('dt', 'Texture slots'), make('dd', String(boundTextures(info).length)));
    if (info.surface?.blend) shader.append(make('dt', 'Blend'), make('dd', info.surface.blend.replace('BLEND_', '')));
    const details = make('details', null, 'assembly-material-details');
    details.open = !!detailsOpen;
    details.append(make('summary', 'Material details'), path, used, shader);
    appendLibraryAction(details, info);
    if (info.visibility_warning) details.append(make('p', info.visibility_warning, 'assembly-empty'));
    const inferred = (info.texture_sources || []).filter(source => source.inferred);
    if (inferred.length) details.append(make('p', `${inferred.length} preview shader default${inferred.length === 1 ? '' : 's'} omitted from connected slots: ${inferred.map(s=>s.slot).join(', ')}.`, 'assembly-empty'));
    context.append(button('Edit material', () => api.editMaterial(selected), 'assembly-primary'), details);
  }

  // Small CPU thumbnails are shared by URL and project, capped at 48 images. Two
  // readers and intersection loading prevent extracting off-screen slot images.
  function clearThumbnailWork() {
    thumbGeneration++; thumbQueue = []; imageObserver?.disconnect(); imageObserver = null;
    for (const pending of thumbPending.values()) pending.controller.abort();
    thumbPending.clear();
  }
  function releaseThumbnails() {
    clearThumbnailWork(); for (const url of thumbnails.values()) URL.revokeObjectURL(url); thumbnails.clear();
  }
  // A thumbnail opens downwards out of its top edge once its image has loaded, as the library's do (P4b.7).
  // No fade and no travel; Off and reduced motion show it at once.
  function showThumb(img, src) {
    img.addEventListener('load', () => window.AtelierPolish?.play(img, [{clipPath:'inset(0 0 100% 0)'}, {clipPath:'inset(0)'}],
      window.AtelierMotion?.unfoldMs || 280, window.AtelierMotion?.ease?.unfold), {once:true});
    img.src = src;
  }
  function loadThumb(img, url) {
    if (thumbnails.has(url)) { showThumb(img, thumbnails.get(url)); return; }
    thumbQueue.push({img, url, generation:thumbGeneration}); pumpThumbs();
  }
  function pumpThumbs() {
    while (thumbReaders < 2 && thumbQueue.length) {
      const item = thumbQueue.shift();
      if (!item.img.isConnected || item.generation !== thumbGeneration || !active || texturesCollapsed) continue;
      thumbReaders++;
      const controller = new AbortController(); thumbPending.set(item.img, {controller});
      api.fetch(item.url, {signal:controller.signal}).then(response => {
        if (!response.ok) throw Error('Thumbnail unavailable'); return response.blob();
      }).then(blob => {
        if (item.generation !== thumbGeneration || !item.img.isConnected) return;
        const url = URL.createObjectURL(blob);
        if (thumbnails.has(item.url)) URL.revokeObjectURL(url);
        else thumbnails.set(item.url, url);
        showThumb(item.img, thumbnails.get(item.url));
        while (thumbnails.size > 48) { const key = thumbnails.keys().next().value; URL.revokeObjectURL(thumbnails.get(key)); thumbnails.delete(key); }
      }).catch(error => {
        if (error.name !== 'AbortError' && item.img.isConnected) {
          item.img.parentElement.dataset.failed = 'true'; item.img.alt = 'Preview unavailable';
        }
      }).finally(() => { thumbReaders--; thumbPending.delete(item.img); pumpThumbs(); });
    }
  }
  function thumbnailURL(source, info) {
    const query = new URLSearchParams({game_rel:source.custom ? info.game_rel : source.game_rel,
      v:source.url, ...(source.custom ? {slot:source.slot} : {})});
    return api.url('/api/assembly_thumbnail?' + query);
  }
  function renderTextures(force = false) {
    const info = selectedInfo(), sources = boundTextures(info);
    const {project, selected, loading} = api.state();
    if (sources.length) textureHeading.dataset.piece = 'texture';
    else delete textureHeading.dataset.piece;
    if (!info && selected && loading) return;
    const trusted = verifiedBinding(info), owners = sources.map(source => ownership(source.game_rel, source.custom));
    const owner = trusted ? JSON.stringify([project, selected, assetKey(info.game_rel)]) : '';
    const signature = JSON.stringify([project, selected, owner, sources, owners, texturesCollapsed]);
    $('assembly-texture-count').textContent = sources.length ? String(sources.length) : '';
    $('assembly-texture-context').textContent = trusted ? leaf(info.game_rel) : '';
    $('assembly-textures')?.classList.toggle('is-empty', !sources.length);
    if (signature === shelfSignature && !force) { renderTextureActions(); return; }
    shelfSignature = signature; clearThumbnailWork();
    const cards = $('assembly-texture-cards'); cards.replaceChildren();
    if (texture && info) {
      const matches = sources.filter(source => source.slot === texture.slot);
      // Assigning a project image changes its package path but preserves the material slot.
      const assigned = owner && owner === shelfOwner && matches.length === 1 && matches[0].custom;
      texture = matches.find(source => assetKey(source.game_rel) === assetKey(texture.game_rel))
        || (assigned ? matches[0] : null);
    }
    shelfOwner = owner;
    if (texturesCollapsed || !active) return;
    if (!sources.length) {
      const message = trusted ? 'No texture slots were found for this material.'
        : selected ? 'Connected textures need a verified material link.' : 'Select a surface to see its connected textures.';
      cards.append(make('p', message, 'assembly-empty'));
    } else {
      imageObserver = new IntersectionObserver(entries => {
        for (const entry of entries) if (entry.isIntersecting) {
          imageObserver?.unobserve(entry.target); loadThumb(entry.target, entry.target.dataset.src);
        }
      }, {root:cards, rootMargin:'0px 100px'});
      const middleEllipsis = (text, max = 22) => {
        const s = String(text || '');
        if (s.length <= max) return s;
        const head = Math.max(6, Math.floor((max - 1) * 0.55));
        const tail = Math.max(5, max - 1 - head);
        return s.slice(0, head) + '…' + s.slice(-tail);
      };
      for (const [index, source] of sources.entries()) {
        const preview = make('span', null, 'assembly-texture-preview');
        const img = make('img'); img.alt = ''; img.width = img.height = 80; img.decoding = 'async';
        img.dataset.src = thumbnailURL(source, info); preview.append(img, make('span', 'Preview unavailable', 'assembly-thumb-error'));
        const card = button('', event => {
          const basecolor = selectedInfo()?.texture_roles?.basecolor;
          const isPrimaryDiffuse = basecolor ? source.game_rel === basecolor : source.role === 'basecolor';
          if (isPrimaryDiffuse && api.pickingColour?.()) {
            const rect = img.getBoundingClientRect();
            const nw = img.naturalWidth, nh = img.naturalHeight;
            if (rect.width > 0 && rect.height > 0 && nw > 0 && nh > 0) {
              // Account for object-fit: contain letterboxing inside the preview box.
              const scale = Math.min(rect.width / nw, rect.height / nh);
              const drawW = nw * scale, drawH = nh * scale;
              const left = rect.left + (rect.width - drawW) / 2;
              const top = rect.top + (rect.height - drawH) / 2;
              const u = Math.min(1, Math.max(0, (event.clientX - left) / drawW));
              const v = Math.min(1, Math.max(0, (event.clientY - top) / drawH));
              api.pickDiffuseUV?.(u, v);
            }
            return;
          }
          selectTexture(source);
        }, 'assembly-texture-card');
        if (!source.custom) card.addEventListener('contextmenu', event => api.textureMenu(event, source));
        card.dataset.asset = source.game_rel; card.dataset.slot = source.slot; card.dataset.role = source.role || '';
        card.setAttribute('aria-pressed', 'false');
        card.title = `${source.slot}\n${source.game_rel}\n${owners[index]}`;
        if (!source.custom) card.title += '\nRight-click to open in your image app.';
        const leafName = leaf(source.game_rel);
        const nameEl = make('span', middleEllipsis(leafName), 'assembly-texture-name');
        nameEl.title = leafName;
        card.append(preview, make('strong', roleLabel(source)), nameEl,
          chip(owners[index], owners[index] !== 'Game original'));
        card.setAttribute('aria-label', `${source.slot}: ${leafName}. ${owners[index]}`);
        cards.append(card); imageObserver.observe(img);
      }
    }
    renderTextureActions();
  }

  function textureAction(label, icon, action, cls = '') {
    const control = button('', action, cls);
    control.title = label;
    control.setAttribute('aria-label', label);
    const symbol = make('i');
    symbol.dataset.lucide = icon; symbol.setAttribute('size', '16'); symbol.setAttribute('aria-hidden', 'true');
    control.append(symbol, make('span', label));
    return control;
  }

  function renderTextureActions() {
    const host = $('assembly-texture-actions'), entering = host.hidden;
    host.replaceChildren(); host.hidden = !texture;
    if (!texture) return;
    const info = selectedInfo(), selected = api.state().selected;
    const uses = textureUsers(api.state().data, texture).length;
    host.append(make('span', `${texture.slot} · ${uses} material ${uses === 1 ? 'slot' : 'slots'}`, 'assembly-texture-usage'));
    const originalSrc = !texture.custom && projectRecord(texture.game_rel)
      ? api.url(`/api/texture_png?game_rel=${encodeURIComponent(texture.game_rel)}&original=1`) : '';
    const preview = textureAction('Preview', 'eye', () => window.AtelierLibraryTools?.previewImage({label:leaf(texture.game_rel), path:texture.game_rel,
      src:api.url(texture.url), originalSrc, isTexture:true, caption:`${texture.slot} · ${ownership(texture.game_rel, texture.custom)}`}, preview));
    host.append(preview);
    if (texture.custom) host.append(textureAction('Edit texture slot', 'image', () => api.editMaterial(selected, texture.slot)));
    else {
      const source = texture;
      const link = libraryBinding(hitSection(sections, surface), info, source);
      const privateAction = link && !info.hair_swap && !source.game_rel.startsWith('Atelier/Private/') ? file => {
        const current = libraryBinding(hitSection(sections, surface), selectedInfo(), texture);
        if (sameLibraryBinding(current, link)) return api.privateTexture?.(link, file);
      } : null;
      const replace = textureAction('Replace texture', 'image-plus', () => api.replaceTexture(source, privateAction));
      replace.disabled = !projectRecord(source.game_rel);
      replace.title = replace.disabled ? 'Add this texture to the edit list before replacing it.' : 'Replace this project texture with an image';
      if (replace.disabled) host.append(textureAction('Add to edit list', 'plus', () => api.editTexture(source)));
      host.append(replace);
      if (privateAction) {
        const create = textureAction('Make private', 'copy', () => privateAction());
        create.title = 'Check ownership and copy this texture for the selected costume';
        host.append(create);
      }
    }
    if (!texture.custom && info?.game_rel) host.append(textureAction('Edit material slot', 'pencil', () => api.editMaterial(selected, texture.slot)));
    appendLibraryAction(host, info, texture);
    const path = make('span', texture.game_rel, 'assembly-texture-path'); path.title = texture.game_rel; host.append(path);
    window.AtelierIcons?.createIcons({nodes:[host]});
    if (entering) window.AtelierPolish?.play(host, [{translate:'0 4px'}, {translate:'0 0'}]);
  }

  function appendLibraryAction(host, info, source = null) {
    const target = libraryBinding(hitSection(sections, surface), info, source);
    if (target) {
      const reveal = () => {
        const current = libraryBinding(hitSection(sections, surface), selectedInfo(), source ? texture : null);
        if (sameLibraryBinding(current, target)) api.revealAsset(target);
      };
      host.append(source ? textureAction('Reveal in Library', 'folder-search', reveal, 'assembly-library-reveal')
        : button('Reveal in Library', reveal, 'assembly-library-reveal'));
    } else {
      const reason = source?.custom ? 'This image belongs to the material slot.'
        : 'This selection has no verified Library link.';
      host.append(make('p', reason, 'assembly-empty'));
    }
  }

  function resolveLibraryBinding(target) {
    const {objects, metadata, data} = api.state();
    const section = modelSections(objects, metadata).find(item => item.id === target.sectionId);
    if (!section) return null;
    const info = data[section.name];
    const source = target.textureSlot && boundTextures(info).find(item =>
      item.slot === target.textureSlot && item.game_rel === target.gameRel);
    if (target.textureSlot && !source) return null;
    const actual = libraryBinding(section, info, source || null);
    return sameLibraryBinding(actual, target) ? {section, source} : null;
  }

  // A saved look identifies a cooked slot, never a transient section index.
  // Only offer a jump when that slot still has one visible Assembly row.
  function lookRow(target) {
    if (!active || !target.changed) return null;
    const {objects, metadata, data, loading} = api.state();
    if (loading) return null;
    const matches = modelSections(objects, metadata).filter(section => {
      const binding = libraryBinding(section, data[section.name]);
      return binding && binding.mesh === target.mesh && binding.slotIndex === target.slot &&
        binding.material === target.path && section.material.visible;
    });
    if (matches.length !== 1) return null;
    const row = [...$('assembly-sections').querySelectorAll('.assembly-section')]
      .find(node => node.dataset.section === matches[0].id);
    return row?.getClientRects().length && !row.disabled ? row : null;
  }

  function resolveReviewedSlot(target) {
    pendingReview = null;
    const {objects, metadata, data, project} = api.state();
    const matches = reviewedSections(modelSections(objects, metadata), data, target);
    if (matches.length <= 1) return matches[0] || null;
    return {target, project, ids:new Set(matches.map(item => item.section.id))};
  }

  function offerReviewedSections(review) {
    pendingReview = review;
    surface = texture = cueSurface = null;
    query = $('assembly-search').value = '';
    selectSidebarTab(geometryTab);
    if (compactSidebar.matches) compactSidebarOpen = true;
    else geometryCollapsed = false;
    setPanelsVisible(true, 'parts');
    layout(); sync();
    $('assembly-sections').querySelector('.assembly-section')?.focus();
  }

  function chooseReviewed(section, review) {
    const {objects, metadata, data, project, loading} = api.state();
    if (loading || review !== pendingReview || project !== review.project) return;
    const exact = modelSections(objects, metadata).filter(item =>
      item.id === section.id && item.object === section.object && review.ids.has(item.id));
    const binding = reviewedBinding(exact, data, review.target);
    pendingReview = null;
    if (!binding || api.canSelectMaterial?.(section.name) === false) {
      sync();
      window.toast?.('This section changed. Refresh the review.', 'warning');
      return;
    }
    if (compactSidebar.matches) { compactSidebarOpen = false; layout(); }
    restoreLibraryBinding(binding)().focus({preventScroll:true});
  }

  function sameLibraryBinding(actual, target) {
    return actual && Object.keys(target).every(key => target[key] === actual[key]);
  }

  function restoreLibraryBinding({section, source}, returnedFromLibrary = false) {
    clearLink();
    returnedBinding = null;
    lastMaterial = section.name;
    surface = section;
    texture = source || null;
    materialFocus = false;
    api.restoreSurface(section);
    if (box.dataset.studioPane !== 'all') setPanelsVisible(true, source ? 'textures' : 'material');
    cancelAnimationFrame(syncFrame);
    syncFrame = 0;
    sync();
    const target = libraryBinding(hitSection(sections, surface), selectedInfo(), texture);
    // The next resize or reference refresh can rebuild both panels. Resolve the
    // current node when focus is applied, not the one made by this sync.
    return () => {
      const reveal = libraryRevealControl(target, true);
      if (returnedFromLibrary && reveal) {
        returnedBinding = target;
        updateReturnedFile();
      }
      return reveal || $('viewport-canvas');
    };
  }

  function libraryRevealControl(target, openDetails = false) {
    if (!target) return null;
    const source = target.textureSlot ? texture : null;
    if (target.textureSlot && !source) return null;
    if (!sameLibraryBinding(libraryBinding(hitSection(sections, surface), selectedInfo(), source), target)) return null;
    const host = source ? $('assembly-texture-actions') : context.querySelector('.assembly-material-details');
    if (openDetails && !source && host) host.open = true;
    const reveal = host?.querySelector('.assembly-library-reveal');
    return reveal?.getClientRects().length ? reveal : null;
  }

  // An exact return is a stationary file marker, not another model-selection ray.
  // Reapply it after a same-binding refresh, but discard it on a different slot or surface.
  function updateReturnedFile() {
    if (returnedBinding && !sameLibraryBinding(libraryBinding(hitSection(sections, surface), selectedInfo(), texture), returnedBinding)) {
      returnedBinding = null;
    }
    let card = null;
    if (returnedBinding?.textureSlot) {
      card = Array.from($('assembly-texture-cards').children).find(node =>
        node.dataset.asset === returnedBinding.gameRel && node.dataset.slot === returnedBinding.textureSlot);
    } else if (returnedBinding) {
      card = context.querySelector('.assembly-material-card');
    }
    if (card === returnedCard) return;
    returnedCard?.removeAttribute('data-library-returned');
    card?.setAttribute('data-library-returned', '');
    returnedCard = card || null;
  }

  function clearSurfaceLabel() {
    labelHit = null; labelPinned = false;
    hideSurfaceLabel();
  }

  function hideSurfaceLabel() {
    if (document.activeElement === labelToggle) $('viewport-canvas').focus({preventScroll:true});
    labelPinned = false;
    labelToggle.hidden = surfaceLabel.hidden = true;
    labelToggle.setAttribute('aria-pressed', 'false');
    labelToggle.removeAttribute('aria-describedby');
  }

  function updateSurfaceLabel() {
    const state = api.state(), hit = labelHit, info = selectedInfo();
    if (!hit || !active || document.hidden || state.loading ||
        panels.getAttribute('aria-expanded') === 'false' || state.selected !== hit.name ||
        $('viewport-edited').getAttribute('aria-pressed') !== 'true' ||
        $('viewport-showcase').getAttribute('aria-pressed') === 'true') return hideSurfaceLabel();
    const section = hitSection(sections, hit);
    const sources = boundTextures(info);
    const candidates = texture
      ? sources.filter(source => source.slot === texture.slot)
      : sources.filter(source => source.role === 'basecolor');
    const source = candidates.length === 1 ? candidates[0] : null;
    if (!source || !libraryBinding(section, info, source) || (texture && source.game_rel !== texture.game_rel)) return hideSurfaceLabel();
    const point = api.anchorPoint(hit);
    if (!point) return hideSurfaceLabel();
    const frame = stage.getBoundingClientRect();
    const x = point.x - frame.left, y = point.y - frame.top;
    // Leave room for the label and keep the pin itself on the sampled point.
    const leftSide = x > frame.width / 2;
    const room = Math.floor((leftSide ? x : frame.width - x) - 18);
    if (room < 92) return hideSurfaceLabel();
    labelToggle.hidden = false;
    labelToggle.setAttribute('aria-pressed', String(labelPinned));
    if (!labelPinned) return;
    surfaceLabel.style.left = x + 'px';
    surfaceLabel.style.top = y + 'px';
    surfaceLabel.style.setProperty('--label-room', Math.min(240, room) + 'px');
    surfaceLabel.classList.toggle('is-left', leftSide);
    surfaceLabel.classList.toggle('is-above', y > frame.height / 2);
    const route = make('p', null, 'assembly-surface-route');
    route.append(pieceLabel('strong', section.object.name || section.owner.name, 'mesh'),
      pieceLabel('span', leaf(info.game_rel), 'material'),
      pieceLabel('span', source.slot, 'texture'));
    surfaceLabel.replaceChildren(route);
    surfaceLabel.hidden = false;
    labelToggle.setAttribute('aria-describedby', surfaceLabel.id);
  }

  labelToggle.addEventListener('click', () => {
    labelPinned = !labelPinned;
    if (!labelPinned) {
      surfaceLabel.hidden = true;
      labelToggle.removeAttribute('aria-describedby');
    }
    updateSurfaceLabel();
  });
  labelToggle.addEventListener('keydown', event => {
    if (event.key === 'Escape' && labelPinned) { event.preventDefault(); event.stopPropagation(); labelToggle.click(); }
  });

  // An explicit inspection can acknowledge the already marked, verified rows.
  // Never infer a shared file from a thumbnail, material label or preview default;
  // custom images belong to a single slot, even if their names match.
  function echoLinkedRows(source = null) {
    const {data, selected, loading} = api.state(), info = data[selected];
    const mode = window.AtelierMotionPolicy?.mode();
    if (!active || loading || document.hidden || geometryContent.hidden ||
        panels.getAttribute('aria-expanded') === 'false' || stillWorklight.matches ||
        !['calm', 'full'].includes(mode) || !verifiedBinding(info) ||
        (source && (source.custom || !boundTextures(info).includes(source)))) return;
    const names = new Set(source
      ? Object.keys(data).filter(name => boundTextures(data[name]).some(item =>
          !item.custom && assetKey(item.game_rel) === assetKey(source.game_rel)))
      : relatedMaterials(data, info.game_rel));
    const confirmed = sections.filter(section => section.material.visible && names.has(section.name));
    if (confirmed.length < 2) return;
    const ids = new Set(confirmed.map(section => section.id)), list = $('assembly-sections');
    const clip = list.getBoundingClientRect();
    for (const row of list.querySelectorAll('.assembly-section.is-related')) {
      const r = row.getBoundingClientRect();
      if (!ids.has(row.dataset.section) || !r.width || r.bottom <= clip.top || r.top >= clip.bottom) continue;
      window.AtelierPolish?.play(row, [
        {outline:'1px solid transparent', outlineOffset:'-2px'},
        {outline:'1px solid var(--acc)', outlineOffset:'-2px', offset:0.28},
        {outline:'1px solid transparent', outlineOffset:'-2px'},
      ], mode === 'full' ? 290 : 150);
    }
  }

  function updateRelationships() {
    updateReturnedFile();
    const {data, selected} = api.state(), info = data[selected], picked = currentSection();
    const names = new Set(texture ? textureUsers(data, texture) : verifiedBinding(info) ? relatedMaterials(data, info.game_rel) : []);
    for (const row of $('assembly-sections').querySelectorAll('[data-material]')) row.classList.toggle('is-related', names.has(row.dataset.material));
    for (const card of $('assembly-texture-cards').children) if (card.dataset.asset) {
      const chosen = !!texture && assetKey(card.dataset.asset) === assetKey(texture.game_rel) && card.dataset.slot === texture.slot;
      card.setAttribute('aria-pressed', String(chosen));
    }
    api.highlight(active && selected ? texture || materialFocus ? {names} : {names:new Set([selected]), section:picked} : null);
    selectionRoute.replaceChildren();
    if (!selected) {
      selectionRoute.append(make('span', 'Select a surface to see its material and textures.'));
    } else {
      const trusted = verifiedBinding(info), textureCount = boundTextures(info).length;
      const meshNode = pieceLabel('strong', api.label(selected), picked ? 'mesh' : '');
      const matNode = pieceLabel('span', trusted ? leaf(info.game_rel) : 'Reference unverified', trusted ? 'material' : '');
      const texNode = pieceLabel('span', texture ? `${texture.slot} · ${names.size} slot(s)` : `${textureCount} texture${textureCount === 1 ? '' : 's'}`, textureCount ? 'texture' : '');
      selectionRoute.append(meshNode, make('span', '→', 'assembly-connection-arrow'),
        matNode, make('span', '→', 'assembly-connection-arrow'), texNode);
    }
    updateSurfaceLabel();
  }

  function renderEffects() {
    const section = currentSection(), info = selectedInfo();
    const key = JSON.stringify([api.state().project, section?.mesh_game_rel, verifiedBinding(info) ? info.game_rel : null]);
    if (key !== effectsKey) { effectsRequest?.abort(); effectsRequest = null; effectsKey = key; effectsPanel.scrollTop = 0; }
    if (effectsPanel.hidden) return;
    costumeEffects.sync();
    const scroll = effectsPanel.scrollTop;
    const host = $('assembly-effect-content'); host.replaceChildren();
    const result = effectResults.get(key);
    if (result) {
      const count = result.effects.length;
      if (count) host.append(make('p', `${count} VFX reference${count === 1 ? '' : 's'}`, 'assembly-effect-count'));
      for (const effect of result.effects) {
        const open = button(effect.name, () => api.effect(effect)); open.title = `${effect.game_rel}\nReferenced by ${effect.sources.join(', ')}`; host.append(open);
      }
      if (!result.effects.length) host.append(make('p', 'No direct VFX references found for this selection.', 'assembly-empty'));
      for (const warning of result.warnings) host.append(referenceWarning(warning));
      host.append(make('p', result.scope, 'assembly-empty'));
      effectsPanel.scrollTop = scroll;
      return;
    }
    host.append(make('p', 'Inspect the selected mesh and material’s package references. Effects that refer to a material from another asset are not indexed.', 'assembly-empty'));
    const inspect = button(effectsRequest ? 'Reading references…' : 'Inspect references', async () => {
      const controller = new AbortController(); effectsRequest = controller; renderEffects();
      try {
        const response = await api.fetch('/api/assembly_references', {method:'POST', signal:controller.signal,
          headers:{'Content-Type':'application/json'}, body:JSON.stringify({mesh_game_rel:section.mesh_game_rel, material_game_rel:verifiedBinding(info) ? info.game_rel : ''})});
        const result = await response.json();
        if (!response.ok || !result.ok) throw Error(result.error || 'References unavailable');
        if (key !== effectsKey || controller.signal.aborted) return;
        effectResults.set(key, result); effectsRequest = null; renderEffects();
      } catch (error) {
        if (controller.signal.aborted || key !== effectsKey) return;
        effectsRequest = null; renderEffects();
        host.append(referenceWarning('Could not read this mesh’s effect references. Try again.', error.message));
      }
    });
    inspect.disabled = !section?.mesh_game_rel || !!effectsRequest; host.append(inspect);
  }

  function clearLink() {
    meshHandoff = null;
    cancelMeshFlight?.(); cancelMeshFlight = null;
    cueSurface = null;
    worklight?.cue?.remove();
    worklight?.marker?.removeAttribute('data-binding-current'); worklight = null;
  }

  function destination(fromModel = false) {
    const {selected, data} = api.state();
    if (context.dataset.material !== selected) return null;
    if (fromModel && !texture) {
      const editor = $('viewport-material-editor');
      const title = editor?.dataset.material === selected && editor.querySelector('[data-colour-regions-target]');
      const regions = worklightTarget(title || null, 'regions');
      if (regions) return {bounds:regions, regions:true, marker:title};
    }
    const card = texture
      ? Array.from($('assembly-texture-cards').children).find(node =>
          texture.slot && texture.game_rel && node.dataset.slot === texture.slot && assetKey(node.dataset.asset) === assetKey(texture.game_rel))
      : context.querySelector('.assembly-material-card:not(:disabled)');
    if (!texture && assetKey(card?.dataset.asset) !== assetKey(data[selected]?.game_rel)) return null;
    const bounds = worklightTarget(card, texture ? 'texture' : 'material');
    return bounds ? {bounds, regions:false, marker:card} : null;
  }

  function pulse(hit = null) {
    clearLink();
    const info = selectedInfo(), mode = window.AtelierMotionPolicy?.mode();
    if (!active || document.hidden || panels.getAttribute('aria-expanded') === 'false' || !surface ||
        !verifiedBinding(info)) return;
    const fromModel = !!hit;
    const destinationPoint = destination(fromModel);
    if (!destinationPoint) return;
    const {bounds:target, regions, marker} = destinationPoint;
    const binding = {target, fromModel, regions, material:assetKey(info.game_rel), texture};
    if (stillWorklight.matches || !['calm','full'].includes(mode)) {
      // A selected destination remains explicit without overlaying the canvas or taking focus.
      marker.setAttribute('data-binding-current', '');
      worklight = {...binding, marker};
      return;
    }
    const geometry = hit?.point && api.worklightGeometry(hit);
    const cue = drawWorklight(body, target, texture ? 'texture' : 'material', mode, geometry,
      geometry && selection.getBoundingClientRect().top);
    cue.dataset.destination = regions ? 'colour-regions' : texture ? 'texture' : 'material';
    const settle = event => { if (event.target === cue && worklight?.cue === cue) clearLink(); };
    cue.addEventListener('animationend', settle);
    cue.addEventListener('animationcancel', settle);
    worklight = {...binding, cue};
  }

  function startMeshFlight() {
    const pending = meshHandoff;
    meshHandoff = null;
    const motion = window.AtelierAssetHandoff;
    const section = currentSection(), state = api.state();
    if (!pending || !motion || !active || section?.id !== pending.id || section.name !== state.selected ||
        pending.project !== state.project || !section.material.visible) return false;
    const row = Array.from($('assembly-sections').querySelectorAll('.assembly-section')).find(node =>
      node.dataset.section === section.id && node.getAttribute('aria-pressed') === 'true');
    const from = motion.visiblePoint(row?.querySelector('.assembly-piece[data-piece="mesh"]'),
      {clip:[geometryContent, $('assembly-sections')]});
    const to = from && api.sectionHandoffPoint(section);
    if (!from || !to) return false;
    cancelMeshFlight = motion.fly({piece:'mesh',from,to,valid:()=>{
      const latest = api.state();
      return active && !latest.loading && latest.project === pending.project && latest.selected === section.name &&
        currentSection()?.id === section.id && section.material.visible &&
        $('viewport-overlay').classList.contains('active') && panels.getAttribute('aria-expanded') !== 'false';
    }});
    return !!cancelMeshFlight;
  }

  function sync() {
    if (!active) return;
    const focusedReveal = document.activeElement?.closest('.assembly-library-reveal');
    const revealSource = focusedReveal && $('assembly-texture-actions').contains(focusedReveal) ? texture : null;
    const revealBinding = focusedReveal
      ? libraryBinding(hitSection(sections, surface), selectedInfo(), revealSource) : null;
    const state = api.state(); sections = modelSections(state.objects, state.metadata);
    if (state.selected !== lastMaterial) {
      if (surface?.name !== state.selected) {
        surface = null;
        clearLink();
      }
      texture = null;
      materialFocus = false;
      lastMaterial = state.selected;
    }
    if (surface && !hitSection(sections, surface)) { surface = null; clearLink(); }
    syncIsolation(); renderGeometry(); renderMaterial(); renderTextures(); renderEffects(); updateRelationships();
    api.signalChanged?.();
    if (focusedReveal && !focusedReveal.isConnected && document.activeElement === document.body) {
      libraryRevealControl(revealBinding)?.focus({preventScroll:true});
    }
    const info = state.data[state.selected];
    if (worklight) {
      const next = destination(worklight.fromModel);
      if (!verifiedBinding(info) || worklight.material !== assetKey(info.game_rel) || !next || next.regions !== worklight.regions ||
          worklight.texture?.slot !== texture?.slot || assetKey(worklight.texture?.game_rel) !== assetKey(texture?.game_rel) ||
          ['x','y','width','height'].some(key => Math.abs(next.bounds[key] - worklight.target[key]) > 1)) clearLink();
      else if (worklight.marker && next.marker !== worklight.marker) {
        worklight.marker.removeAttribute('data-binding-current');
        worklight.marker = next.marker;
        worklight.marker.setAttribute('data-binding-current', '');
      }
    }
    if (meshHandoff && startMeshFlight()) cueSurface = null;
    if (cueSurface) {
      const {hit, material} = cueSurface; cueSurface = null;
      if (surface === hit && state.selected === hit.name && hitSection(sections, hit)?.material.visible &&
          verifiedBinding(info) && material === assetKey(info.game_rel)) pulse(hit);
    }
    window.AtelierIcons?.createIcons({nodes:[geometry, context]});
  }
  function schedule() { if (!active || syncFrame) return; syncFrame = requestAnimationFrame(() => { syncFrame = 0; sync(); }); }
  function selectSidebarTab(tab) {
    if (tab !== effectsTab) costumeEffects.clear();
    for (const control of sidebarTabs) {
      const selected = control === tab;
      control.setAttribute('aria-selected', String(selected));
      control.tabIndex = selected ? 0 : -1;
      $(control.getAttribute('aria-controls')).hidden = !selected;
    }
    schedule();
  }
  for (const tab of sidebarTabs) tab.addEventListener('click', () => selectSidebarTab(tab));
  geometry.querySelector('[role="tablist"]').addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === 'Home' || (event.key !== 'End' && event.target === effectsTab) ? geometryTab : effectsTab;
    selectSidebarTab(next); next.focus();
  });
  function layout() {
    clearLink(); clearSurfaceLabel();
    texturesCollapsed = box.dataset.studioPane === 'textures' ? false
      : box.dataset.studioPane !== 'all' || (shelfChoice ?? shortStudio.matches);
    const sidebarExpanded = compactSidebar.matches ? compactSidebarOpen : !geometryCollapsed;
    box.classList.toggle('assembly-geometry-collapsed', geometryCollapsed);
    box.classList.toggle('assembly-sidebar-open', compactSidebarOpen);
    box.classList.toggle('assembly-textures-collapsed', texturesCollapsed);
    focusPanel.setAttribute('aria-expanded', String(sidebarExpanded));
    $('assembly-textures-collapse').setAttribute('aria-expanded', String(!texturesCollapsed));
    $('assembly-textures-collapse').setAttribute('aria-label', `${texturesCollapsed ? 'Expand' : 'Collapse'} textures`);
    geometryResize.setAttribute('aria-valuenow', Math.round(geometry.getBoundingClientRect().width));
    resourceResize.setAttribute('aria-valuenow', Math.round($('viewport-materials').getBoundingClientRect().width));
    api.resize();
  }
  shortStudio.addEventListener('change', () => { if (active && shelfChoice === null) { layout(); renderTextures(true); } });
  compactSidebar.addEventListener('change', () => { compactSidebarOpen = false; if (active) layout(); });
  $('assembly-search').addEventListener('input', event => { pendingReview = null; query = surfaceKey(event.target.value); renderGeometry(); updateRelationships(); });
  $('assembly-geometry-collapse').addEventListener('click', () => {
    if (compactSidebar.matches) compactSidebarOpen = false;
    else geometryCollapsed = true;
    layout(); focusPanel.focus();
  });
  focusPanel.addEventListener('click', () => {
    if (compactSidebar.matches) compactSidebarOpen = true;
    else geometryCollapsed = false;
    layout(); schedule(); sidebarTabs.find(tab => tab.tabIndex === 0)?.focus();
  });
  $('assembly-textures-collapse').addEventListener('click', () => { shelfChoice = !texturesCollapsed; layout(); renderTextures(true); updateReturnedFile(); });
  function mountResize(handle, property, minimum, maximum, direction) {
    const set = value => { clearLink(); clearSurfaceLabel(); const clamped = Math.round(Math.max(minimum, Math.min(maximum, value))); box.style.setProperty(property, `${clamped}px`); handle.setAttribute('aria-valuenow', clamped); api.resize(); };
    handle.setAttribute('aria-valuemin', minimum); handle.setAttribute('aria-valuemax', maximum);
    handle.addEventListener('pointerdown', event => {
      if (event.button !== 0) return;
      const width = handle === geometryResize ? geometry.getBoundingClientRect().width : $('viewport-materials').getBoundingClientRect().width;
      resizeState = {x:event.clientX, width}; handle.setPointerCapture(event.pointerId); event.preventDefault();
    });
    handle.addEventListener('pointermove', event => { if (handle.hasPointerCapture(event.pointerId) && resizeState) set(resizeState.width + direction*(event.clientX-resizeState.x)); });
    handle.addEventListener('pointerup', event => { if (handle.hasPointerCapture(event.pointerId)) handle.releasePointerCapture(event.pointerId); resizeState = null; });
    handle.addEventListener('keydown', event => {
      if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return; event.preventDefault();
      const width = handle === geometryResize ? geometry.offsetWidth : $('viewport-materials').offsetWidth;
      set(event.key === 'Home' ? minimum : event.key === 'End' ? maximum : width + direction*(event.key === 'ArrowRight' ? 16 : -16));
    });
  }
  mountResize(geometryResize, '--assembly-geometry-width', 160, 300, 1);
  mountResize(resourceResize, '--assembly-material-width', 260, 460, -1);
  function setPanelsVisible(visible, pane = visible ? 'all' : '') {
    if (box.dataset.studioPane === pane) return;
    if (!visible) { restoreIsolation(); clearLink(); clearSurfaceLabel(); }
    box.dataset.studioPane = pane;
    for (const tab of $('viewport-tools').querySelectorAll('[data-studio-open]')) {
      tab.setAttribute('aria-expanded', String(tab.dataset.studioOpen === pane));
    }
    panels.setAttribute('aria-expanded', String(pane === 'all'));
    panels.textContent = pane === 'all' ? 'Hide panels' : 'Show all panels';
    box.classList.toggle('assembly-panels-hidden', !visible);
    if (active) { layout(); renderTextures(true); schedule(); }
    api.resize();
  }
  materialBrowse.addEventListener('click', () => {
    materialBrowse.setAttribute('aria-expanded', String(materialBrowse.getAttribute('aria-expanded') === 'false'));
  });
  function setActive(value) {
    if (!value) costumeEffects.clear();
    active = !!value; box.classList.toggle('is-assembly', active);
    geometry.hidden = shelf.hidden = context.hidden = resourceResize.hidden = selection.hidden = focusPanel.hidden = materialBrowse.hidden = !active;
    if (!active) { pendingReview = null; restoreIsolation(); stage.removeAttribute('data-surface-isolated'); clearSurfaceLabel(); returnedBinding = null; updateReturnedFile(); clearLink(); clearThumbnailWork(); effectsRequest?.abort(); effectsRequest = null; api.highlight(null); }
    else { shelfSignature = ''; layout(); sync(); }
  }
  function reset() {
    pendingReview = null;
    clearSurfaceLabel();
    returnedBinding = null; updateReturnedFile();
    surface = texture = cueSurface = null; materialFocus = false; lastMaterial = null; sections = []; effectsKey = ''; effectResults.clear();
    candidateMaterial = null;
    compactSidebarOpen = false;
    selectSidebarTab(geometryTab);
    setPanelsVisible(false);
    materialBrowse.setAttribute('aria-expanded', 'false');
    effectsRequest?.abort(); effectsRequest = null; query = ''; $('assembly-search').value = '';
    releaseThumbnails(); shelfSignature = ''; clearLink(); api.highlight(null); schedule();
  }
  window.addEventListener('atelier:preferences', clearLink);
  stillWorklight.addEventListener('change', clearLink);
  window.addEventListener('resize', clearLink);
  window.addEventListener('resize', clearSurfaceLabel);
  for (const id of ['viewport-play','viewport-showcase','viewport-original','viewport-edited','viewport-wipe']) $(id)?.addEventListener('click', clearSurfaceLabel);
  $('viewport-animation').addEventListener('change', clearSurfaceLabel);
  $('viewport-scrub').addEventListener('input', clearSurfaceLabel);
  $('viewport-canvas').addEventListener('pointerdown', clearSurfaceLabel);
  document.addEventListener('visibilitychange', clearLink);
  document.addEventListener('visibilitychange', clearSurfaceLabel);
  $('viewport-canvas').addEventListener('pointerdown', clearLink);
  $('viewport-mat-section').addEventListener('scroll', clearLink);
  for (const node of [geometryContent, $('assembly-sections')]) node.addEventListener('scroll', clearLink);
  $('assembly-texture-cards').addEventListener('scroll', () => { if (texture) clearLink(); });
  window.addEventListener('atelier:project-assets', schedule);
  window.addEventListener('pagehide', () => { reset(); cancelAnimationFrame(syncFrame); });
  setActive(false);
  return {setActive, setPanelsVisible, sync:schedule, syncIsolation, restoreIsolation, reset, canEditCandidate, resolveLibraryBinding, resolveReviewedSlot, offerReviewedSections, lookRow, restoreLibraryBinding, clearWorklight:clearLink, clearSurfaceLabel, surfacePicked(hit) {
    pendingReview = null;
    clearLink(); clearSurfaceLabel();
    if (hit.point) labelHit = hit;
    surface = hit; texture = null; materialFocus = false; lastMaterial = hit.name;
    const info = api.state().data[hit.name];
    if (verifiedBinding(info)) cueSurface = {hit, material:assetKey(info.game_rel)};
    updateReturnedFile();
    schedule();
  },
    invalidateReferences() {costumeEffects.clear();effectsRequest?.abort();effectsRequest=null;effectResults.clear();schedule();},
    clearPickedSurface() {
      pendingReview = null;
      surface = cueSurface = null;
      returnedBinding = null;
      clearLink(); clearSurfaceLabel();
      schedule();
    },
    materialPreviewSection(name, info) {
      const {objects, metadata, data, selected} = api.state();
      if (!active || data[name] !== info || selected !== name) return null;
      return isolatedMaterialSection(modelSections(objects, metadata), name, info, surface?.name === name ? surface : null);
    },
    isolateMaterialPreview(name, info) {
      const target = this.materialPreviewSection(name, info);
      if (!target || !api.previewIsolation?.set(target)) return false;
      isolationOpener = target.id;
      clearLink(); clearSurfaceLabel();
      restorePreview.focus({preventScroll:true});
      return true;
    },
    active:() => active, selectedTexture:() => texture, selectedSurface:() => hitSection(sections, surface) ? surface : currentSection()};
}
