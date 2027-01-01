// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Only the local opt-in browser injects this observer in the viewport module. */
window.__pilotSections = (() => {
  const pause = () => { animation.pause(); animation.seek(0.4); syncAttachments(); invalidateFrame(); };
  const wait = async (n=4) => { for (let i=0;i<n;i++) await new Promise(resolve=>requestAnimationFrame(resolve)); };
  async function digest(a) {
    const bytes = await crypto.subtle.digest('SHA-256',a);
    return Array.from(new Uint8Array(bytes), x=>x.toString(16).padStart(2,'0')).join('');
  }
  async function observe() {
    const {modelSections} = await import('./assembly-data.js');
    const hit = assembly.selectedSurface();
    const section = modelSections(objects,meshMeta).find(item=>item.id===hit?.id);
    if (!section) throw Error('Missing hit');
    const o = section.object, g=o.geometry, m=section.material, info=matData[section.name];
    const draws = [], saved=[];
    modelRoot.traverse(child=>{
      if (!child.isMesh) return;
      const original=child.onBeforeRender;
      saved.push([child,original]);
      child.onBeforeRender=function(render,scene,cam,geom,mat,group) {
        if (cam===camera) draws.push({object:this.uuid,geometry:geom.uuid,material:mat.uuid,type:mat.type, map:mat.map?.uuid||null,textureSource:mat.map?.source?.uuid||null,name:mat.name,
          group:group ? [group.start,group.count,group.materialIndex] : null});
        return original.apply(this,arguments);
      };
    });
    try { invalidateFrame(); await wait(5); }
    finally { for(const [obj,fun] of saved) obj.onBeforeRender=fun; }
    const visible=[];
    modelRoot.traverse(n=>{ if(n.isMesh) visible.push([n.uuid,n.visible,n.layers.mask,
      (Array.isArray(n.material)?n.material:[n.material]).map(a=>[a.uuid,a.visible])]); });
    const attributes={};
    for(const [key,attr] of Object.entries(g.attributes)) {
      if (!/^(uv\d*|skinWeight|skinIndex|position)$/.test(key)) continue;
      attributes[key]={count:attr.count,width:attr.itemSize,version:attr.version,
        // Interleaved UV sets share a backing buffer. Keep their offsets and widths.
        sha256:await digest(attr.array),offset:attr.offset,stride:attr.data?.stride,normalised:attr.normalized};
    }
    const pose=o.skeleton?.bones?.flatMap(b=>b.matrixWorld.toArray()) || [];
    const state={
      scope:[generation,viewportProject,currentSkin,lobbyShape,viewportProject===window.atelierProject()],
      mesh:section.mesh_game_rel, selected:selectedMaterial, selectedGroup:section.id,
      object:o.uuid, geometry:g.uuid, group:[section.start,section.end-section.start,section.face.materialIndex],
      groups:g.groups.map(q=>[q.start,q.count,q.materialIndex]), skinned:o.isSkinnedMesh,
      index:g.index?await digest(g.index.array):null,attributes,
      skin:{bones:pose.length/16,pose:await digest(new Float64Array(pose)),matrix:o.matrixWorld.toArray()},
      material:m.uuid,texture:m.map?.uuid,textureSource:m.map?.source?.uuid,materialPath:info.game_rel,
      effect:m.translucency?.kind||null,
      textures:info.textures, parent:info.surface?.shader_master_path || info.surface?.parent_path,via:info.mapping_via,
      descriptor:{slot:info.slot_name,index:info.slot_index,preview:info.preview_game_rel||null,warning:info.material_warning||null},
      controls:[...info.colors||[],...info.inherited_colors||[]].filter(c=>/^(blackhole_os|blackholecolor|step2color|step3color)$/i.test(c.name)),
      camera:[...camera.position.toArray(),...camera.quaternion.toArray(),...camera.up.toArray(),
              ...camera.projectionMatrix.toArray(),...controls.target.toArray()],
      visible,draft:edited,playing:animation.playing(),sameMap:!!m.map?.image,
    };
    const unique=[...new Set(draws.map(x=>JSON.stringify(x)))].map(s=>JSON.parse(s));
    return {state,draws:unique,isolated:surfaceIsolation.active()?.id||null,
            gpu:{textures:renderer.info.memory.textures,geometries:renderer.info.memory.geometries}};
  }
  return {pause,observe,wait,ready:()=>!!animation&&!!inspection&&!modelLoading&&!materialTask&&!animation.loading()&&!!objects.length,
    names:()=>Object.fromEntries(Object.entries(matData).map(([key,v])=>[key,v.game_rel])),
    selected:()=>selectedMaterial,
    dirty:()=>Object.keys(edited).length};
})();
