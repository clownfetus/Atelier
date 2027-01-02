// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Model replacements use the game's skeleton and the same export list as other edits.
(() => {
  'use strict';
  let overlay,panel,title,description,status,intake,choose,cancel,preview,input,item,busy=false,opener;
  let targets,bodyList,weaponList,weaponStatus,fitRow,targetGeneration=0,targetRequest;
  let returnContext = {}, busyProject = '', stopWorking = null;
  let content, proofPanel, proofHost, scrub, scrubTime, motionStatus, materialStatus, fitStatus;
  let confirmFit, acceptFit, blenderFit, discardFit, rest, slotReview, fit = null, proofRequest;
  let hair, hairStatus, donorList, previewHair, hairRequest, donorProject, hairSummary, retryParts, previewOther, retryHair;
  let workspace, settings, rail, sourceFiles, poseControls, updateFit, fitNote, textureOptions, fileHelp;
  const hairParts=new WeakMap();
  let moreHairStyles=false;
  const postJSON=(url, body, project)=>atelierFetch(url,{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
  }, project).then(response=>response.json());
  // A fit is publishable only while its files, placement and slot choices
  // still describe the token returned by the last successful preview.
  function importSettings(){
    return Object.fromEntries(Object.entries(importControls).map(([key, control]) => [
      key, control.tagName === 'SELECT' ? control.value :
        control.type === 'number' ? control.valueAsNumber : control.checked,
    ]));
  }
  function checkSettings(){
    if(!fit || fit.hair)return;
    const moved=Object.entries(importSettings()).some(([key,value])=>value!==fit.options[key]);
    fit.dirty=moved || !!fit.changedSlots;
    confirmFit.disabled=!fit.ready || fit.dirty;
    if(fit.dirty)confirmFit.checked=false;
    acceptFit.disabled=fit.dirty || !confirmFit.checked || confirmFit.disabled;
    updateFit.disabled=!fit.dirty;
    fitNote.hidden=!fit.dirty;
    if(fit.ready)stage(fit.dirty?'select':'ready');
  }
  function refit(){
    if(!fit || !fit.dirty || fit.hair || busy)return;
    replace(fit.files,{...fit.options,...fit.slotOptions,...importSettings()},fit);
  }
  function meshTools(initial){
    const hairOnly=returnContext.hairSwap && !fit;
    const normal=!fit?.hair;
    content.hidden=!!fit || !!hairOnly;
    proofPanel.hidden=!fit;
    workspace.classList.toggle('mesh-pick-hair',!!hairOnly);
    if(hairOnly){
      window.AtelierViewerRail.clear(workspace);
      rail=null;
      hair.open=true;
      return;
    }
    const tools=[
      normal && {key:'fit', label:'Fit', icon:'scan-box', title:'Size and placement', hint:fit
        ? 'Adjust the model, then update the preview to check the new fit.'
        : 'Adjust the scale, rotation or position before choosing your file. You can also do this after the first preview.'},
      normal && {key:'materials', label:'Materials', icon:'layers', title:fit?'Material slots':'Texture bundle',
        hint:fit?'Choose which game material each part uses. Update the preview to check your changes.'
          :'For a model with textures, choose how its packed channels should be read.'},
      normal && {key:'rig', label:'Rig', icon:'spline', title:'Skeleton and weights',
        hint:'These settings control how the replacement moves with the character.'},
      !fit && !hair.hidden && {key:'hair', label:'Hair', icon:'square-user-round', title:'Swap hair',
        hint:'Choose a style from another costume to see it on this model.'},
      fit?.hair && slotReview.childElementCount && {key:'parts', label:'Parts', icon:'layers', title:'Hair and accessories',
        hint:'Choose the pieces you want to keep, then update the preview.'},
      fit && {key:'pose', label:'Pose', icon:'folder-animation', title:'Compare movement',
        hint:'When a motion is available, drag the slider to move both models together.'},
      fit && {key:'checks', label:'Checks', icon:'check-circle', title:'Review the fit', hint:fit.hair
        ? 'Turn both views and zoom in around the face and shoulders. Check for gaps and clipping.'
        : 'Turn the models to compare their shape. Use Pose to check movement before confirming.'},
      {key:'file', label:'File', icon:'folder', title:fit?'Replacement source':'Choose a model'},
    ].filter(Boolean);
    slotReview.dataset.toolPane=fit?.hair?'parts':'materials';
    textureOptions.open=!fit;
    const psk=fit?.files.some(file=>/\.pskx?$/i.test(file.name));
    importControls.source_units.closest('details').hidden=!!fit && !psk;
    sourceFiles.textContent=fit?.hair ? donorList.selectedOptions[0]?.textContent || '' :
      (fit?.files || []).map(file=>file.name).join('\n');
    fitNote.hidden=true;
    updateFit.disabled=true;
    updateFit.hidden=!fit;
    fileHelp.hidden=!!fit;
    if(!fit){
      materialStatus.textContent=fitStatus.textContent=motionStatus.textContent='';
    }
    rail=window.AtelierViewerRail.mount(workspace,{
      label:'Model replacement tools', controls:settings, tools, initial,
      onChange(key){
        if(key==='hair')hair.open=true;
        if(key==='materials'){
          if(!fit)textureOptions.open=true;
          const slots=slotReview.querySelector('details');
          if(slots)slots.open=true;
        }
      },
    });
  }
  function resetProof(discard=true){
    const old=fit;fit=null;proofRequest?.abort();proofRequest=null;
    proofPanel.hidden=acceptFit.hidden=blenderFit.hidden=discardFit.hidden=true;
    panel.classList.remove('mesh-hair-review');confirmFit.parentElement.hidden=true;
    previewOther.parentElement.hidden=true;previewOther.checked=false;
    slotReview.replaceChildren();
    slotReview.classList.remove('mesh-hair-parts');
    slotReview.hidden=true;
    clearRetryParts();
    content.hidden=false;choose.hidden=preview.hidden=!!returnContext.hairSwap;confirmFit.checked=false;confirmFit.disabled=true;
    acceptFit.disabled=true;scrub.disabled=true;rest.hidden=true;scrubTime.textContent='Rest pose';
    if(old)meshTools('');
    if(old && discard)void postJSON('/api/mesh_fit_discard',{fit_token:old.token},old.project).catch(()=>{});
  }
  function clearRetryParts(){
    retryParts.replaceChildren();
    previewHair.hidden=false;
  }
  function mountHairParts(active, info, donor){
    if(!Array.isArray(info.parts) || info.parts.length < 2)return;
    const field=el('fieldset'), legend=el('legend','Take from this style');
    const choices=el('div',undefined,'mesh-hair-options');
    const update=el('button','Update preview','btn');
    const hint=el('small');
    hint.setAttribute('role','status');
    update.type='button';
    const inputs=info.parts.map(part=>{
      const label=el('label'), box=el('input');
      box.type='checkbox';box.value=part.id;box.checked=part.selected;
      label.append(box,el('span',part.label));choices.append(label);
      return box;
    });
    const selected=()=>inputs.filter(input=>input.checked).map(input=>input.value);
    function changed(){
      if(active!==fit)return;
      const parts=selected();
      const dirty=inputs.some((box,i)=>info.parts[i].selected!==box.checked);
      update.disabled=!dirty || !parts.length;
      const cut=parts.some(part=>part.startsWith('hair-'));
      hint.textContent=!parts.length?'Choose at least one part.':
        !active && !dirty?'Untick the part that did not fit, then update the preview.':
        !cut && parts.includes('strands')?'The original cut stays. If the strands do not fit, tick the matching cut too.':
        !cut?'Only selected details change. The original cut stays in place.':
        parts.includes('strands')?'After saving, select Hair strands in Model Studio to check their colours.':
        'Unticked fine strands and outlines are left off the new cut.';
      if(!active)return;
      active.dirty=dirty;
      confirmFit.checked=false;
      confirmFit.disabled=dirty || !active.ready;
      acceptFit.disabled=true;
      if(active.ready){
        stage(active.dirty?'select':'ready');
        const saved=returnContext.savedForm;
        const message=active.dirty?'The selection changed. Update the preview to check the new fit.':
          saved?'Review this form separately.':'Preview only. No changes saved.';
        showStatus((saved?saved+' saved to the mod tray. ':'')+message,info.warnings);
      }
    }
    inputs.forEach(input=>input.addEventListener('change',changed));
    update.addEventListener('click',()=>{
      if(!busy && active===fit && !update.disabled)replace([],null,active,donor,selected());
    });
    choices.append(update);field.append(legend,choices,hint);
    const host=active?slotReview:retryParts;
    host.classList.add('mesh-hair-parts');
    host.replaceChildren(field);
    if(!active)previewHair.hidden=true;
    changed();
  }
  async function displayProof(result,project,target,files,options,keepOther,tool){
    clearRetryParts();
    fit={token:result.fit_token,project,target,files,options,dirty:false};const active=fit;
    const request=proofRequest=new AbortController();
    proofPanel.hidden=acceptFit.hidden=blenderFit.hidden=discardFit.hidden=false;
    acceptFit.disabled=true;blenderFit.disabled=false;
    content.hidden=true;choose.hidden=preview.hidden=true;
    const info=result.validation || {},bundle=info.material_bundle;
    active.hair=!!info.hair_swap;
    if(active.hair && result.other_form && !returnContext.savedForm){
      active.other=result.other_form;
      active.parts=info.parts.filter(part=>part.selected).map(part=>part.id);
      const current=target.game_rel.endsWith('_Lobby')?'Lobby':'Gameplay';
      previewOther.nextElementSibling.textContent='Preview '+active.other.form+' after saving '+current;
      previewOther.checked=keepOther;
      previewOther.parentElement.hidden=false;
    }
    panel.classList.toggle('mesh-hair-review',active.hair);
    confirmFit.parentElement.hidden=false;
    blenderFit.hidden=active.hair;
    acceptFit.textContent=active.hair?'Use hair swap':'Use replacement';
    rest.textContent=active.hair?'Reset pose':'Rest pose';
    discardFit.textContent=active.hair?'Try another style':'Discard fit';
    proofPanel.querySelector('h3').textContent=active.hair?'Check the hairline and shoulders':'Preview the fit';
    proofPanel.querySelector('.mesh-fit-labels span:last-child').textContent=active.hair?donorList.selectedOptions[0]?.textContent:'Fitted replacement';
    fitStatus.textContent=active.hair
      ? (info.parts?.filter(part=>part.selected).map(part=>part.label).join(' + ') || 'Hair')+
        ' · '+info.lods+' detail '+(info.lods===1?'level.':'levels.')+' Drag to turn both views or scroll to zoom.'
      : 'Fit: '+info.lods+' detail levels checked.' + (info.retained_weight_vertices!=null || info.transferred_weight_vertices!=null
        ? ' '+(info.retained_weight_vertices ?? 0)+' vertices kept their weights. '+(info.transferred_weight_vertices ?? 0)+' used transferred weights.' : '');
    motionStatus.textContent='Motion: loading the comparison…';
    const donors=info.material_donors || {};
    materialStatus.textContent=Object.keys(donors).length
      ? 'Donor links checked. Highlighted slots show base colour where available, not the full game shader.'
      : bundle?'Materials: '+bundle.textures+' textures prepared for saving. This preview shows geometry only.'
      :'Materials: no new textures assigned. This preview shows geometry only.';
    if(active.hair){
      slotReview.hidden=false;
      mountHairParts(active,info,result.donor);
    }
    else AtelierMeshSlotReview.mount(slotReview,info,options,{
      search:query=>atelierFetch('/api/material_sources?q='+encodeURIComponent(query),{},project).then(r=>r.json()),
      onDirty:(dirty,changes)=>{
        if(fit!==active)return;
        active.changedSlots=dirty;
        active.slotOptions=changes;
        checkSettings();
      }
    });
    if(info.preserved_parts?.length&&!active.hair)fitStatus.textContent+=' Kept '+info.preserved_parts.length+' original parts (shown in teal).';
    if(active.hair)materialStatus.textContent='Loading hair colours and masks…';
    meshTools(tool ?? (active.hair ? (slotReview.childElementCount?'parts':'checks') : 'fit'));
    if(workspace.clientWidth<=675)rail.show('');
    proofPanel.querySelector('h3').focus({preventScroll:true});
    try{
      const {showMeshFit}=await import('/static/mesh-fit-preview.js');
      if(fit!==active || request.signal.aborted)return;
      const comparison=await showMeshFit({
        host:proofHost, evidenceHost:poseControls, scrub,readout:scrubTime,motion:motionStatus,rest,project,path:target.game_rel,
        token:active.token,signal:request.signal,focusHair:active.hair,preserved:info.preserved_parts || [],materials:info.material_previews || [],
        hairMaterials:result.hair_materials,
        rigProof:{skeleton_preserved:info.skeleton_preserved,rig_bones:info.rig_bones}
      });
      if(fit!==active || !comparison)return;
      if (active.hair) {
        const {painted, total, partial} = comparison.colours || {painted:0, total:0, partial:0};
        const coverage = painted ? 'Colour shown on ' + painted + ' of ' + total + (total === 1 ? ' layer.' : ' layers.')
          : 'Geometry only. Hair colours unavailable.';
        const missing = painted < total ? ' Blue shows shape only.' : '';
        const detail = partial ? ' Some shading maps are unavailable.' : '';
        materialStatus.textContent = coverage + missing + detail + ' Teal marks unchanged parts. Check shading and physics in game.';
      }
      active.ready=true;active.snapshot=comparison.snapshot;
      stage(active.dirty?'select':'ready');
      if(active.hair)confirmFit.disabled=active.dirty;
      else checkSettings();
      confirmFit.nextElementSibling.textContent=active.hair
        ? 'I checked the fit against the face and shoulders.'
        : comparison.motionAvailable
        ? 'I checked the replacement in motion.'
        : 'I checked the rest pose and understand motion was not checked.';
    }catch(error){
      if(fit!==active)return;
      stage('inspection');motionStatus.textContent='Comparison unavailable. The replacement has not been added.';
      showStatus(error.message+(active.hair?' Choose another style and try again.':' Open the fitted copy in Blender or try another file.'));
    }
  }
  async function publishFit(){
    if(busy||!fit||fit.dirty||!confirmFit.checked||confirmFit.disabled||fit.project!==atelierProject())return;
    const active=fit,{target,project}=active, context=returnContext;
    const other=previewOther.checked && active.other;
    previewOther.disabled=true;
    // A second form needs this dialog for its own review and confirmation.
    const retires=context.preserveViewport && !other, motion=window.AtelierAssetHandoff;
    let receipt;
    busy=true;slotReview.inert=true;
    for(const control of Object.values(importControls))control.disabled=true;
    acceptFit.disabled=discardFit.disabled=blenderFit.disabled=true;cancel.hidden=false;
    choose.disabled=preview.disabled=true;confirmFit.disabled=true;busyProject=project;
    stage('working');showStatus('Adding the reviewed replacement to the mod tray.');showMotion();
    try{
      const result=await AtelierJobs.run('/api/mesh_fit_accept',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({fit_token:active.token,reviewed:true}),project
      });
      if(!result.ok)throw Error(result.error||'Replacement was not added.');
      stopMotion();
      const current = project===atelierProject() && returnContext===context && fit===active && overlay.classList.contains('active');
      // Scrubbing remains possible during publication. Borrow the actual last
      // reviewed frame, and only after the matching replacement has succeeded.
      if (current && !other && result.game_rel===target.game_rel && motion?.enabled()) {
        try {
          const bounds = retires && motion.foldBounds(panel);
          const sample = active.snapshot?.() || null;
          if (sample || (retires && bounds)) receipt = window.AtelierMaterialSaveFeedback?.beginCapturedReceipt(
            project, target.game_rel, 'mesh', sample, () => returnContext === context &&
              (retires ? !overlay.classList.contains('active') : overlay.classList.contains('active') && !fit),
            bounds, {pixelOptional: !!retires});
        } catch (_) { /* A missing frame must never block a successful save. */ }
      }
      const held = retires && receipt?.retire(() => {
        if (fit===active) resetProof(false);
      });
      const fly = receipt?.ready() && (!retires || held);
      if (!held) resetProof(false);
      let trayUpdate;
      if (current) {
        trayUpdate = fly ? loadSidebar({quietTrayPath:target.game_rel}) : refreshSidebarEntry(target.game_rel,target.name,'');
        // Reloading the Library repaints the costume banner, even behind Studio.
        // Wait for the last fit frame, unless a newer navigation took ownership.
        if (fly) {
          const grid = _gridRequest;
          receipt.finished.then(() => {
            if (grid === _gridRequest && project === atelierProject()) renderGrid();
          });
        } else renderGrid();
        context.onChanged?.(target.game_rel, held ? receipt.finished : null);
      }
      if (!held) {
        stage('done');showStatus('Model saved to the mod tray. Nothing was installed in the game.');
      }
      if(context.preserveViewport && !current){
        busy=false;hide();
        return;
      }
      if(retires){
        busy=false;hide(held);
        toast(active.hair?'Hair swap added to the mod tray.':'Replacement added to the mod tray.','success');
      } else if(!other && current)choose.focus();
      if (fly) Promise.resolve(trayUpdate).then(ok => {
        if (ok) receipt();
        else receipt.dispose();
      }).catch(receipt.dispose);
      else receipt?.dispose();
      if(!other || !current)return;
    }catch(error){
      receipt?.dispose();
      stage('failed');showStatus(error.message);
      if(fit===active && project===atelierProject()){
        confirmFit.disabled=false;acceptFit.disabled=!confirmFit.checked;
        discardFit.disabled=blenderFit.disabled=false;
      }
      return;
    }finally{
      previewOther.disabled=false;
      stopMotion();busy=false;slotReview.inert=false;cancel.hidden=true;choose.disabled=preview.disabled=false;
      for(const control of Object.values(importControls))control.disabled=false;
    }
    if(project===atelierProject() && returnContext===context && overlay.classList.contains('active')){
      // A separate proof binds the other form to its own original mesh and project state.
      const savedForm=target.game_rel.endsWith('_Lobby')?'Lobby':'Gameplay';
      selectTarget({game_rel:other.game_rel,name:other.game_rel.split('/').at(-1),kind:'body'});
      returnContext.savedForm=savedForm;
      hair.open=true;panel.focus();
      showStatus(savedForm+' saved to the mod tray. Checking the matching '+other.form+' style.');
      await loadHair(other.donor,active.parts);
    }
  }
  const skinOf=path=>/^Characters\/\d{4}\/(\d{7})(?:\/|$)/i.exec(path||'')?.[1];
  const importControls={};
  let glbCheck=null;
  function checkGlb(file,signal){
    if(file.size>64*1024*1024)return Promise.resolve({skipped:true});
    return new Promise(resolve=>{
      let worker,timer;
      const done=result=>{
        clearTimeout(timer);worker?.terminate();signal.removeEventListener('abort',abort);resolve(result);
      };
      const abort=()=>done({cancelled:true});
      if(signal.aborted){abort();return;}
      try { worker=new Worker('/static/mesh-glb-check.js'); }
      catch { done({skipped:true});return; }
      signal.addEventListener('abort',abort,{once:true});
      timer=setTimeout(()=>done({skipped:true}),6000);
      worker.onerror=event=>{event.preventDefault();done({skipped:true});};
      worker.onmessage=event=>done(event.data);
      try { worker.postMessage(file); } catch { done({skipped:true}); }
    });
  }

  const el=(...args)=>AtelierJobDialogs.el(...args);
  function stage(phase){window.AtelierIntake?.mark(intake,phase);}
  function showStatus(message,notes=[]){
    status.replaceChildren(el('p',message));
    if(notes.length){
      const list=el('ul',undefined,'mesh-edit-notes');
      for(const note of notes)list.append(el('li',note));
      status.append(list);
    }
    status.scrollTop=0;
  }
  // The mesh loader beside the status while a replacement runs: its job is mesh-replace (D16). It reports
  // the wait only; the status carries the result. It goes when the dialog hides or the project changes.
  function stopMotion(){stopWorking?.();stopWorking=null;}
  function showMotion(){
    stopMotion();
    const live=()=>busy&&overlay.classList.contains('active')&&busyProject===atelierProject();
    if(live())stopWorking=window.AtelierMaterialSaveFeedback?.saving(status,live,'mesh');
  }
  function hide(keepProof=false){
    if(busy&&returnContext.preserveViewport){showStatus('Wait for the preview to finish, or cancel before returning to the model.');return;}
    stopMotion();targetGeneration++;targetRequest?.abort();hairRequest?.abort();
    if(!busy && keepProof!==true)resetProof();
    overlay.classList.remove('active');if(opener?.isConnected)opener.focus();
  }
  function refreshHairButton(){
    hair.classList.toggle('has-donors',!!donorList.options.length);
    previewHair.disabled=busy || !donorList.value || donorProject!==atelierProject();
    donorList.disabled=busy || !donorList.options.length || donorProject!==atelierProject();
    previewHair.textContent=donorList.value==='auto'?'Find a fit':'Preview hair';
  }
  function hairSelection(parts) {
    if (!parts?.length) return '';
    const labels = [];
    if (parts.some(part=>part.startsWith('hair-'))) labels.push('Main hair');
    if (parts.includes('strands')) labels.push('Fine strands');
    if (parts.includes('outline')) labels.push('Hair outline');
    return labels.length === 1 ? labels[0] + ' only' : labels.join(' + ');
  }
  async function loadHair(preferred=null,parts=null){
    if(hair.hidden || !hair.open || !overlay.classList.contains('active') || busy)return;
    const project=atelierProject(),target=item.game_rel;
    hairRequest?.abort();
    if(document.activeElement===retryHair)panel.focus({preventScroll:true});
    moreHairStyles=false;retryHair.hidden=true;retryHair.textContent='Retry hairstyles';
    const request=hairRequest=new AbortController();
    donorList.replaceChildren();donorProject=null;refreshHairButton();
    hairStatus.textContent='Checking hairstyles for this form…';
    let jobId;
    const cancelCheck=()=>{
      if(jobId)void AtelierJobs.cancelCurrent('hair-choices',project,jobId).catch(()=>{});
    };
    request.signal.addEventListener('abort',cancelCheck,{once:true});
    try{
      const result=await AtelierJobs.run('/api/hair_swap/choices',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({game_rel:target,preferred,parts,match_first:!!preferred}),project,
        onUpdate(job){
          if(!jobId){
            jobId=job.id;
            if(request.signal.aborted)cancelCheck();
          }
          if(!request.signal.aborted && job.state==='running')hairStatus.textContent=job.stage;
        }
      });
      if(request.signal.aborted || item.game_rel!==target || project!==atelierProject())return;
      if(!result.ok)throw Error(result.error||'Could not load hairstyles.');
      if(returnContext.hairSwap)description.textContent=result.target_label+' · '+result.form;
      const missing=result.unreadable?' Some costumes could not be read.':'';
      if(!result.candidates.length){
        const message=result.checked?'No compatible hairstyles found for '+result.form+'.':
          'No other installed costumes were found for this body and form.';
        hairStatus.textContent=(result.reason||message)+missing;
        retryHair.hidden=!result.unreadable;
        if(returnContext.hairSwap || preferred){
          stage('unsupported');
          showStatus((preferred?returnContext.savedForm+' saved to the mod tray. ':'')+
            'Try the other form or another costume in Model Studio.');
        }
        return;
      }
      donorProject=project;
      if(returnContext.hairSwap && !preferred){
        stage('select');
        showStatus('Preview a style before saving it to the Mod tray.');
      }
      for(const row of result.candidates){
        const detail = row.removes_strands ? hairSelection(row.layers) + ' · removes loose strands'
          : hairSelection(row.layers || row.parts);
        const option = new Option(detail ? row.label + ' · ' + detail : row.label, row.game_rel);
        if(row.parts)hairParts.set(option,row.parts);
        donorList.append(option);
      }
      if(result.candidates.length>1)donorList.append(new Option('Find a fit for me (up to 3 styles)','auto'));
      if(preferred)donorList.value=preferred;
      moreHairStyles=!!preferred && result.more_styles===true;
      if(moreHairStyles){
        retryHair.textContent='Check all styles';retryHair.hidden=false;
      }
      const count=result.candidates.length;
      hairStatus.textContent=moreHairStyles?'Matching style for '+result.form+'.':count+' compatible '+(count===1?'style':'styles')+' for '+result.form+
        '. Preview to check the hairline and shoulders.'+missing;
      refreshHairButton();
      if(returnContext.hairSwap && document.activeElement===panel)donorList.focus();
      if(preferred){
        if(!donorList.value)throw Error(result.reason || 'This style no longer fits this form. Choose another style.');
        await replace([],null,null,preferred,parts);
      }
    }catch(error){
      if(!request.signal.aborted && project===atelierProject() && item.game_rel===target){
        hairStatus.textContent=error.message;
        retryHair.hidden=!moreHairStyles && !!donorList.options.length;
        if(preferred){
          stage('failed');
          showStatus(returnContext.savedForm+' saved to the Mod tray. The other form is unchanged.');
        }else if(returnContext.hairSwap){
          stage('failed');
          showStatus('Your model is unchanged.');
        }
        if(!retryHair.hidden && document.activeElement===panel)retryHair.focus();
      }
    }finally{request.signal.removeEventListener('abort',cancelCheck);}
  }
  function selectTarget(target){
    if(busy)return;
    returnContext.savedForm=null;
    resetProof();
    item={...target};title.textContent='Replace '+(target.name||'model');description.textContent=target.game_rel;
    hairRequest?.abort();moreHairStyles=false;retryHair.hidden=true;donorList.replaceChildren();donorProject=null;refreshHairButton();
    hair.hidden=target.kind==='weapon'||!skinOf(target.game_rel);
    hair.open=!!returnContext.hairSwap;
    panel.classList.toggle('mesh-hair-only',hair.open);
    if(hair.open)title.textContent='Swap hair';
    choose.textContent=target.kind==='weapon'?'Choose weapon replacement…':'Choose replacement…';input.value='';
    if(importControls.fit_weapon){importControls.fit_weapon.checked=target.kind==='weapon';fitRow.hidden=target.kind!=='weapon';}
    stage('select');showStatus('Choose a replacement for '+(target.name||'this model')+'.');
    if(hair.open)showStatus('Preview a style before saving it to the Mod tray.');
    for(const button of targets.querySelectorAll('button[data-mesh]'))button.setAttribute('aria-pressed',String(button.dataset.mesh===target.game_rel));
    meshTools('');
  }
  function replacementTarget(target){
    if(target.kind==='body'||target.kind==='weapon')return target;
    // Library paths may lack the kind supplied by skin_meshes. Match meshstudio's
    // singular weapon folders and its Caption body exception in that case.
    const weapon=/\/weapons\/|^Characters\/\d{4}\/\d{7}\/weapon\//i.test(target.game_rel)
      && !/\/weapons?\/caption\/meshes\//i.test(target.game_rel);
    return {...target,kind:weapon?'weapon':'body'};
  }
  function targetButton(target){
    const button=el('button',target.name||target.game_rel.split('/').at(-1),'btn mesh-edit-target');button.type='button';button.dataset.mesh=target.game_rel;
    button.setAttribute('aria-pressed',String(target.game_rel===item.game_rel));button.title=target.game_rel;button.disabled=busy;
    button.addEventListener('click',()=>selectTarget(target));return button;
  }
  async function loadTargets(target){
    const generation=++targetGeneration,project=atelierProject(),skin=skinOf(target.game_rel);
    targetRequest?.abort();targetRequest=new AbortController();
    bodyList.replaceChildren();weaponList.replaceChildren();weaponStatus.textContent=skin?'Finding this skin’s weapons…':'Weapon discovery is available for character skins.';
    (target.kind==='weapon'?weaponList:bodyList).append(targetButton(target));
    if(!skin)return;
    try{
      const response=await atelierFetch('/api/skin_meshes?skin_id='+encodeURIComponent(skin),{signal:targetRequest.signal},project);
      if(!response.ok)throw Error('Could not load weapons');
      const meshes=await response.json();if(!Array.isArray(meshes))throw Error('Could not load weapons');
      if(generation!==targetGeneration||project!==atelierProject()||!overlay.classList.contains('active'))return;
      // The initial target is already interactive. Do not unmount it under keyboard focus.
      const seen=new Set([target.game_rel]);
      const incoming=target.kind==='weapon'?bodyList:weaponList;
      for(const row of meshes){
        if(!row?.game_rel||skinOf(row.game_rel)!==skin||seen.has(row.game_rel))continue;
        seen.add(row.game_rel);
        const entry=replacementTarget(row);
        (entry.kind==='weapon'?weaponList:bodyList).append(targetButton(entry));
      }
      if(incoming.childElementCount)window.AtelierPolish?.play(incoming,[{translate:'0 -4px'},{translate:'0 0'}]);
      weaponStatus.textContent=weaponList.childElementCount?'Select a weapon to replace it separately. Each replacement keeps that weapon’s material slots and export destination.':'No separate weapon meshes were found for this skin.';
    }catch(error){
      if(error.name==='AbortError'||generation!==targetGeneration||project!==atelierProject())return;
      weaponStatus.textContent='Could not load the other parts of this costume. ';
      const retry=el('button','Retry','btn btn-small');retry.type='button';
      retry.addEventListener('click',()=>{
        if(busy || generation!==targetGeneration || project!==atelierProject())return;
        loadTargets(item);
        targets.querySelector('button[aria-pressed=true]')?.focus();
      });
      weaponStatus.append(retry);
    }
  }
  function init(){
    overlay=el('div',undefined,'overlay mesh-edit-overlay');overlay.id='mesh-edit-overlay';
    panel=el('section',undefined,'modal mesh-edit-modal');panel.tabIndex=-1;panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','true');panel.setAttribute('aria-labelledby','mesh-edit-title');
    title=el('h2','Model replacement');title.id='mesh-edit-title';
    description=el('p');description.className='mesh-edit-path';
    const help=el('p','Choose a model ZIP, Blender, FBX, GLB, PSK or cooked Unreal mesh. A ZIP can contain the model, material JSON and PNG textures, or you can select those files together. Existing game material slots are preserved. PSK files contain no texture images; assign those in the material editor.');
    targets=el('div',undefined,'mesh-edit-targets');
    const bodySection=el('section'),bodyHeading=el('h3','Body parts');bodyHeading.id='mesh-edit-body-heading';bodyList=el('div',undefined,'mesh-edit-target-list');bodyList.setAttribute('role','group');bodyList.setAttribute('aria-labelledby',bodyHeading.id);bodySection.append(bodyHeading,bodyList);
    const weaponSection=el('section'),weaponHeading=el('h3','Weapons');weaponHeading.id='mesh-edit-weapons-heading';weaponList=el('div',undefined,'mesh-edit-target-list');weaponList.id='mesh-edit-weapons';weaponList.setAttribute('role','group');weaponList.setAttribute('aria-labelledby',weaponHeading.id);
    weaponStatus=el('p',undefined,'mesh-edit-weapon-status');weaponStatus.setAttribute('role','status');weaponSection.append(weaponHeading,weaponList,weaponStatus);targets.append(bodySection,weaponSection);
    const rigHelp=el('p','Replacements use the game’s existing rig, attachments and physics settings. A different shape can need weight adjustments. New bones and custom physics are not created.','mesh-edit-rig-help');
    const options=el('fieldset',undefined,'mesh-import-options');options.append(el('legend','Import options'));
    for(const [key,label,help] of [
      ['keep_skeleton','Keep original skeleton','Uses the game’s rig. Turn off only for an embedded armature with matching bone names and hierarchy.'],
      ['keep_weights','Preserve compatible weights','Keeps existing weights; missing weights transfer automatically. Turn off to transfer all weights from the original.'],
      ['keep_morphs','Keep facial and corrective morph targets','Preserves original morph names and transfers their movements to replacement geometry at each detail level.']]){
      const row=el('label',undefined,'mesh-import-option'),control=el('input');control.type='checkbox';control.checked=true;control.id='mesh-import-'+key;control.name=key;importControls[key]=control;
      const copy=el('span');copy.append(el('strong',label),el('small',help));row.append(control,copy);options.append(row);
    }
    const coverage=el('label',undefined,'mesh-import-option mesh-import-coverage'),keepParts=el('input');keepParts.type='checkbox';keepParts.checked=true;keepParts.id='mesh-import-keep_parts';importControls.keep_parts=keepParts;
    const coverageCopy=el('span');coverageCopy.append(el('strong','Keep untouched parts'),el('small','Keeps original material sections missing from your upload. Turn off when every original part must be supplied by the replacement.'));coverage.append(keepParts,coverageCopy);
    const repairRow=el('label',undefined,'mesh-import-option'),repair=el('input');repair.type='checkbox';repair.checked=true;repair.id='mesh-import-repair_weights';importControls.repair_weights=repair;
    const repairCopy=el('span');repairCopy.append(el('strong','Repair incompatible weights'),el('small','Fits unsupported weights to the original body or weapon section. Turn off to require your exact weights.'));repairRow.append(repair,repairCopy);
    const unitsRow=el('label',undefined,'mesh-import-option'),units=el('select');units.id='mesh-import-source_units';units.setAttribute('aria-label','PSK source units');
    for(const [value,label] of [['auto','Automatic'],['centimetres','Centimetres'],['metres','Metres']])units.append(new Option(label,value));importControls.source_units=units;
    const unitsCopy=el('span');unitsCopy.append(el('strong','PSK source units'),el('small','Automatic checks matching bones to detect metres or centimetres. Choose a unit if the imported size is wrong.'));unitsRow.append(units,unitsCopy);
    const placement=el('div',undefined,'mesh-placement');
    fitRow=el('label',undefined,'mesh-import-option');const weaponFit=el('input');weaponFit.type='checkbox';weaponFit.id='mesh-import-fit_weapon';importControls.fit_weapon=weaponFit;
    const fitCopy=el('span');fitCopy.append(el('strong','Fit to original weapon'),el('small','Matches the original weapon’s size, centre and main axis. Review the grip and barrel direction in 3D; use rotation and offsets to adjust them.'));fitRow.append(weaponFit,fitCopy);placement.append(fitRow);
    const transformGrid=el('div',undefined,'mesh-import-transform');
    for(const [key,label,value,min,max,step] of [
      ['scale','Scale',1,.001,1000,.001],['rotate_x','Rotate X (°)',0,-360,360,1],['rotate_y','Rotate Y (°)',0,-360,360,1],['rotate_z','Rotate Z (°)',0,-360,360,1],
      ['offset_x','Move X (cm)',0,-10000,10000,.1],['offset_y','Move Y (cm)',0,-10000,10000,.1],['offset_z','Move Z (cm)',0,-10000,10000,.1]]){
      const row=el('label',label),control=el('input');control.type='number';control.value=value;control.defaultValue=value;control.min=min;control.max=max;control.step=step;control.id='mesh-import-'+key;control.setAttribute('aria-label',label);importControls[key]=control;row.append(control);transformGrid.append(row);
    }
    const transformTools=el('div',undefined,'mesh-adjustments');
    const transforms=[...transformGrid.children];
    transformTools.append(transforms[0]);
    for(const [name,fields] of [['Rotation',transforms.slice(1,4)],['Position',transforms.slice(4)]]){
      const detail=el('details',undefined,'editor-disclosure');
      const group=el('div',undefined,'mesh-import-transform');
      group.append(...fields); detail.append(el('summary',name),group);transformTools.append(detail);
    }
    placement.append(transformTools);
    const textures=el('details',undefined,'mesh-import-details');textures.append(el('summary','Texture bundle options'));
    textures.append(el('p','For one-material models, the JSON names the textures to connect. Packed masks use the channel choices below. Original maps are kept for inspection. Texture changes also affect any other mesh using that exact material asset. Restore the model and its materials separately with their Restore controls.'));
    for(const [key,label,choices] of [
      ['normal_encoding','Normal map',[['auto','Automatic'],['unity_ag','Unity packed A/G'],['opengl','OpenGL RGB'],['directx','DirectX RGB']]],
      ['pbr_layout','PBR channels',[['rough_r_metal_g','R roughness · G metallic'],['metal_r_rough_g','R metallic · G roughness'],['metal_r_smooth_a','R metallic · A smoothness'],['orm','R AO · G roughness · B metallic']]],
      ['ao_channel','AO channel',[['a','Alpha'],['r','Red'],['g','Green'],['b','Blue'],['none','Neutral']]]]){
      const row=el('label',label,'mesh-import-select'),control=el('select');control.id='mesh-import-'+key;control.setAttribute('aria-label',label);for(const [value,text] of choices)control.append(new Option(text,value));control.dataset.default=choices[0][0];importControls[key]=control;row.append(control);textures.append(row);
    }
    const invertRow=el('label','Invert AO','mesh-import-option'),invert=el('input');invert.type='checkbox';invert.id='mesh-import-ao_invert';importControls.ao_invert=invert;invertRow.prepend(invert);textures.append(invertRow);
    const companions=el('p','PSK files contain geometry and material names; their texture images are separate. For cooked Unreal files, select the .uasset and its matching .uexp together, plus .ubulk when present. All available detail levels are rebuilt and checked before saving. Missing vertex colours and secondary UVs are transferred from the original.');
    status=el('div');status.id='mesh-edit-status';status.setAttribute('role','status');status.setAttribute('aria-atomic','true');status.tabIndex=0;status.setAttribute('aria-label','Replacement status and warnings');showStatus('Choose a replacement model.');
    input=el('input');input.type='file';input.multiple=true;input.accept='.zip,.blend,.fbx,.glb,.psk,.pskx,.uasset,.uexp,.ubulk,.json,.png';input.hidden=true;
    choose=el('button','Choose replacement…','btn primary');choose.id='mesh-replace-choose';choose.addEventListener('click',()=>input.click());
    input.addEventListener('change',()=>{if(input.files.length)replace([...input.files]);});
    const close=el('button','Close','btn');close.addEventListener('click',hide);
    cancel=el('button','Cancel replacement','btn');cancel.hidden=true;cancel.addEventListener('click',()=>glbCheck?glbCheck.abort():AtelierJobs.cancelCurrent('mesh-replace'));
    preview=el('button','View in 3D','btn');preview.addEventListener('click',()=>{hide();if(!returnContext.preserveViewport)AtelierViewport.openMesh(item.game_rel,item.name);});
    acceptFit=el('button','Use replacement','btn primary');acceptFit.addEventListener('click',publishFit);
    discardFit=el('button','Discard fit','btn');discardFit.addEventListener('click',()=>{
      if(busy)return;
      const wasHair=fit?.hair;
      resetProof();stage('select');showStatus('Fit discarded. Your original and saved edits are unchanged.');
      if(wasHair){
        rail?.show('hair');
        hair.open=true;
        if(moreHairStyles){panel.focus();loadHair();}
        else donorList.focus();
      }else choose.focus();
    });
    blenderFit=el('button','Open fitted copy in Blender','btn');blenderFit.addEventListener('click',async()=>{
      if(!fit||busy)return;
      const active=fit;blenderFit.disabled=true;
      try{
        const result=await postJSON('/api/mesh_fit_blender',{fit_token:active.token},active.project);
        if(fit!==active)return;
        if(!result.ok)throw Error(result.error||'Blender could not be opened.');
        showStatus('Open requested for a temporary copy. In Blender, use Save As, then fit the edited file again.');
      }catch(error){if(fit===active)showStatus(error.message);}
      finally{if(fit===active)blenderFit.disabled=false;}
    });
    const actions=el('div',undefined,'mesh-edit-actions');actions.append(close,cancel,choose,discardFit,acceptFit);
    proofPanel=el('section',undefined,'mesh-fit-proof');
    const proofTitle=el('h3','Preview the fit');proofTitle.tabIndex=-1;
    const labels=el('div',undefined,'mesh-fit-labels');labels.append(el('span','Game original'),el('span','Fitted replacement'));
    proofHost=el('div',undefined,'mesh-fit-canvas');
    scrub=el('input');scrub.type='range';scrub.min='0';scrub.step='0.01';scrub.value='0';scrub.setAttribute('aria-label','Scrub both previews');
    scrubTime=el('output','Rest pose');rest=el('button','Rest pose','btn');
    const timeline=el('div',undefined,'mesh-fit-timeline');timeline.append(scrub,scrubTime,rest);
    fitStatus=el('p');motionStatus=el('p');motionStatus.setAttribute('role','status');materialStatus=el('p');
    const confirmation=el('label',undefined,'mesh-fit-confirm');
    confirmFit=el('input');confirmFit.type='checkbox';confirmFit.addEventListener('change',()=>acceptFit.disabled=!confirmFit.checked||Boolean(fit?.dirty));
    confirmation.append(confirmFit,el('span','Check the preview first.'));
    const otherForm=el('label',undefined,'mesh-fit-confirm');
    previewOther=el('input');previewOther.type='checkbox';
    otherForm.append(previewOther,el('span'));
    slotReview=el('div',undefined,'mesh-slot-review');
    proofPanel.append(proofTitle,labels,proofHost);
    content=el('div',undefined,'mesh-edit-content editor-stage');
    const steps=el('p','Drop a model here or choose a file to preview it on the game rig.','mesh-fit-drop');
    const heading=el('h3','What are you replacing?','mesh-edit-question');
    hair=el('details',undefined,'mesh-import-details');hair.id='mesh-hair-swap';
    hairSummary=el('summary','Swap hair from another costume');
    hairStatus=el('p');hairStatus.id='mesh-hair-status';hairStatus.setAttribute('role','status');
    retryHair=el('button','Retry hairstyles','btn');retryHair.id='mesh-hair-retry';retryHair.type='button';retryHair.hidden=true;
    retryHair.addEventListener('click',()=>loadHair());
    donorList=el('select');donorList.id='mesh-hair-donor';donorList.setAttribute('aria-describedby',hairStatus.id);
    donorList.addEventListener('change',()=>{clearRetryParts();refreshHairButton();});
    const donorLabel=el('label','Take hair from');donorLabel.htmlFor=donorList.id;
    previewHair=el('button','Preview hair','btn primary');previewHair.id='mesh-hair-preview';
    previewHair.addEventListener('click',()=>{
      if(!previewHair.disabled)replace([],null,null,donorList.value,hairParts.get(donorList.selectedOptions[0])||null);
    });
    const pick=el('div',undefined,'mesh-hair-pick');pick.append(donorList,previewHair);
    retryParts=el('div',undefined,'mesh-hair-retry');
    hair.append(hairSummary,hairStatus,retryHair,donorLabel,pick,retryParts);
    hair.addEventListener('toggle',()=>{
      if(!hair.open)hairRequest?.abort();
      else if(!returnContext.hairSwap && !donorList.options.length && (!hairRequest || hairRequest.signal.aborted))loadHair();
    });
    content.append(heading,steps,targets);
    workspace=el('div',undefined,'mesh-workspace');
    settings=el('aside');settings.id='mesh-settings';
    const group=(tools,...nodes)=>{
      const section=el('div');
      section.dataset.toolPane=tools;
      section.append(...nodes);
      settings.append(section);
      return section;
    };
    const scaleHelp=el('details',undefined,'editor-disclosure');
    scaleHelp.append(el('summary','PSK units'),unitsRow);
    placement.append(coverage,scaleHelp);
    group('fit',placement);
    textureOptions=textures;
    materialStatus.dataset.toolPane='materials checks';
    settings.append(materialStatus,slotReview);
    group('materials',textures);
    group('rig',options,repairRow,rigHelp);
    hair.dataset.toolPane='hair';
    settings.append(hair);
    poseControls=group('pose',timeline);
    motionStatus.dataset.toolPane='pose checks';
    settings.append(motionStatus);
    group('fit checks',fitStatus);
    fitNote=el('p','Your changes need a new preview.','mesh-fit-note');
    fitNote.setAttribute('role','status');
    updateFit=el('button','Update preview','btn');
    updateFit.type='button';
    updateFit.addEventListener('click',refit);
    group('fit materials rig',fitNote,updateFit);
    sourceFiles=el('p',undefined,'mesh-file-list');
    fileHelp=el('div');
    fileHelp.append(help,companions,preview);
    group('file',description,sourceFiles,fileHelp,blenderFit);
    for(const control of Object.values(importControls)){
      control.addEventListener('input',checkSettings);
      control.addEventListener('change',checkSettings);
    }
    workspace.append(content,proofPanel,settings);
    panel.addEventListener('dragover',event=>{if(!busy&&!fit&&event.dataTransfer?.types.includes('Files'))event.preventDefault();});
    panel.addEventListener('drop',event=>{event.preventDefault();if(!returnContext.hairSwap&&!busy&&!fit&&event.dataTransfer?.files.length)replace([...event.dataTransfer.files]);});

    intake=el('strong');intake.id='mesh-intake';
    const feedback=el('div',undefined,'mesh-edit-feedback');feedback.append(intake,status);
    const footer=el('div',undefined,'mesh-edit-footer');footer.append(feedback,otherForm,confirmation,actions);
    panel.append(title,workspace,input,footer);resetProof(false);overlay.append(panel);document.body.append(overlay);
    AtelierJobDialogs.trap(overlay,panel,hide);
    window.addEventListener('atelier-job',event=>{const job=event.detail;if(busy&&job.kind==='mesh-replace')showStatus(job.stage);});
    window.addEventListener('atelier:project-assets',()=>{if(busyProject!==atelierProject())stopMotion();if(!busy&&fit&&fit.project!==atelierProject()){resetProof();showStatus('Project changed. Fit a replacement in the current project.');}});
    window.addEventListener('atelier:project-assets',()=>{
      if(overlay.classList.contains('active') && returnContext.project!==atelierProject()){
        hairRequest?.abort();donorProject=null;refreshHairButton();
        if(!busy)hide();
      }
    });
    window.addEventListener('pagehide',stopMotion);
  }
  async function open(target, context={}){
    if(!overlay)init();
    window.AtelierMaterialSaveFeedback?.stopRetiring(overlay);
    if(busy){overlay.classList.add('active');showMotion();panel.focus();return;}
    if(AtelierViewport?.hasPendingEdits()){AtelierViewport.focusPendingEdits();return;}
    if(!context.preserveViewport)await AtelierViewport?.close();
    if(!context.preserveViewport && document.querySelector('#viewport-overlay.active'))return;
    if(!target?.game_rel)return;
    returnContext={...context,project:atelierProject()};
    opener=document.activeElement;selectTarget(replacementTarget(target));
    for(const [key,control] of Object.entries(importControls)){
      if(control.tagName==='SELECT')control.value=control.dataset.default||'auto';
      else if(control.type==='number')control.value=control.defaultValue;
      else control.checked=key==='fit_weapon'?item.kind==='weapon':key!=='ao_invert';
    }
    overlay.classList.add('active');panel.focus();content.scrollTop=0;
    if(returnContext.hairSwap){targetGeneration++;targetRequest?.abort();loadHair();}
    else loadTargets(item);
  }
  async function add(target, context={}){
    if(!target?.game_rel)return;
    const project=atelierProject();
    try{
      const result=await atelierFetch('/api/mesh_add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({game_rel:target.game_rel})}).then(r=>r.json());
      if(!result.ok)throw Error(result.error||'Could not add the model');
      if(project!==atelierProject())return;
      refreshSidebarEntry(target.game_rel,target.name,'');renderGrid();await open(target,context);
    }catch(error){toast(error.message,'warning');}
  }
  async function replace(files,choices=null,previous=null,donor=null,parts=null){
    if(busy||(fit && fit!==previous) || (previous && previous.project!==atelierProject()))return;
    if(donor && (donorProject!==atelierProject()||donor!==donorList.value))return;
    const issue=!donor && window.AtelierIntake?.modelIssue(files);
    if(issue){stage('unsupported');showStatus(issue);input.value='';choose.focus();return;}
    if(!donor)for(const control of Object.values(importControls)){
      if(control.checkValidity())continue;
      rail?.show(control.closest('[data-tool-pane]')?.dataset.toolPane);
      for(let parent=control.parentElement;parent;parent=parent.parentElement){
        if(parent.localName==='details')parent.open=true;
      }
      control.focus();
      control.reportValidity();
      input.value='';
      return;
    }
    stage('checking');
    const project=atelierProject(),target={...item},form=new FormData();form.append('game_rel',target.game_rel);form.append('review','1');for(const file of files)form.append('files',file,file.name);
    const options=choices || importSettings();
    form.append('options',JSON.stringify(options));
    slotReview.inert=retryParts.inert=true;
    if(previous){
      discardFit.disabled=updateFit.disabled=true;
      confirmFit.disabled=true;
    }
    busy=true;refreshHairButton();choose.disabled=preview.disabled=true;for(const control of [...Object.values(importControls),...targets.querySelectorAll('button')])control.disabled=true;cancel.hidden=false;busyProject=project;
    try{
      const glbs=files.filter(file=>/\.glb$/i.test(file.name));
      let glbNote='';
      if(!previous && glbs.length===1){
        showStatus('Checking GLB structure…');showMotion();
        glbCheck=new AbortController();
        const check=await checkGlb(glbs[0],glbCheck.signal);
        glbCheck=null;
        if(check.cancelled||project!==atelierProject())throw Error('Replacement cancelled; existing edits were kept.');
        if(check.errors?.length){
          stage('unsupported');showStatus('GLB structure check failed. Fix the file and choose it again.',check.errors);
          return;
        }
        if(check.skipped)glbNote='Local GLB check skipped; Atelier used its normal mesh checks.';
      }
      showStatus(donor?'Checking the two hairstyles…':'Uploading replacement files…');showMotion();
      const result=donor?await AtelierJobs.run('/api/hair_swap/preview',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({game_rel:target.game_rel,donor,parts,find_fit:donor==='auto'}),project
      }):await AtelierJobs.run('/api/mesh_replace',{method:'POST',body:form,project});
      if(!result.ok){
        if(!previous && donor && result.retry_parts && project===atelierProject() && overlay.classList.contains('active')){
          mountHairParts(null,{parts:result.retry_parts},donor);
        }
        throw Error(result.error||(result.cancelled?'Replacement cancelled. Existing edits were kept.':'Replacement failed'));
      }
      if(!result.fit_token || result.state!=='fit-preview')throw Error('A fit preview was not returned.');
      if(project!==atelierProject()||!overlay.classList.contains('active')){
        void postJSON('/api/mesh_fit_discard',{fit_token:result.fit_token},project).catch(()=>{});return;
      }
      const info=result.validation||{},notes=[...(glbNote?[glbNote]:[]),...(info.warnings||[])];
      if(info.hair_swap && result.donor)donorList.value=result.donor;
      if(info.repaired_weight_vertices)notes.push('Some weights were repaired to fit the game rig. Check those parts in motion.');
      notes.push(...(info.material_bundle?.notes||[]));
      showStatus(donor && returnContext.savedForm
        ? returnContext.savedForm+' saved to the mod tray. Review this form separately.'
        : 'Preview only. No changes have been added to the mod tray.', notes);
      const keepOther=!!previous?.hair && previewOther.checked;
      const tool=previous ? rail?.active : undefined;
      if(previous)resetProof();
      void displayProof(result,project,target,files,options,keepOther,tool);
    }catch(error){
      stage(/not supported|unsupported/i.test(error.message)?'unsupported':'failed');
      showStatus(donor && returnContext.savedForm
        ? returnContext.savedForm+' saved to the mod tray. '+error.message : error.message);
    }
    finally{
      glbCheck=null;stopMotion();busy=false;refreshHairButton();
      slotReview.inert=retryParts.inert=false;discardFit.disabled=false;
      choose.disabled=preview.disabled=false;
      for(const control of [...Object.values(importControls),...targets.querySelectorAll('button')])control.disabled=false;
      cancel.hidden=true;input.value='';
      if(previous && fit===previous)checkSettings();
    }
  }
  window.AtelierMeshEdit=Object.freeze({add,open,replace});
})();
