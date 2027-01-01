// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// One editable decal on an explicitly selected UV island. All drag previews are local.
import * as THREE from 'three';
import {buildAreaIndex} from './viewport-area-mask.js';
import {sectionsFor} from './viewport-area-recolour.js';
import {reviewMotionAllowed} from './viewport-review-motion.js';

function encodedTriangles(index, selected) {
  const values = new Float32Array(index.triangles.length * 7);
  let i = 0;
  for (const tri of index.triangles) {
    values[i++] = tri.id === selected ? 1 : 0;
    for (const point of tri.points) { values[i++] = point.u; values[i++] = point.v; }
  }
  const bytes = new Uint8Array(values.buffer);
  let raw = '';
  for (let j = 0; j < bytes.length; j += 16384)
    raw += String.fromCharCode(...bytes.subarray(j,j+16384));
  return btoa(raw);
}

function image(png) {
  const img = new Image();
  img.src = 'data:image/png;base64,' + png;
  return img.decode().then(() => img);
}

function canvas(width, height) {
  const result = document.createElement('canvas');
  result.width = width; result.height = height;
  return result;
}

function maskChannel(mask, width, height) {
  const layer = canvas(width, height), ctx = layer.getContext('2d');
  ctx.drawImage(mask,0,0,width,height);
  const pixels = ctx.getImageData(0,0,width,height);
  for (let i=0; i<pixels.data.length; i+=4) pixels.data[i+3] = pixels.data[i];
  ctx.putImageData(pixels,0,0);
  return layer;
}

export function createArtwork(api) {
  let panel, state, endContact;
  const settle = () => endContact?.();
  function confirmPlacement(edit, exact, mask) {
    if (!live(edit) || !edit.review || !reviewMotionAllowed(3) || !api.canContact?.() ||
        exact.width !== mask.width || exact.height !== mask.height) return;
    const base = edit.texture;
    const layer = canvas(exact.width,exact.height);
    const ink = maskChannel(mask,layer.width,layer.height), ctx = ink.getContext('2d');
    ctx.globalCompositeOperation = 'source-in';
    ctx.fillStyle = 'rgba(235,154,114,.25)';
    ctx.fillRect(0,0,layer.width,layer.height);
    const out = layer.getContext('2d');
    out.drawImage(exact,0,0);
    out.globalCompositeOperation = 'source-atop';
    out.drawImage(ink,0,0);
    const contact = new THREE.CanvasTexture(layer);
    contact.name = 'Artwork review contact';
    for (const key of ['wrapS','wrapT','flipY','channel','colorSpace','anisotropy']) contact[key] = base[key];
    const targets = [...edit.maps.keys()].filter(material => material.map === base);
    if (!targets.length) { contact.dispose(); return; }
    const still = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
    const events = [[window,'atelier:preferences'],[still,'change'],[document,'visibilitychange'],
      [window,'pagehide'],[window,'pointerdown'],[window,'keydown']];
    const stop = () => {
      clearTimeout(timer);
      for (const [object,event] of events) object.removeEventListener(event, stop, true);
      if (endContact === stop) endContact = null;
      for (const material of targets) if (material.map === contact) {
        material.map = base; material.needsUpdate = true;
      }
      api.retireTexture(contact);
      api.invalidate();
    };
    for (const material of targets) { material.map = contact; material.needsUpdate = true; }
    endContact = stop;
    const timer = setTimeout(stop,140);
    for (const [object,event] of events) object.addEventListener(event, stop, true);
    api.invalidate();
  }
  const live = edit => edit === state && edit?.project === api.project() && panel?.root.isConnected;
  function reset(focus=false) {
    settle();
    const old = state;
    state = null;
    if (!old) return;
    if (!old.saving) old.controller.abort();
    if (old?.texture) {
      for (const [material, map] of old.maps) if (material.map === old.texture) {
        material.map = map; material.needsUpdate = true;
      }
      api.retireTexture(old.texture);
      api.invalidate();
    }
    if (!panel) return;
    for (const item of panel.other) if (item) item.inert = false;
    panel.start.hidden = false;
    panel.body.hidden = panel.cancel.hidden = true;
    panel.body.inert = false;
    panel.cancel.disabled = false;
    panel.input.value = '';
    panel.status.textContent = '';
    if (focus) panel.start.focus();
  }
  function cancel() { if (!state?.saving) reset(true); }
  function focus() {
    panel?.cancel.focus();
    panel?.root.scrollIntoView({block:'nearest'});
  }
  function lock(busy) {
    panel.body.inert = busy;
    panel.cancel.disabled = !!state?.saving;
  }
  async function request(edit, action, payload) {
    const result = await AtelierJobs.run('/api/project/artwork/'+action,{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({game_rel:edit.path,...payload}),project:edit.project,signal:edit.controller.signal
    });
    if (!result.ok) throw Error(result.error || 'Could not check the artwork.');
    return result;
  }
  function showMap(edit, exact=null) {
    const {composite,source,mask,overlay,placement:p,art} = edit;
    const {width:w,height:h} = composite;
    const ctx = composite.getContext('2d');
    ctx.clearRect(0,0,w,h);
    ctx.drawImage(exact || source,0,0,w,h);
    if (art && !exact) {
      const ink = overlay.getContext('2d');
      ink.clearRect(0,0,w,h);
      ink.save();
      ink.translate(p.x*w,p.y*h); ink.rotate(p.angle*Math.PI/180);
      const width = p.width*w, height = width*art.height/art.width;
      ink.globalAlpha = p.opacity;
      ink.drawImage(art,-width/2,-height/2,width,height);
      ink.restore();
      ink.globalCompositeOperation = 'destination-in';
      ink.drawImage(mask,0,0);
      ink.globalCompositeOperation = 'source-over';
      ctx.globalCompositeOperation = 'source-atop';
      ctx.drawImage(overlay,0,0);
      ctx.globalCompositeOperation = 'source-over';
    }
    // Only the inspector dims the other islands. The 3D model uses the undimmed composite.
    const guide = panel.guide.getContext('2d');
    guide.clearRect(0,0,w,h);
    guide.drawImage(mask,0,0);
    guide.globalCompositeOperation = 'source-in';
    guide.drawImage(composite,0,0);
    guide.globalCompositeOperation = 'destination-over';
    guide.fillStyle = 'rgba(9,13,22,.78)'; guide.fillRect(0,0,w,h);
    guide.drawImage(composite,0,0);
    guide.globalCompositeOperation = 'source-over';
    edit.texture.needsUpdate = true;
    for (const [material,base] of edit.maps) if (material.map === base) {
      material.map = edit.texture; material.needsUpdate = true;
    }
    api.invalidate();
  }
  function sync(edit) {
    settle();
    edit.review = null;
    panel.back.hidden = true;
    panel.remove.hidden = !edit.data.saved;
    panel.fields.inert = false;
    panel.confirm.disabled = !edit.art;
    panel.confirm.textContent = 'Review artwork';
    for (const control of panel.controls) {
      const key = control.name;
      control.value = key === 'angle' ? edit.placement[key] : edit.placement[key]*100;
      control.nextElementSibling.textContent = control.value + (key === 'angle' ? '°' : '%');
    }
    panel.status.textContent = edit.art ? 'Drag on the UV map or click the model to move the artwork.' :
      'Choose a transparent PNG or drop it here. The lit area is the selected UV island.';
    showMap(edit);
  }
  function move(x,y) {
    if (!state?.placement || state.review || panel.body.inert) return;
    state.placement.x = Math.max(0,Math.min(1,x));
    state.placement.y = Math.max(0,Math.min(1,y));
    sync(state);
  }
  async function chooseFile(file) {
    const edit = state;
    if (!edit?.placement || edit.review || !file || panel.body.inert) return;
    lock(true);
    try {
      if (file.size > 8 * 1024 * 1024 || !/\.png$/i.test(file.name)) throw Error('Choose a PNG up to 8 MB.');
      const header = new DataView(await file.slice(0,24).arrayBuffer());
      if (header.byteLength < 24 || header.getUint32(0) !== 0x89504e47 || Math.max(header.getUint32(16),header.getUint32(20)) > 4096)
        throw Error('Choose a PNG up to 4096 by 4096 pixels.');
      const reader = new FileReader();
      const data = await new Promise((resolve,reject) => {
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.onerror = () => reject(Error('Could not open the image.'));
        reader.readAsDataURL(file);
      });
      const art = await image(data);
      if (!live(edit)) return;
      edit.art = art; edit.png = data;
      sync(edit);
    } catch (error) {
      if (live(edit)) panel.status.textContent = error.message;
    } finally {
      if (live(edit)) lock(false);
    }
  }
  async function pick(hit) {
    const edit = state;
    if (!live(edit) || edit.busy || edit.review) return;
    if (hit.name !== panel.name || !hit.uv) {
      panel.status.textContent = 'Click the selected material on the model.';
      return;
    }
    if (edit.placement) {
      if (edit.index.find(hit.object,hit.faceIndex) !== edit.selected) {
        panel.status.textContent = 'Pick the same island or cancel to start on another part.';
        return;
      }
      move(hit.uv.x,edit.flipY ? 1-hit.uv.y : hit.uv.y);
      return;
    }
    edit.busy = true;
    panel.status.textContent = 'Checking shared and mirrored pixels…';
    try {
      const source = api.source(hit);
      if (!source?.base?.image || hit.material.map !== source.base || source.base.channel !== 0)
        throw Error('Choose a material with a loaded diffuse texture on its first UV channel.');
      const {base,root,materialSet} = source;
      const {materials,sections} = sectionsFor(root,materialSet,base,false);
      const index = buildAreaIndex(sections,base.channel,base.flipY);
      const selected = index.find(hit.object,hit.faceIndex);
      if (!selected) throw Error('Could not find the selected surface.');
      const data = await request(edit,'open',{uv:encodedTriangles(index,selected)});
      if (!live(edit)) return;
      const [img,mask,art] = await Promise.all([image(data.image),image(data.mask),data.saved ? image(data.artwork) : null]);
      if (!live(edit)) return;
      const {width,height} = img;
      const composite = canvas(width,height);
      const texture = new THREE.CanvasTexture(composite);
      for (const key of ['wrapS','wrapT','flipY','channel','colorSpace','anisotropy']) texture[key] = base[key];
      Object.assign(edit,{data,art,png:data.artwork,source:img,texture,composite,index,selected,flipY:base.flipY,
        overlay:canvas(width,height),mask:maskChannel(mask,width,height),maps:new Map([...materials].map(m=>[m,m.map])),
        placement:data.placement || {x:hit.uv.x,y:base.flipY ? 1-hit.uv.y : hit.uv.y,width:.15,angle:0,opacity:1}});
      panel.guide.width = width; panel.guide.height = height;
      panel.body.hidden = false;
      panel.warning.textContent = [data.detached ? 'The old layer no longer matches. Saving replaces its layout and keeps the current image as the new base.' : '',
        data.warning || 'Other models using this texture can show the artwork too.',
        'A project ZIP includes the editable artwork.'].filter(Boolean).join(' ');
      panel.path.textContent = data.size.join(' × ')+' · '+edit.path;
      sync(edit);
      panel.choose.focus();
      panel.root.scrollIntoView({block:'nearest'});
    } catch (error) {
      if (live(edit)) { reset(true); panel.status.textContent = error.message; }
    } finally { edit.busy = false; }
  }
  async function submit(remove=false) {
    const edit = state;
    if (!live(edit) || edit.busy || !edit.data) return;
    settle();
    edit.busy = true;
    edit.saving = !!edit.review;
    lock(true);
    panel.status.textContent = edit.saving ? 'Saving the reviewed texture…' : 'Checking the final pixels…';
    try {
      const result = await request(edit,edit.saving ? 'apply' : 'preview',{
        surface:edit.data.surface,mask:edit.data.mask,artwork:edit.png,placement:edit.placement,
        remove:edit.review?.remove ?? remove,review:edit.review?.id,
        contact:!edit.saving && !remove && reviewMotionAllowed(3) && !!api.canContact?.()
      });
      if (!live(edit)) return;
      if (edit.saving) {
        reset();
        api.saved(result);
        window.toast?.(result.removed ? 'Artwork removed. The previous texture is back.' : 'Artwork saved to the mod tray.','success');
        return;
      }
      const exact = await image(result.image);
      if (!live(edit)) return;
      edit.review = {id:result.review,remove};
      showMap(edit,exact);
      if (!remove && result.changed > 0 && result.contact && reviewMotionAllowed(3)) {
        // Decoration never delays the exact review, or applies to a later review.
        const review = edit.review, deadline = performance.now() + 100;
        void image(result.contact).then(mask => {
          if (performance.now() < deadline && edit.review === review && !edit.saving && !edit.busy)
            confirmPlacement(edit,exact,mask);
        }).catch(() => {});
      }
      panel.fields.inert = true;
      panel.back.hidden = false;
      panel.remove.hidden = true;
      panel.confirm.disabled = false;
      panel.confirm.textContent = remove ? 'Remove layer' : 'Save artwork';
      panel.status.textContent = remove ? 'The previous texture is shown. Remove the editable layer to restore it.' :
        result.changed.toLocaleString() + ' pixels will change on this island. Alpha and other pixels stay untouched.';
    } catch (error) {
      if (live(edit)) panel.status.textContent = error.message;
    } finally {
      edit.busy = edit.saving = false;
      if (live(edit)) { lock(false); if (edit.review) panel.confirm.focus(); }
    }
  }
  function section(name,path,ordinary,footer) {
    const root = document.createElement('section');
    root.className = 'vp-artwork';
    root.setAttribute('aria-label','Artwork placement');
    root.innerHTML = `
      <button type="button" class="vp-art-start">Place artwork…</button>
      <div class="vp-art-body" hidden>
        <h4>Artwork layer</h4>
        <small class="vp-recolour-file"></small>
        <div class="vp-art-fields">
          <input type="file" accept=".png,image/png" hidden>
          <button type="button" class="vp-art-choose">Choose or drop a PNG</button>
          <canvas tabindex="0" aria-label="Selected UV island. Drag or use arrow keys to move the artwork."></canvas>
          <label>Width<input type="range" name="width" min="0.5" max="100" step="0.5"><output></output></label>
          <label>Angle<input type="range" name="angle" min="-180" max="180"><output></output></label>
          <label>Opacity<input type="range" name="opacity" min="1" max="100"><output></output></label>
        </div>
        <p class="vp-inspector-hint vp-art-warning"></p>
        <div class="vp-art-actions">
          <button type="button" class="vp-art-back" hidden>Back</button>
          <button type="button" class="vp-art-confirm primary">Review artwork</button>
          <button type="button" class="vp-art-remove" hidden>Review removal</button>
        </div>
      </div>
      <p role="status" class="vp-inspector-hint"></p>
      <button type="button" class="vp-art-cancel" hidden>Cancel artwork</button>`;
    const get = sel => root.querySelector(sel);
    const ui = panel = {name,root,other:[ordinary,footer],body:get('.vp-art-body'),guide:get('canvas'),
      start:get('.vp-art-start'),cancel:get('.vp-art-cancel'),input:get('input'),choose:get('.vp-art-choose'),
      status:get('[role=status]'),warning:get('.vp-art-warning'),path:get('small'),fields:get('.vp-art-fields'),
      confirm:get('.vp-art-confirm'),back:get('.vp-art-back'),remove:get('.vp-art-remove'),controls:root.querySelectorAll('input[type=range]')};
    ui.start.onclick = () => {
      if (!api.ready()) { ui.status.textContent = 'Finish loading or save your other edits first.'; return; }
      state = {path,project:api.project(),controller:new AbortController()};
      for (const item of ui.other) if (item) item.inert = true;
      ui.start.hidden = true;
      ui.cancel.hidden = false;
      ui.status.textContent = 'Click the model where the artwork should go. Press Esc to cancel.';
      ui.cancel.focus();
    };
    ui.cancel.onclick = cancel;
    ui.choose.onclick = () => ui.input.click();
    ui.input.onchange = () => { chooseFile(ui.input.files[0]); ui.input.value = ''; };
    for (const event of ['dragover','drop']) ui.fields.addEventListener(event,e=>{
      e.preventDefault(); e.stopPropagation();
      if (e.type === 'drop') chooseFile(e.dataTransfer.files[0]);
    });
    const point = e => {
      const r = ui.guide.getBoundingClientRect();
      move((e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height);
    };
    ui.guide.onpointerdown = e => { if (e.button===0) { ui.guide.setPointerCapture(e.pointerId); point(e); } };
    ui.guide.onpointermove = e => { if (ui.guide.hasPointerCapture(e.pointerId)) point(e); };
    ui.guide.onkeydown = e => {
      const step = {ArrowLeft:[-1,0],ArrowUp:[0,-1],ArrowRight:[1,0],ArrowDown:[0,1]}[e.key];
      if (!step || !state?.placement) return;
      e.preventDefault(); e.stopPropagation();
      const d = e.shiftKey ? 10 : 1;
      move(state.placement.x + d*step[0]/state.data.size[0],state.placement.y + d*step[1]/state.data.size[1]);
    };
    for (const control of ui.controls) control.oninput = () => {
      state.placement[control.name] = Number(control.value) / (control.name === 'angle' ? 1 : 100);
      sync(state);
    };
    ui.confirm.onclick = () => submit();
    ui.back.onclick = () => sync(state);
    ui.remove.onclick = () => submit(true);
    return root;
  }
  return {section,pick,settle,active:()=>!!state,focus,cancel,unmount(){ reset(); panel=null; }};
}
