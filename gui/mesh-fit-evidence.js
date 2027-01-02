// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Temporary, display-only evidence for the exact fit token's two scenes.
import * as THREE from 'three';
import {attachmentRig, physicalWorld} from './viewport-attachments.js';

export function bookmarkFitCamera(camera, controls) {
  return {
    position:camera.position.toArray(), target:controls.target.toArray(),
    up:camera.up.toArray(), zoom:camera.zoom,
  };
}

export function restoreFitCamera(camera, controls, view) {
  camera.position.fromArray(view.position);
  controls.target.fromArray(view.target);
  camera.up.fromArray(view.up);
  camera.zoom = view.zoom;
  camera.updateProjectionMatrix();
  // Retain the current canvas aspect after resize; both panes still share this camera.
  controls.update();
}

function uniqueBones(root) {
  const counts = new Map();
  root.traverse(node=>{if(node.isBone)counts.set(node.name,(counts.get(node.name)||0)+1);});
  return counts;
}

function boneLineage(node, counts) {
  const parts = [];
  for (let bone=node;bone?.isBone;bone=bone.parent) {
    if (!bone.name || counts.get(bone.name)!==1) return null;
    parts.unshift(bone.name);
  }
  return parts;
}

export function fitRigAnchors(previews, proof) {
  const total = proof?.rig_bones;
  if (proof?.skeleton_preserved !== true || !Number.isInteger(total) || total<1 ||
      previews.length!==2 || previews.some(preview=>!preview?.scene)) return [];
  const rigs = previews.map(attachmentRig), counts = rigs.map(rig=>uniqueBones(rig.root));
  if (counts.some(map=>[...map.values()].reduce((n,count)=>n+count,0)!==total)) return [];
  const seen = [];
  for (const [name,original] of rigs[0].nodes) {
    const replacement = rigs[1].nodes.get(name);
    if (!replacement) continue;
    const first = boneLineage(original.node,counts[0]), second = boneLineage(replacement.node,counts[1]);
    if (!first || !second || first.length!==second.length || first.some((n,i)=>n!==second[i])) continue;
    // The cooked target rig was explicitly preserved, and both decoded joint
    // bases agree. Never infer surface identity from index, proximity or name.
    const a = original.physical.elements, b = replacement.physical.elements;
    if (!a.every((x,i)=>Number.isFinite(x) && Number.isFinite(b[i]) && Math.abs(x-b[i])<=1e-5)) continue;
    const nodes = [original,replacement];
    const rest = nodes.map(node=>new THREE.Vector3().setFromMatrixPosition(physicalWorld(node)));
    if (rest.every(point=>Number.isFinite(point.x+point.y+point.z))) seen.push({name,nodes,rest});
  }
  return seen.sort((a,b)=>a.name.localeCompare(b.name,'en-GB'));
}

export function fitRigWitness(anchor,camera,width,height) {
  if (!anchor || width<2 || height<1) return [];
  const half = Math.floor(width/2);
  return anchor.nodes.map((node,index)=>{
    const world = new THREE.Vector3().setFromMatrixPosition(physicalWorld(node));
    const distance = world.distanceTo(anchor.rest[index]);
    const screen = world.project(camera);
    const inside = [screen.x,screen.y,screen.z].every(v=>Number.isFinite(v) && Math.abs(v)<=1);
    return {
      distance,
      point:inside ? {x:index*half+(screen.x+1)*half/2, y:(1-screen.y)*height/2} : null,
    };
  });
}

export function createFitBookmarks(limit=6) {
  const marks=[];
  let sequence=0;
  return {
    list:()=>[...marks],
    add(time, view, note='') {
      if (!Number.isFinite(time) || time<0 || marks.length>=limit) return null;
      const mark={id:++sequence,time,view,note:String(note).trim().slice(0,48)};
      marks.push(mark);marks.sort((a,b)=>a.time-b.time || a.id-b.id);
      return mark;
    },
    next(id,time) {
      const index=marks.findIndex(mark=>mark.id===id);
      return index>=0 ? marks[(index+1)%marks.length] : marks.find(mark=>mark.time>time) || marks[0];
    },
    get:id=>marks.find(mark=>mark.id===id),
    clear:()=>{marks.length=0;},
    full:()=>marks.length>=limit,
  };
}

const node = (tag,text,cls) => {
  const el=document.createElement(tag);
  if (text) el.textContent=text;
  if (cls) el.className=cls;
  return el;
};
const button = text => {const el=node('button',text,'btn');el.type='button';return el;};
const describeMark = mark => mark.time.toFixed(2)+'s' + (mark.note ? ' · '+mark.note : '');

export function mountFitEvidence({host,evidenceHost,anchors,camera,controls,getTime,setTime,setRest,draw}) {
  const panel=node('details',null,'mesh-fit-evidence'), summary=node('summary','Review bookmarks and rig anchors');
  panel.append(summary);
  if(evidenceHost)evidenceHost.append(panel);
  else host.after(panel);
  const marks=createFitBookmarks();
  let chosen=null, ready=false, previewingRest=false, lastStatus='', lastWitness='', disposed=false;
  const bookmarkHint=node('p','Waiting for a compatible shared pose…');
  bookmarkHint.setAttribute('role','status');
  const note=node('input');note.type='text';note.placeholder='Optional note';note.maxLength=48;
  note.setAttribute('aria-label','Bookmark note');
  const menu=node('select');
  menu.setAttribute('aria-label','Mesh fit bookmark');
  const mark=button('Mark this moment'), next=button('Next mark'), compare=button('Check rest at mark');
  const tools=node('div',null,'mesh-fit-evidence-controls');
  tools.append(note,mark,menu,next,compare);panel.append(bookmarkHint,tools);
  const witnessHint=node('p',anchors.length ? 'Choose a verified matched rig anchor. Rig movement only; surface clearance is not measured.'
    : 'Rig anchor witness unavailable: the two decoded rigs do not prove a shared anchor.');
  const anchorSelect=node('select');
  anchorSelect.setAttribute('aria-label','Matched rig anchor');
  anchorSelect.append(new Option('No rig anchor',''));
  for (const [i,anchor] of anchors.entries()) anchorSelect.append(new Option(anchor.name,String(i)));
  anchorSelect.disabled=!anchors.length;
  const witnessText=node('p');witnessText.setAttribute('role','status');
  panel.append(witnessHint,anchorSelect,witnessText);

  const overlay=node('div',null,'mesh-fit-witness');
  overlay.setAttribute('aria-hidden','true');
  overlay.hidden=true;
  const pins=[node('span'),node('span')];overlay.append(...pins);host.append(overlay);

  function refresh(message) {
    const current=getTime(), saved=marks.get(chosen), all=marks.list();
    note.disabled=!ready || marks.full();
    mark.disabled=!ready || !Number.isFinite(current) || marks.full();
    menu.disabled=next.disabled=!ready || !all.length;
    compare.disabled=!ready || !saved;
    compare.textContent=previewingRest?'Return to marked pose':'Check rest at mark';
    menu.replaceChildren(new Option('Choose a mark',''),...all.map(item=>new Option(describeMark(item),String(item.id))));
    menu.value=saved ? String(saved.id) : '';
    if (message!==undefined && message!==lastStatus) {
      lastStatus=message; bookmarkHint.textContent=message;
    }
  }
  function openMark(saved) {
    if (!saved || !ready || disposed) return;
    chosen=saved.id;previewingRest=false;
    restoreFitCamera(camera,controls,saved.view);setTime(saved.time);
    refresh('Marked angle and pose restored, '+describeMark(saved)+'.');
  }
  mark.onclick=()=>{
    if (mark.disabled || disposed) return;
    const saved=marks.add(getTime(),bookmarkFitCamera(camera,controls),note.value);
    if (!saved) return;
    chosen=saved.id;previewingRest=false;note.value='';
    refresh(marks.full()?'Six temporary marks saved for this fit.':'Marked '+describeMark(saved)+'.');
  };
  menu.onchange=()=>openMark(marks.get(Number(menu.value)));
  next.onclick=()=>openMark(marks.next(chosen,getTime()));
  compare.onclick=()=>{
    const saved=marks.get(chosen);
    if (!saved || !ready || disposed) return;
    if (previewingRest) { openMark(saved); return; }
    restoreFitCamera(camera,controls,saved.view);setRest();previewingRest=true;
    refresh('Rest pose at the marked camera angle. Return to the marked pose to compare.');
  };
  anchorSelect.onchange=draw;
  panel.addEventListener('toggle',draw);
  refresh();

  return {
    available(value) {
      ready=value;
      refresh(ready?'Marks last only while this fit is open.':'Bookmarking unavailable without a compatible pose on both previews.');
    },
    poseChanged() {previewingRest=false;refresh();},
    draw(width,height) {
      if (disposed) return;
      const anchor=panel.open && anchorSelect.value!=='' ? anchors[Number(anchorSelect.value)] : null;
      const samples=anchor ? fitRigWitness(anchor,camera,width,height) : [];
      overlay.hidden=!samples.length;
      for (const [i,pin] of pins.entries()) {
        const point=samples[i]?.point;
        pin.hidden=!point;
        if(point){pin.style.left=point.x+'px';pin.style.top=point.y+'px';}
      }
      const cm=sample=>Number.isFinite(sample?.distance)?(sample.distance*100).toFixed(2)+' cm':'unavailable';
      const status=anchor ? anchor.name+' · Rest-to-current shift: original '+cm(samples[0])+', replacement '+cm(samples[1])+'.' : '';
      if (status!==lastWitness){lastWitness=status;witnessText.textContent=status;}
    },
    dispose() { disposed=true;marks.clear();overlay.remove();panel.remove(); },
  };
}
