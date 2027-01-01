// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// A high-zoom dialog has room for the model or its inspector. Move the live
// controls, never their data, and return each to its own slot on resize/mount.
export function createCompactStudio(assembly) {
  const byId = id => document.getElementById(id);
  const media = matchMedia('(max-width: 660px), (max-width: 960px) and (max-height: 480px)');
  const overlay = byId('viewport-overlay'), box = byId('viewport-box');
  const panels = byId('viewport-panels'), settings = byId('viewport-settings-menu');
  const trigger = settings.querySelector('summary'), label = trigger.querySelector('span');
  const mode = byId('viewport-inspector-mode');
  mode.setAttribute('aria-description', mode.title);
  const bar = byId('viewport-compact-bar'), tools = byId('viewport-compact-tools');
  const context = document.createElement('div');
  context.id = 'viewport-compact-context';
  context.hidden = true;
  byId('viewport-materials').before(context);
  const moves = [
    ['viewport-inspect-tools', bar], ['viewport-tools', bar],
    ['viewport-inspector-mode', tools], ['viewport-playback', tools],
    ['viewport-capture-menu', byId('viewport-foot'), byId('viewport-capture-cancel')],
    ['viewport-unsaved', tools],
    ['assembly-geometry-reopen', context], ['assembly-stage-selection', context],
    ['assembly-textures', byId('viewport-body'), byId('viewport-materials')],
  ].map(([id, target, before]) => {
    const node = byId(id), home = document.createComment(id);
    node.before(home);
    return {node, home, target, before};
  });

  let widePanels = true;
  function sync() {
    const compact = media.matches && !overlay.classList.contains('mounted');
    if (compact === box.classList.contains('compact-studio')) return;
    const focused = document.activeElement;
    const inStudio = box.contains(focused);
    const open = box.querySelector('.vp-menu[open]');
    if (open) open.open = false;
    if (compact) widePanels = panels.getAttribute('aria-expanded') === 'true';
    box.classList.toggle('compact-studio', compact);
    bar.hidden = tools.hidden = context.hidden = !compact;
    for (const {node, home, target, before} of moves) {
      if (compact) target.insertBefore(node, before || null);
      else home.after(node);
    }
    label.textContent = compact ? 'View & tools' : 'View settings';
    // In the menu a delayed tooltip would consume Escape before the menu sees it.
    mode.title = compact ? '' : mode.getAttribute('aria-description');
    assembly.setPanelsVisible(!compact && widePanels);
    byId('viewport-body').scrollTop = 0;
    if (!inStudio) return;
    // A reparented or newly concealed control must not leave focus on <body>.
    const next = open?.querySelector('summary') || (tools.contains(focused) ? trigger : focused);
    (next.getClientRects().length && getComputedStyle(next).visibility !== 'hidden' ? next : panels)
      .focus({preventScroll:true});
  }
  function dismissPanels() {
    if (!box.classList.contains('compact-studio') || panels.getAttribute('aria-expanded') !== 'true') return false;
    assembly.setPanelsVisible(false);
    panels.focus({preventScroll:true});
    return true;
  }
  media.addEventListener('change', sync);
  sync();
  return {sync, dismissPanels};
}
