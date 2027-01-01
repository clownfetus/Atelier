// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Still references are separate from the editable material and the original/edited wipe. */
import { materialProofRows, materialProofSnapshot } from './viewport-proof.js';
import {lookBinding, matchedLookBindings} from './viewport-look-bindings.js';

const endpoint = '/api/project/view_references';
const byId = id => document.getElementById(id);
const textHash = data => digest(new TextEncoder().encode(JSON.stringify(data)));
async function digest(bytes) {
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
  return Array.from(hash, byte => byte.toString(16).padStart(2,'0')).join('');
}

async function snapshot(api) {
  const still = api.capture(), pose = api.pose();
  const {chroma} = api.identity();
  const buffers = new Map(), meshes = [];
  const add = attr => {
    const array = attr?.isInterleavedBufferAttribute ? attr.data.array : attr?.array;
    if (!array) return null;
    if (!buffers.has(array)) buffers.set(array, buffers.size);
    return buffers.get(array);
  };
  const parts = api.objects().map(obj => {
    const mesh = api.meshPath(obj);
    if (obj.loaded !== false) obj.root.traverse(node => {
      const g = node.geometry;
      if (!node.isMesh || !g) return;
      meshes.push([mesh, add(g.index), ...['position','normal','uv','uv1','skinIndex','skinWeight'].map(k=>add(g.attributes[k])),
        g.groups.map(({start,count,materialIndex}) => [start,count,materialIndex])]);
    });
    return {mesh, visible:!!obj.root.visible, hand:obj.hand || ''};
  });
  const {data,edited,showAbilityWeapons} = api.materials();
  const materials = [], links = [];
  for (const name of Object.keys(data).sort()) {
    const info = data[name];
    if (!info) continue;
    const params = materialProofSnapshot(info) || {colors:[], scalars:[]};
    for (const colour of params.colors) {
      const draft = edited[name]?.[colour.name] || colour.rgba;
      colour.rgba = [draft[0],draft[1],draft[2],draft[3] ?? 1];
    }
    materials.push({name, ...params, path:info.game_rel || '',
      visible:!(info.hidden || info.preview_hidden), binding:lookBinding(info)});
    links.push([name, info.mesh_game_rel, info.slot_index, info.preview_game_rel,
      Object.entries(info.textures || {}).sort(), Object.entries(info.tex_ver || {}).sort()]);
  }
  const draft = !!api.pending();
  const recipe = textHash([chroma, materials, links, showAbilityWeapons, draft]);
  const hashes = await Promise.all(Array.from(buffers.keys(), digest));
  const geometry = await textHash([meshes,hashes]);
  return {name:'Current view', id:'', image:still.image, state:{...still.state, pose, parts, materials, draft,
    geometry, recipe:await recipe, chroma, showAbilityWeapons}};
}

function changes(left, right) {
  const before = new Map(left.materials.map(row => [row.name,row]));
  const rows = [];
  for (const row of right.materials) {
    const base = before.get(row.name);
    if (base && row.path === base.path) {
      for (const delta of materialProofRows(base,row)) rows.push(row.name+' · '+delta.name+' · '+delta.before+' → '+delta.after);
    }
  }
  return rows;
}

import { playAngleBeat } from './viewport-capture-preview.js';

export function createSavedLooks(api) {
  const openButton = byId('viewport-saved-looks');
  if (!openButton) return;
  const dialog = document.createElement('dialog');
  dialog.id = 'saved-looks';
  dialog.setAttribute('aria-labelledby','look-title');
  dialog.innerHTML = `
    <header class="ar-head"><div><h2 id="look-title">Saved looks</h2><p class="ar-path"></p></div>
      <button class="sb-clear" aria-label="Close saved looks" type="button">×</button></header>
    <div class="ar-body">
      <form><label>Current view<input name="name" required maxlength="64" autocomplete="off" placeholder="Name this look"></label>
        <button type="submit" class="btn primary">Save look</button></form>
      <p role="status"></p>
      <div class="look-choices">
        <label>Left<select aria-label="Left look"></select></label>
        <label>Right<select aria-label="Right look"></select></label>
      </div>
      <div class="look-stills"><img alt="Left look"><img alt="Right look">
        <input type="range" aria-label="Compare looks divider" min="0" max="100" value="50" hidden></div>
      <div class="look-facts"><span></span><span></span></div>
      <label class="look-toggle"><input type="checkbox"> Slide to compare</label>
      <div class="look-beat-controls" hidden>
        <button class="btn" data-beat-play type="button">Preview camera beats</button>
        <button class="btn" data-beat-stop type="button" disabled>Stop preview</button>
        <span class="muted">Camera only. Does not change the turntable or working view.</span>
      </div>
      <div class="look-beat-preview" hidden><canvas aria-label="Saved camera angle preview"></canvas></div>
      <p class="look-warning" hidden></p>
      <details hidden><summary></summary><ul></ul></details>
      <details class="look-exact-links" hidden><summary>Matched materials and maps</summary><p></p><ul></ul></details>
      <p class="muted">Restoring a view changes the camera, pose and lighting. Your edits and visible parts stay as they are.
        These stills stay local and are excluded from exports.</p>
    </div>
    <footer class="ar-foot">
      <button class="btn look-remove" type="button" hidden>Remove</button>
      <button class="btn look-cancel" type="button" hidden>Cancel</button>
      <button class="btn look-close" type="button">Close</button>
      <button class="btn look-restore" type="button" disabled>Restore left view</button>
    </footer>`;
  document.body.append(dialog);
  const one = selector => dialog.querySelector(selector);
  const status = one('[role=status]'), input = one('form input'), save = one('form button');
  const sides = [...dialog.querySelectorAll('select')], labels = [...dialog.querySelectorAll('.look-facts span')];
  const stills = one('.look-stills'), images = [...stills.querySelectorAll('img')];
  const toggle = one('.look-toggle input'), slider = one('input[type=range]');
  const warn = one('.look-warning'), details = one('details'), exact = one('.look-exact-links');
  const remove = one('.look-remove'), cancel = one('.look-cancel'), restore = one('.look-restore');
  const beatControls = one('.look-beat-controls'), beatStage = one('.look-beat-preview');
  const beatCanvas = beatStage.querySelector('canvas'), play = one('[data-beat-play]'), stop = one('[data-beat-stop]');
  let session, stopBeat = null;
  function endBeat({hide=true}={}) {
    stopBeat?.(); stopBeat = null; stop.disabled = true;
    if (hide) {beatStage.hidden = true; beatCanvas.width=beatCanvas.height=0;}
  }
  function validPair(ctx) {
    return !!(current(ctx) && api.paintAngleBeat && ctx.left?.id && ctx.right?.id &&
      ctx.left.id !== ctx.right.id && [ctx.left,ctx.right].every(look=>look.state.geometry===ctx.live.state.geometry &&
        look.state.camera && Array.isArray(look.state.camera.position)));
  }
  play.onclick = () => {
    const ctx=session;
    if (!ctx || !validPair(ctx)) return;
    endBeat(); beatStage.hidden = false; stop.disabled = false;
    status.textContent = 'Previewing saved camera angles…';
    try {
      stopBeat = playAngleBeat({left:ctx.left.state.camera,right:ctx.right.state.camera,
        valid:()=>validPair(ctx),
        paint:camera=>api.paintAngleBeat(beatCanvas,camera),
        done:()=>{endBeat({hide:false});status.textContent='At the exact saved end angle. Your working camera is unchanged.';},
        failed:error=>{endBeat();status.textContent=error.message;},
      });
    } catch (error) { endBeat(); status.textContent=error.message; }
  };
  stop.onclick = () => {endBeat();status.textContent='Camera preview stopped.';play.focus({preventScroll:true});};
  dialog.addEventListener('pointerdown', event => {
    if (stopBeat && event.target!==stop && event.target!==play) {
      endBeat(); status.textContent='Camera preview stopped.';
    }
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) endBeat(); });
  const current = ctx => dialog.open && session === ctx && ctx.project === window.atelierProject() &&
    ctx.generation === api.identity().generation;
  const url = (ctx, id) => endpoint+'?'+new URLSearchParams({mesh:ctx.mesh, form:ctx.form, ...(id ? {id} : {})});
  async function request(ctx, path, body) {
    const opts = body ? {method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...body,mesh:ctx.mesh,form:ctx.form})} : {};
    const result = await api.fetch(path,opts,ctx.project).then(r=>r.json());
    if (!current(ctx)) throw Error('The active view changed.');
    if (!result.ok) throw Error(result.error || 'Could not open these looks.');
    return result;
  }
  function close() {
    if (!session) return;
    const ctx = session; session = null; endBeat(); beatControls.hidden = true;
    if (ctx.generation === api.identity().generation && !ctx.restored) api.resume(ctx.playing);
    images.forEach(image=>image.removeAttribute('src'));
    dialog.close();
    if (byId('viewport-overlay')?.classList.contains('active')) {
      byId('viewport-capture-menu').querySelector('summary').focus({preventScroll:true});
    }
  }
  function resetRemoval() {
    cancel.hidden = true;
    remove.textContent = 'Remove left look';
  }
  function busy(waiting) {
    sides.forEach(select => select.disabled = waiting);
    save.disabled = waiting || !session?.live;
    remove.disabled = restore.disabled = waiting || !sides[0].value || !session?.left;
  }
  function showPair(ctx, left, right) {
    ctx.left = left; ctx.right=right; beatControls.hidden=!validPair(ctx);
    [left,right].forEach(({name,image,state}, i) => {
      images[i].src = image; images[i].alt = name;
      const shown = state.parts.filter(part=>part.visible).length;
      const light = [...byId('viewport-lighting').options].find(option=>option.value === state.lighting);
      labels[i].textContent = [state.pose.label || 'Rest pose', ...(state.pose.clip ? [state.pose.time.toFixed(2)+' s'] : []),
        light?.text || state.lighting, shown+' of '+state.parts.length+' visible', ...(state.draft ? ['With drafts'] : [])].join(' · ');
    });
    const notes = [];
    for (const item of new Set([left,right])) {
      if (!item.id) continue;
      const differences = [];
      if (item.state.geometry !== ctx.live.state.geometry) differences.push('geometry');
      if (item.state.recipe !== ctx.live.state.recipe) differences.push('material or texture recipe');
      if (JSON.stringify(item.state.parts) !== JSON.stringify(ctx.live.state.parts)) differences.push('visible parts');
      if (differences.length) notes.push(item.name+' differs from the current view in '+differences.join(', ')+'.');
    }
    if (Math.abs(left.state.camera.aspect-right.state.camera.aspect) > .005) {
      notes.push('The view sizes differ. Images keep their original proportions.');
    }
    warn.textContent = notes.join(' '); warn.hidden = !notes.length;
    const diff = changes(left.state,right.state);
    details.hidden = !diff.length;
    one('summary').textContent = diff.length+' changed material '+(diff.length === 1 ? 'value' : 'values');
    one('ul').replaceChildren(...diff.map(text=>{const li=document.createElement('li');li.textContent=text;return li;}));
    const pair = matchedLookBindings(left.state,right.state);
    exact.hidden = false;
    exact.querySelector('p').textContent = pair.note;
    exact.querySelector('ul').replaceChildren(...pair.rows.map(row => {
      const item = document.createElement('li');
      item.textContent = row.name+' · slot '+row.slot+' · '+row.path+' · '+row.mesh;
      // Focus the live section only on an explicit request. A comparison
      // must never apply an edit, change the selected surface or move the view.
      if (row.changed && right.state.geometry === ctx.live.state.geometry && api.lookRow?.(row)) {
        const jump = document.createElement('button');
        jump.type = 'button';
        jump.className = 'btn';
        jump.textContent = 'Show in Assembly';
        jump.setAttribute('aria-label', 'Show '+row.name+' in Assembly');
        jump.onclick = () => {
          if (!current(ctx) || ctx.left !== left || ctx.right !== right || sides.some(side => side.disabled)) return;
          const target = api.lookRow(row);
          if (!target) {
            status.textContent = 'This slot is no longer visible in Assembly.';
            return;
          }
          close();
          target.scrollIntoView({block:'nearest', inline:'nearest', behavior:'instant'});
          target.focus({preventScroll:true});
          window.AtelierNorthContinuity?.destination(target);
        };
        item.append(' ', jump);
      }
      if (row.maps.length) {
        const maps = document.createElement('ul');
        for (const map of row.maps) {
          const line = document.createElement('li');
          line.textContent = map.slot+' · '+map.path+(map.changed ? ' · Different texture revision' : '');
          maps.append(line);
        }
        item.append(maps);
      }
      return item;
    }));
    remove.hidden = !left.id;
    restore.disabled = !left.id;
    toggle.disabled = !ctx.items.length;
    if (toggle.disabled) toggle.checked = false;
    toggle.onchange();
    status.textContent = !ctx.items.length ? 'Save a look, then return here after editing to compare it.' :
      ctx.items.length+' of '+ctx.limit+' saved for this form.'+(ctx.unavailable ? ' Some saved looks could not be read.' : '');
  }
  async function display(ctx) {
    endBeat(); beatControls.hidden = true;
    busy(true); resetRemoval(); ctx.left = ctx.right = null;
    status.textContent = 'Opening looks…';
    const read = id => id ? request(ctx,url(ctx,id)) : Promise.resolve(ctx.live);
    try {
      const [left,right] = await Promise.all(sides.map(side=>read(side.value)));
      if (current(ctx)) showPair(ctx,left,right);
    } catch (error) {
      if (current(ctx)) {
        status.textContent = error.message;
        images.forEach(image=>image.removeAttribute('src'));
        labels.forEach(label=>label.textContent='');
        warn.hidden = details.hidden = exact.hidden = true;
      }
    } finally { if (current(ctx)) busy(false); }
  }
  async function refresh(ctx, select) {
    const result = await request(ctx,url(ctx));
    ctx.items = result.looks; ctx.limit = result.limit; ctx.unavailable = result.unavailable;
    for (const side of sides) side.replaceChildren(new Option('Current view',''), ...ctx.items.map(item=>new Option(item.name,item.id)));
    sides[0].value = select || ctx.items[0]?.id || '';
    await display(ctx);
  }
  async function open() {
    if (session) return;
    const identity = api.identity();
    byId('viewport-capture-menu').open = false;
    if (!identity.project || !identity.mesh) { api.notify('Open a project and a costume to save looks.','warning'); return; }
    const ctx = session = {...identity, playing:api.pause()};
    input.value = ''; toggle.checked = false; slider.value = '50';
    warn.hidden = details.hidden = remove.hidden = cancel.hidden = true;
    labels.forEach(label=>label.textContent='');
    sides.forEach(side=>side.replaceChildren());
    toggle.onchange(); resetRemoval(); busy(true);
    one('.ar-path').textContent = [ctx.project,byId('viewport-title').textContent || ctx.skin || ctx.mesh.split('/').at(-1),
      ctx.form==='gameplay' ? 'Gameplay' : 'Lobby '+ctx.form.slice(6)].join(' · ');
    status.textContent = 'Reading the current view…';
    dialog.showModal();
    try {
      ctx.live = await snapshot(api);
      if (!current(ctx)) return;
      await refresh(ctx);
      if (current(ctx)) input.focus({preventScroll:true});
    } catch (error) {
      if (current(ctx)) { status.textContent = error.message; busy(false); }
    }
  }
  one('form').onsubmit = async event => {
    event.preventDefault();
    const ctx = session;
    if (!ctx?.live || save.disabled) return;
    busy(true); resetRemoval();
    try {
      const result = await request(ctx,endpoint,{image:ctx.live.image,state:ctx.live.state,name:input.value.trim()});
      input.value = '';
      await refresh(ctx,result.id);
    } catch (error) { if (current(ctx)) {status.textContent = error.message; busy(false);} }
  };
  remove.onclick = async () => {
    const ctx = session;
    if (!ctx?.left?.id || remove.disabled) return;
    if (cancel.hidden) {
      remove.textContent = 'Confirm removal';
      status.textContent = 'Remove “'+ctx.left.name+'” from this project?';
      cancel.hidden = false;
      return;
    }
    busy(true); resetRemoval();
    try { await request(ctx,endpoint+'/delete',{id:ctx.left.id}); await refresh(ctx); }
    catch (error) { if (current(ctx)) {status.textContent = error.message; busy(false);} }
  };
  cancel.onclick = () => { resetRemoval(); status.textContent = 'Saved look kept.'; };
  restore.onclick = async () => {
    const ctx = session;
    if (!ctx?.left?.id || restore.disabled) return;
    busy(true); resetRemoval();
    try {
      const matches = ctx.live.state.geometry === ctx.left.state.geometry;
      const pose = matches && await api.restorePose(ctx.left.state.pose);
      if (!current(ctx)) return;
      api.restore(ctx.left.state);
      ctx.restored = true;
      close();
      if (pose === true) api.acknowledgePose?.();
      api.notify(pose ? 'View restored. Your edits are unchanged.' :
        'Camera and lighting restored. The pose could not be matched.', pose ? 'info' : 'warning');
    } catch (error) { if (current(ctx)) {status.textContent = error.message; busy(false);} }
  };
  toggle.onchange = () => {
    stills.classList.toggle('is-wipe',toggle.checked);
    slider.hidden = !toggle.checked;
    slider.oninput();
  };
  slider.oninput = () => stills.style.setProperty('--look-cut', slider.value+'%');
  for (const select of sides) select.onchange = () => display(session);
  dialog.addEventListener('cancel', event => {event.preventDefault();close();});
  one('.sb-clear').onclick = one('.look-close').onclick = close;
  window.addEventListener('atelier:project-assets',()=>{
    if (session && !current(session)) close();
  });
  openButton.addEventListener('click',open);
  return {close};
}
