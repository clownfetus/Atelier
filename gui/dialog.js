// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// One themed confirmation. The pending answer never blocks the renderer or native shell.
(() => {
  'use strict';
  let active = null;
  function show({title='Continue?', body='', confirmLabel='Continue', cancelLabel='Cancel', tone='default', review=null, owner=null} = {}) {
    if (active) return Promise.resolve(false);
    const opener = document.activeElement;
    const overlay = document.createElement('div'); overlay.id='atelier-confirm'; overlay.className='overlay active';
    // Confirmations may originate inside Model Studio (z-index 2200) or another
    // raised editor. Keep this modal above the currently open overlay.
    const layers=[...document.querySelectorAll('.overlay.active')].map(node=>Number.parseInt(getComputedStyle(node).zIndex,10)||0);
    overlay.style.zIndex=String(Math.max(300,...layers)+1);
    const panel = document.createElement('section'); panel.className='modal'; panel.tabIndex=-1;
    panel.setAttribute('role','alertdialog'); panel.setAttribute('aria-modal','true');
    panel.setAttribute('aria-labelledby','atelier-confirm-title'); panel.setAttribute('aria-describedby','atelier-confirm-body');
    const heading=document.createElement('h2'); heading.id='atelier-confirm-title'; heading.textContent=title;
    const text=document.createElement('p'); text.id='atelier-confirm-body'; text.textContent=body;
    const actions=document.createElement('div'); actions.className='modal-row';
    actions.setAttribute('role','group'); actions.setAttribute('aria-label','Decision');
    const cancel=document.createElement('button'); cancel.id='atelier-confirm-cancel'; cancel.className='btn'; cancel.textContent=cancelLabel;
    const accept=document.createElement('button'); accept.id='atelier-confirm-ok'; accept.className='btn primary'+(tone==='danger'?' danger':''); accept.textContent=confirmLabel;
    cancel.dataset.purpose = 'close';
    accept.dataset.purpose = tone === 'danger' ? 'risk' : 'commit';
    actions.append(cancel,accept); panel.append(heading,text,actions);
    if (review) {
      accept.disabled = true;
      actions.before(review.element);
    }
    let alternate;
    const ownerOverlay = owner?.closest('.overlay.active, dialog[open]');
    const inline = ownerOverlay && owner.getClientRects().length && !owner.hidden;
    const held = [];
    const ownerScroll = owner?.scrollTop;
    if (inline) {
      panel.className = 'north-question';
      panel.removeAttribute('aria-modal');
      panel.setAttribute('role','group');
      ownerOverlay.dataset.northAnswer = '';
      owner.append(panel);
      // Keep this question's own focus trap. Freeze all other controls inside
      // the existing active overlay without destroying the live form or edits.
      for (let child = panel; child !== ownerOverlay; child = child.parentElement) {
        for (const node of child.parentElement.children) {
          if (node === child || node.inert) continue;
          node.inert = true;
          held.push(node);
        }
      }
      window.AtelierNorthContinuity?.acknowledge(panel);
      panel.scrollIntoView({block:'nearest'});
    } else {
      overlay.append(panel);
      document.body.append(overlay);
      if (window.AtelierMotion?.isExpressive?.()) {
        panel.style.transformOrigin = '50% 42%';
        window.AtelierMotion.animate(panel, [
          {translate: '0 10px', scale: '0.97 0.955'},
          {translate: '0 0', scale: '1 1'},
        ], {duration: 260, easing: 'cubic-bezier(0.16, 1, 0.3, 1)'}, 'modal-pop');
        window.AtelierMotion.animate(panel, [
          {opacity: 0},
          {opacity: 1},
        ], {duration: 140, easing: 'ease-out'}, 'modal-fade');
        window.AtelierFoley?.pop?.();
      }
    }
    return new Promise(resolve => {
      const cancelWithOwner = () => finish(false);
      const finish = answer => {
        if (active?.overlay !== overlay) return;
        ownerOverlay?.removeEventListener('close', cancelWithOwner);
        document.removeEventListener('keydown', keys, true); document.removeEventListener('focusin', focus, true);
        review?.dispose();
        if (inline) {
          panel.remove();
          delete ownerOverlay.dataset.northAnswer;
          for (const node of held) node.inert = false;
          owner.scrollTop = ownerScroll;
        } else overlay.remove();
        active=null;
        if (opener?.isConnected) opener.focus({preventScroll:true});
        resolve(answer);
      };
      const focus = event => { if (!panel.contains(event.target)) cancel.focus(); };
      const keys = event => {
        event.stopImmediatePropagation();
        if (event.key==='Escape') { event.preventDefault(); finish(false); }
        else if (event.key==='Tab') {
          event.preventDefault();
          const stops = [cancel, ...panel.querySelectorAll('[tabindex="0"]'), ...(alternate ? [alternate] : []), ...(!accept.disabled ? [accept] : [])];
          const index = stops.indexOf(document.activeElement);
          stops[(index + (event.shiftKey ? -1 : 1) + stops.length) % stops.length].focus();
        }
      };
      active={overlay,finish};
      if (inline) ownerOverlay.addEventListener('close', cancelWithOwner);
      if (review) {
        review.prepare().then(ready => {
          if (active?.overlay !== overlay) return;
          accept.disabled = !ready;
          if (ready && review.alternateLabel) {
            alternate = document.createElement('button');
            alternate.className = 'btn';
            alternate.type = 'button';
            alternate.textContent = review.alternateLabel;
            alternate.addEventListener('click', () => finish('alternate'));
            accept.before(alternate);
          }
        }).catch(() => {
          if (active?.overlay === overlay) review.element.textContent = 'Could not check this file. Cancel and choose another.';
        });
      }
      cancel.addEventListener('click',()=>finish(false)); accept.addEventListener('click',()=>finish(true));
      overlay.addEventListener('click', event=>{if(event.target===overlay)finish(false);});
      document.addEventListener('keydown',keys,true); document.addEventListener('focusin',focus,true);
      (tone==='danger'?cancel:accept).focus();
    });
  }
  window.addEventListener('pagehide',()=>active?.finish(false));
  window.AtelierDialog=Object.freeze({confirm:show});
})();
