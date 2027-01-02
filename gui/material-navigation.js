// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// The material form owns the values. This module only chooses which rows and
// which existing preview to show, including when history rebuilds the form.
window.AtelierMaterialNavigation = (() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const host = () => byId('mat-body').parentElement;
  let rail;
  function clear() {
    window.AtelierViewerRail.clear(host());
    rail = null;
    const preview = byId('dye-prev');
    if (preview?.dataset.url) URL.revokeObjectURL(preview.dataset.url);
    byId('mat-dye-stage').replaceChildren();
    byId('mat-dye-stage').hidden = true;
    byId('mat-stage').removeAttribute('data-tool-hidden');
    byId('mat-dirty').textContent = '';
  }
  function mount(editor, direct, enteringDirect) {
    const body = byId('mat-body'), dye = byId('mat-dye-stage');
    const regions = new Map();
    for (const group of body.querySelectorAll(':scope > .mat-parameter-group')) {
      const name = group.dataset.matGroup;
      const region = /^Dye region (\d+)$/.exec(name);
      if (region) regions.set(region[1], group);
      const tool = region ? 'regions' : name === 'Textures' ? 'textures'
        : name === 'Scalars' ? 'values' : name === 'Replacement' ? 'file' : 'colours';
      group.dataset.toolPane = tool === 'file' ? tool : tool + ' find';
    }
    const select = byId('mat-region-choice');
    for (const index of regions.keys()) select.add(new Option('Region ' + index, index));
    select.closest('label').hidden = !regions.size;
    if (regions.has(editor.selectedRegion)) select.value = editor.selectedRegion;
    const hasColours = body.querySelector('.mat-colour-cards, [data-tool-pane="colours find"]');
    const hasDye = editor.dyeable && !direct;
    const hasRegions = hasDye || regions.size;
    const hasTextures = editor.dyeable || body.querySelector('.mat-textures');
    const hasFields = body.querySelector('.mat-parameter');
    const tools = [
      hasRegions && {key:'regions', label:'Regions', icon:'palette', title:'Dye regions', hint:regions.size
        ? 'Pick a region, then change a dye to recolour every area that uses it.'
        : 'Use the region map to see where each dye applies. This material has no editable dye colours.'},
      hasColours && {key:'colours', label:'Colours', icon:'pipette', title:'Surface colours',
        hint:'Choose a swatch or type a colour. Open its levels to change brightness and transparency.'},
      hasTextures && {key:'textures', label:'Textures', icon:'layers', title:'Texture slots',
        hint:'Choose an image for a slot. Changes here save immediately.'},
      body.querySelector('[data-tool-pane="values find"]') && {key:'values', label:'Values', icon:'sliders-horizontal',
        title:'Material values', hint:'Drag a slider or type a number. The sample shows supported changes.'},
      hasFields && {key:'find', label:'Find', icon:'search', title:'Find a setting',
        hint:'Search every setting in this material or review just the ones you changed.'},
      {key:'file', label:'File', icon:'folder', title:'Material file'},
    ].filter(Boolean);

    function chooseRegion() {
      editor.selectedRegion = select.value;
      for (const [key, group] of regions) {
        group.toggleAttribute('data-tool-hidden', key !== select.value);
        if (key === select.value) group.open = true;
      }
      const first = regions.get(select.value)?.querySelector('[data-color-index]');
      if (first && !regions.get(select.value).querySelector('.is-palette-target')) {
        _setMatActiveColor(Number(first.dataset.colorIndex));
      }
    }
    select.addEventListener('change', chooseRegion);
    const picture = body.querySelector('#dye-prev');
    dye.replaceChildren();
    if (picture) {
      const caption = document.createElement('span');
      caption.textContent = picture.alt;
      dye.append(picture, caption);
    }
    const initial = enteringDirect || (direct && !rail) ? 'textures'
      : (!direct && editor.returnToDyes) ? 'regions'
      : rail?.active ?? (!hasDye && hasColours ? 'colours' : undefined);
    delete editor.returnToDyes;
    rail = window.AtelierViewerRail.mount(host(), {
      label:'Material tools', controls:body, tools, initial,
      onChange(key) {
        // Filtering belongs to Find. Keep the query when leaving it without
        // accidentally excluding controls in the other tools.
        applyMatFilter();
        if (key === 'regions') chooseRegion();
        if (key === 'colours') {
          const first = body.querySelector('[data-tool-pane~="colours"] [data-color-index]');
          if (first && !body.querySelector('[data-tool-pane~="colours"] .is-palette-target')) {
            _setMatActiveColor(Number(first.dataset.colorIndex));
          }
        }
        if (key === 'textures' || key === 'values') {
          const group = body.querySelector('details[data-tool-pane~="' + key + '"]');
          if (group) group.open = true;
        }
        if (key) editor.previewDye = !!picture && !['values','colours'].includes(key);
        dye.hidden = !picture || !editor.previewDye;
        byId('mat-stage').toggleAttribute('data-tool-hidden', !dye.hidden);
      },
    });
  }
  function reveal(field) {
    const part = field.closest('[data-tool-pane]');
    if (!part || !rail) return;
    const [key] = part.dataset.toolPane.split(' ');
    if (key === 'regions') byId('mat-region-choice').value = part.dataset.matGroup.split(' ').pop();
    if (!field.getClientRects().length) rail.show(key);
    for (let el = field.parentElement; el; el = el.parentElement) {
      if (el.tagName === 'DETAILS') el.open = true;
    }
  }
  return {clear, mount, reveal};
})();
