// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Delegate to dynamic editors too. Keep title as the no-script fallback and
// preserve accessible names while a themed tooltip replaces the native bubble.
(() => {
  'use strict';
  let owner, title, timer, tooltip, addedLabel = false;
  let input = 'pointer';
  const id = 'atelier-tooltip';
  function hide() {
    clearTimeout(timer);
    if (owner) {
      if (!owner.hasAttribute('title')) owner.setAttribute('title', title);
      const description = (owner.getAttribute('aria-describedby') || '').split(/\s+/).filter(value => value && value !== id).join(' ');
      if (description) owner.setAttribute('aria-describedby', description);
      else owner.removeAttribute('aria-describedby');
      if (addedLabel && owner.getAttribute('aria-label') === title) owner.removeAttribute('aria-label');
    }
    // The description goes at once; the bubble folds back into the edge it opened from (P4b.7).
    if (tooltip && !tooltip.hidden && !tooltip.dataset.folding) {
      const bubble = tooltip;
      const gone = () => {
        if (!bubble.dataset.folding) return; // Shown again before the fold ended.
        delete bubble.dataset.folding;
        if (typeof bubble.hidePopover === 'function' && bubble.matches(':popover-open')) bubble.hidePopover();
        bubble.hidden = true;
      };
      bubble.dataset.folding = '1';
      if (window.AtelierMotion?.fold) AtelierMotion.fold(bubble, bubble.dataset.unfoldEdge || 'top', gone, AtelierMotion.exitMs); else gone();
    }
    owner = null; addedLabel = false;
  }
  // A visual label can still help a pointer user. Announce it as a
  // description only when it adds something to the accessible name or hint.
  function addsDetail(node, value) {
    const normal = text => (text || '').replace(/\s+/g, ' ').trim().toLowerCase();
    const references = attr => (node.getAttribute(attr) || '').split(/\s+/)
      .filter(Boolean).map(key => document.getElementById(key)?.textContent || '');
    const names = references('aria-labelledby'), descriptions = references('aria-describedby');
    const labels = Array.from(node.labels || [], label => label.textContent);
    const known = [node.getAttribute('aria-label'), node.getAttribute('aria-description'),
      ...names, names.join(' '), ...descriptions, descriptions.join(' '), ...labels];
    if (!names.length && !node.hasAttribute('aria-label')) known.push(node.textContent);
    return !known.some(part => normal(part) === normal(value));
  }
  function show() {
    // A retiring editor can expose unrelated controls beneath a stationary pointer.
    if (!owner?.isConnected || document.querySelector('[data-asset-composed], [data-asset-flight]')) { hide(); return; }
    tooltip ||= Object.assign(document.createElement('div'), {id, className: 'studio-tooltip'});
    delete tooltip.dataset.folding;
    tooltip.setAttribute('role', 'tooltip');
    tooltip.textContent = title;
    // A dialog's top layer makes unrelated body children inert.
    (owner.closest('dialog[open]') || document.body).append(tooltip);
    tooltip.hidden = false;
    if (typeof tooltip.showPopover === 'function') {
      tooltip.setAttribute('popover', 'manual'); if (!tooltip.matches(':popover-open')) tooltip.showPopover();
    }
    const bounds = owner.getBoundingClientRect(), rect = tooltip.getBoundingClientRect();
    tooltip.style.left = Math.max(8, Math.min(bounds.left, innerWidth - rect.width - 8)) + 'px';
    // At compact heights an editor's fixed action row can sit directly below
    // the focused field. Open upwards there so the hint leaves Save visible.
    const bottom = owner.closest('.mat-body')?.getBoundingClientRect().bottom ?? innerHeight;
    const below = bounds.bottom + rect.height + 12 < Math.min(bottom, innerHeight);
    tooltip.style.top = (below ? bounds.bottom + 6 : Math.max(8, bounds.top - rect.height - 6)) + 'px';
    // Below its owner it opens downwards from its top edge; above, upwards from its bottom edge.
    tooltip.dataset.unfoldEdge = below ? 'top' : 'bottom';
    window.AtelierMotion?.unfold?.(tooltip, tooltip.dataset.unfoldEdge, AtelierMotion.fastMs);
    if (addsDetail(owner, title)) {
      owner.setAttribute('aria-describedby', ((owner.getAttribute('aria-describedby') || '') + ' ' + id).trim());
    }
  }
  function begin(target) {
    if (owner?.contains(target) || tooltip?.contains(target)) return;
    const candidate = target.closest?.('[title]');
    if (candidate === owner) return;
    hide();
    if (!candidate?.getAttribute('title')?.trim()) return;
    owner = candidate; title = owner.getAttribute('title');
    if (!owner.hasAttribute('aria-label') && !owner.hasAttribute('aria-labelledby') && !owner.labels?.length
        && (owner.matches('input,select,textarea') || owner.matches('button,a') && !owner.textContent.trim())) {
      owner.setAttribute('aria-label', title); addedLabel = true;
    }
    owner.removeAttribute('title');
    timer = setTimeout(show, 400);
  }
  document.addEventListener('pointerover', event => {
    // A view transition can retarget the stationary pointer after keyboard focus
    // moved. Preserve the focused control's description until focus/click leaves it.
    if (input === 'keyboard' && owner?.contains(document.activeElement) && !owner.contains(event.target)) return;
    begin(event.target);
  });
  let pointerX, pointerY;
  document.addEventListener('pointermove', event => {
    if (event.clientX === pointerX && event.clientY === pointerY) return;
    pointerX = event.clientX; pointerY = event.clientY;
    input = 'pointer';
    // A real pointer move takes over from keyboard focus, including a focused first card.
    begin(event.target);
  });
  document.addEventListener('focusin', event => { if (input === 'keyboard') begin(event.target); });
  for (const type of ['pointerout', 'focusout']) document.addEventListener(type, event => {
    if ((owner?.contains(event.target) || tooltip?.contains(event.target))
        && !owner?.contains(event.relatedTarget) && !tooltip?.contains(event.relatedTarget)) hide();
  });
  document.addEventListener('keydown', event => {
    input = 'keyboard';
    if (event.key !== 'Escape') return;
    if (owner?.contains(event.target) && tooltip && !tooltip.hidden && !tooltip.dataset.folding) {
      event.preventDefault();
    }
    hide();
  }, true);
  document.addEventListener('pointerdown', () => { input = 'pointer'; hide(); }, true);
  document.addEventListener('scroll', hide, true);
  window.addEventListener('blur', hide);
})();
