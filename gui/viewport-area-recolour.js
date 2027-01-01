// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Opt-in, read-only Model Studio experiment. No project API writes or export.
import * as THREE from 'three';
import {buildAreaIndex, rasterAreaOwners, recolourAreas} from './viewport-area-mask.js';

function button(text, action) {
  const el=document.createElement('button');
  el.type='button'; el.textContent=text; el.addEventListener('click',action);
  return el;
}

export function sectionsFor(root, materialSet, base, readPixels=true) {
  const materials = new Set(), sections=[];
  root.traverse(mesh=>{
    if (!mesh.isMesh) return;
    const {geometry:g, material} = mesh;
    const count=g.index?.count ?? g.attributes.position?.count ?? 0;
    const slots=Array.isArray(material) ? material : [material];
    const groups=Array.isArray(material) ? g.groups : [{start:0,count,materialIndex:0}];
    for (const group of groups) {
      const current=slots[group.materialIndex], map=current?.map;
      if (!current || (!materialSet.has(current) && map!==base)) continue;
      if (!map || !map.image || (readPixels && (map.isCompressedTexture || map.isDataTexture)) || map.channel!==base.channel
        || map.flipY!==base.flipY || map.image.width!==base.image.width || map.image.height!==base.image.height
        || map.mapping!==THREE.UVMapping || map.rotation!==0 || map.offset.x!==0 || map.offset.y!==0
        || map.repeat.x!==1 || map.repeat.y!==1 || !map.matrixAutoUpdate)
        throw Error('A loaded surface uses a different or unsupported diffuse mapping.');
      const start=Math.max(group.start,g.drawRange.start);
      const end=Math.min(group.start+group.count,count,g.drawRange.start+g.drawRange.count);
      if (end<=start) continue;
      sections.push({mesh,start,end});
      materials.add(current);
    }
  });
  return {materials,sections};
}

const toRGB=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
const colours=['#704A2B','#151317','#576766','#67426D'];

export function createAreaRecolourProof(api) {
  let panel, state, linkedPick=0, armed=false;
  function update() {
    if (!panel) return;
    panel.pick.textContent=armed?'Cancel pick':state?.areas.size?'Pick another area':'Pick area on model';
    panel.pick.setAttribute('aria-pressed',String(armed));
    panel.clear.disabled=!armed&&!state;
    panel.link.hidden=!linkedPick;
    if(linkedPick) panel.link.textContent='Preview '+state.atlas.linked.get(linkedPick)+' linked areas';
    panel.ordinary?.toggleAttribute('inert', armed || !!state);
    if (panel.footer && panel.ordinary) panel.footer.toggleAttribute('inert', armed || !!state);
  }
  function clear(returnFocus=false) {
    armed=false; linkedPick=0;
    if (state) {
      for (const [material,map] of state.previous) if (material.map===state.preview) {
        material.map=map; material.needsUpdate=true;
      }
      api.retireTexture(state.preview);
      state=undefined;
      api.invalidate();
    }
    if (panel) {
      panel.rows.replaceChildren();
      panel.status.textContent='';
    }
    update();
    if (returnFocus) panel?.pick.focus();
  }
  function unmount() { clear(); panel=undefined; }
  function arm() {
    if (armed) {armed=false;update();panel.status.textContent='Pick cancelled.';return;}
    if (!api.ready()) {panel.status.textContent='Finish the other edits before trying an area preview.';return;}
    linkedPick=0;armed=true;update();panel.status.textContent='Click a part on this material. Drag to orbit. Esc clears the preview.';
  }
  function section(name, ordinary, footer) {
    const root=document.createElement('section'); root.className='vp-recolour vp-area-proof';
    root.setAttribute('aria-label','Area recolour preview');
    const title=document.createElement('h4'); title.textContent='Area recolour preview';
    const note=document.createElement('p'); note.className='vp-inspector-hint';
    note.textContent='Experimental preview only. Nothing is saved.';
    const controls=document.createElement('div'); controls.className='vp-recolour-region-actions';
    const pick=button('Pick area on model',arm), reset=button('Clear preview',()=>clear(true));
    const status=document.createElement('p');status.className='vp-inspector-hint';status.setAttribute('role','status');
    const rows=document.createElement('div'), link=button('',()=>applyArea(linkedPick,true));
    panel={name,ordinary,footer,pick,clear:reset,status,rows,link};
    controls.append(pick,reset,link);root.append(title,note,controls,rows,status);update();
    return root;
  }
  function prepare(hit) {
    const source=api.source(hit);
    if (!source?.base?.image || source.base!==hit.material.map) throw Error('This part has no ready, verified diffuse map.');
    const {base,root,materialSet}=source;
    const {materials,sections}=sectionsFor(root,materialSet,base);
    if (!materials.has(hit.material)) throw Error('Could not locate this material section on the mesh.');
    const {width,height}=base.image, scale=Math.min(1,1024/Math.max(width,height));
    if (!(width>0&&height>0)) throw Error('The source image has no usable dimensions.');
    const canvas=document.createElement('canvas');
    canvas.width=Math.max(1,Math.floor(width*scale));canvas.height=Math.max(1,Math.floor(height*scale));
    const context=canvas.getContext('2d',{willReadFrequently:true});
    context.drawImage(base.image,0,0,canvas.width,canvas.height);
    const pixels=context.getImageData(0,0,canvas.width,canvas.height);
    const islands=buildAreaIndex(sections,base.channel,base.flipY);
    const atlas=rasterAreaOwners(islands,canvas.width,canvas.height);
    const preview=new THREE.CanvasTexture(canvas);
    for (const key of ['wrapS','wrapT','flipY','channel','colorSpace','minFilter','magFilter','anisotropy','generateMipmaps'])
      preview[key]=base[key];
    return {pixels,atlas,islands,preview,context,areas:new Map(),includedLinked:new Set(),previous:new Map([...materials].map(m=>[m,m.map]))};
  }
  function render() {
    const {context,pixels,atlas,areas,preview,previous}=state;
    const result=recolourAreas(pixels.data,atlas,new Map([...areas].map(([id,entry])=>[id,toRGB(entry.colour)])),state.includedLinked);
    context.putImageData(new ImageData(result,pixels.width,pixels.height),0,0);
    preview.needsUpdate=true;
    for (const [material,map] of previous) if (material.map===map) { material.map=preview; material.needsUpdate=true; }
    api.invalidate();
  }
  function pick(hit) {
    if (!panel || !armed) return;
    if (hit.name!==panel.name) {panel.status.textContent='Click the selected material to pick an area.';return;}
    try {
      if (!state) state=prepare(hit);
      const id=state.atlas.aliases.get(state.islands.find(hit.object,hit.faceIndex));
      if (!id || !state.atlas.coverage.has(id)) throw Error('This area has no pixels at the preview resolution.');
      if (!state.atlas.exclusive.has(id)) throw Error('This area shares texture pixels with another part. It cannot be previewed separately.');
      if (state.atlas.linked.has(id) && !state.includedLinked.has(id)) {
        linkedPick=id;armed=false;update();
        panel.status.textContent='These parts use the same texture pixels. Preview them together or pick a different area.';
        panel.link.focus();
        return;
      }
      applyArea(id);
    } catch (error) {
      const message=error.message;
      if (!state?.areas.size) clear();
      else {armed=false;update();}
      panel.status.textContent=message;
    }
  }
  function applyArea(id, includeLinked=false) {
    if(!id || !state) return;
    if (!state.areas.has(id)) {
      if (state.areas.size>=8) { panel.status.textContent='This proof supports up to eight areas at once.'; return; }
      const number=state.areas.size+1, colour=colours[(number-1)%colours.length];
      const label=document.createElement('label');label.className='vp-recolour-row';label.textContent='Area '+number+' colour';
      const control=document.createElement('input');control.type='color';control.value=colour;
      const entry={colour,control};
      control.addEventListener('input',()=>{entry.colour=control.value;render();});
      label.append(control); panel.rows.append(label);state.areas.set(id,entry);
    }
    if(includeLinked) state.includedLinked.add(id);
    render();armed=false;linkedPick=0;update();state.areas.get(id).control.focus();
    const count=state.areas.size;
    const overlap=[...state.areas.keys()].some(area=>state.atlas.conflicts.has(area));
    panel.status.textContent=count+' '+(count===1?'area selection':'area selections')+' previewed.'
      +(overlap?' Partially shared pixels left unchanged.':'')+' No changes saved.';
  }
  return {section,unmount,clear,pick,picking:()=>armed,active:()=>armed||!!state};
}

