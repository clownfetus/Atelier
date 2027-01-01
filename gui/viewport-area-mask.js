// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Experimental CPU mask builder for resolved, single-tile base-colour UVs.
export function buildAreaIndex(sections, channel, flipY) {
  const facesByMesh = new Map(), triangles = [];
  const attribute = channel === 0 ? 'uv' : 'uv' + channel;
  const parents = [];
  function root(i) {
    while (i !== parents[i]) { parents[i] = parents[parents[i]]; i = parents[i]; }
    return i;
  }
  for (const {mesh,start,end} of sections) {
    const g = mesh.geometry, pos = g.attributes.position, uv = g.attributes[attribute], index = g.index;
    if (!pos || uv?.itemSize !== 2 || g.morphAttributes?.[attribute]?.length)
      throw Error('This surface has no supported static UV channel.');
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end > (index?.count ?? pos.count)
      || start % 3 || end % 3 || end <= start) throw Error('The material section has invalid triangle bounds.');
    let faces = facesByMesh.get(mesh);
    if (!faces) { faces = new Map(); facesByMesh.set(mesh, faces); }
    const edges = new Map(), vertices = new Map();
    function vertex(i) {
      if (vertices.has(i)) return vertices.get(i);
      if (!Number.isInteger(i) || i < 0 || i >= uv.count || i >= pos.count) throw Error('Incomplete mesh data.');
      const x=pos.getX(i), y=pos.getY(i), z=pos.getZ(i), u=uv.getX(i), v=uv.getY(i);
      if (![x,y,z,u,v].every(Number.isFinite) || u<0 || u>1 || v<0 || v>1)
        throw Error('Area preview needs finite UVs inside one 0–1 tile.');
      // A shared position AND UV edge rejoins duplicated GLB vertices but not
      // disconnected parts with stacked UVs (nor faces only touching a vertex).
      const point = {key:[x,y,z,u,v].join(','),u,v:flipY?1-v:v};
      vertices.set(i,point);
      return point;
    }
    for (let off=start; off<end; off+=3) {
      const face=off/3;
      if (faces.has(face)) throw Error('Triangle has conflicting material sections.');
      if (triangles.length >= 200000) throw Error('This mesh is too large for the area preview.');
      const points = [0,1,2].map(c=>vertex(index ? index.getX(off+c) : off+c));
      const id=triangles.length;
      parents.push(id); faces.set(face,id); triangles.push({points,id});
      for (let j=0; j<3; j++) {
        const a=points[j].key, b=points[(j+1)%3].key;
        if (a===b) continue;
        const edge=a<b?a+'|'+b:b+'|'+a;
        const first=edges.get(edge);
        if (first===undefined) edges.set(edge,id);
        else parents[root(id)]=root(first);
      }
    }
  }
  for (const tri of triangles) tri.id=root(tri.id)+1;
  return {triangles,find:(mesh,face)=>triangles[facesByMesh.get(mesh)?.get(face)]?.id ?? 0};
}

function cross(ax,ay,bx,by,px,py) { return (bx-ax)*(py-ay)-(by-ay)*(px-ax); }

export function rasterAreaOwners(index,width,height) {
  if (!Number.isInteger(width) || !Number.isInteger(height) || width<1 || height<1 || width*height>1048576)
    throw Error('Area preview is limited to a one-megapixel texture.');
  const owner=new Int32Array(width*height), stamp=new Int32Array(width*height), shared=new Uint8Array(width*height);
  const groups=new Map(), signatures=new Map();
  const aliases=new Map(), linked=new Map(), conflicts=new Set(), coverage=new Set();
  for (const tri of index.triangles) {
    if(!groups.has(tri.id)) groups.set(tri.id,[]);
    groups.get(tri.id).push(tri.points);
  }
  let work=0, footprintTotal=0;
  for(const [id, faces] of groups) {
    const pixels=[];
    for (const [a,b,c] of faces) {
      const ax=a.u*width, ay=a.v*height, bx=b.u*width, by=b.v*height, cx=c.u*width, cy=c.v*height;
      const winding=Math.sign(cross(ax,ay,bx,by,cx,cy));
      if (!winding) continue;
      const minX=Math.max(0,Math.ceil(Math.min(ax,bx,cx)-.5)), maxX=Math.min(width-1,Math.floor(Math.max(ax,bx,cx)-.5));
      const minY=Math.max(0,Math.ceil(Math.min(ay,by,cy)-.5)), maxY=Math.min(height-1,Math.floor(Math.max(ay,by,cy)-.5));
      work+=Math.max(0,maxX-minX+1)*Math.max(0,maxY-minY+1);
      if (work > Math.max(8000000,32*width*height)) throw Error('This UV layout has too much overlap for the area preview.');
      for(let y=minY;y<=maxY;y++) for(let x=minX;x<=maxX;x++) {
        const px=x+.5,py=y+.5, i=y*width+x;
        if (stamp[i]===id || winding*cross(ax,ay,bx,by,px,py)<0 || winding*cross(bx,by,cx,cy,px,py)<0
          || winding*cross(cx,cy,ax,ay,px,py)<0) continue;
        stamp[i]=id; pixels.push(i);
      }
    }
    if (!pixels.length) continue;
    // Exact footprint equality at preview resolution, not just matching bounds or a hash.
    // Separate 3D islands that share the entire footprint require a linked-area opt-in.
    const sorted=Uint32Array.from(pixels).sort();
    let hash=2166136261;
    for(const pixel of sorted) hash=Math.imul(hash^pixel,16777619);
    const signature=sorted.length+':'+hash;
    let matches=signatures.get(signature);
    if(!matches) signatures.set(signature,matches=[]);
    const match=matches.find(previous=>previous.pixels.every((p,i)=>p===sorted[i]));
    if(match) {
      aliases.set(id,match.id); linked.set(match.id,(linked.get(match.id)||1)+1);
      continue;
    }
    footprintTotal+=sorted.length;
    if(footprintTotal>8*width*height) throw Error('This UV layout is too large for the area preview.');
    matches.push({id,pixels:sorted});aliases.set(id,id);coverage.add(id);
    for(const i of sorted) {
      const previous=owner[i];
      if(!previous) owner[i]=id;
      else {shared[i]=1;conflicts.add(id);conflicts.add(previous);}
    }
  }
  const exclusive=new Set();
  for(let i=0;i<owner.length;i++) if(owner[i] && !shared[i]) exclusive.add(owner[i]);
  return {owner,shared,conflicts,coverage,exclusive,aliases,linked};
}

const value = (pixels,i) => .2126*pixels[i]+.7152*pixels[i+1]+.0722*pixels[i+2];

export function recolourAreas(pixels,atlas,areas,includedLinked=new Set()) {
  if (pixels.length!==4*atlas.owner.length) throw Error('Texture and mask dimensions do not match.');
  const out = new Uint8ClampedArray(pixels);
  const sums=new Map();
  for (const id of areas.keys()) {
    if(atlas.linked.has(id) && !includedLinked.has(id)) throw Error('Linked areas need an explicit preview.');
    if(!atlas.exclusive.has(id)) throw Error('This area has no pixels that are not shared.');
    sums.set(id,{total:0,count:0});
  }
  for(let n=0;n<atlas.owner.length;n++) {
    const sum=sums.get(atlas.owner[n]), i=n*4;
    if(sum && !atlas.shared[n] && pixels[i+3]) {sum.total+=value(pixels,i);sum.count++;}
  }
  for(let n=0;n<atlas.owner.length;n++) {
    const id=atlas.owner[n], colour=areas.get(id), i=n*4;
    if(!colour || atlas.shared[n] || !pixels[i+3]) continue;
    const {total,count}=sums.get(id);
    const scale=Math.min(2.2,value(pixels,i)/Math.max(1,total/count));
    for(let c=0;c<3;c++) out[i+c]=colour[c]*scale;
  }
  return out;
}

