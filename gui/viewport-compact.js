// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// The three editing tools own live Assembly panels. The other tools are
// disclosures on the same rail. Resizing never moves the editor or renderer.
export function createStudioNavigation(assembly, leaveColours) {
  const byId = id => document.getElementById(id);
  const box = byId('viewport-box'), rail = byId('viewport-tools');
  const mode = byId('viewport-inspector-mode'), model = byId('viewport-model-menu');
  const media = matchMedia('(max-width: 740px), (max-width: 960px) and (max-height: 480px)');
  const active = () => box.dataset.studioPane || '';
  const button = pane => rail.querySelector('[data-studio-open="' + pane + '"]') || model.querySelector('summary');
  const menus = window.AtelierViewerRail.bind(rail, () => {
    leaveColours();
    assembly.setPanelsVisible(false);
  });
  function show(pane, focus = false) {
    if (pane && pane !== 'material' && !assembly.active()) {
      mode.click();
      if (!assembly.active()) return;
    }
    const previous = active();
    if (pane === 'all' && media.matches) pane = 'material';
    menus.dismiss();
    if (pane !== 'material' && pane !== 'all') leaveColours();
    assembly.setPanelsVisible(!!pane, pane);
    if (focus) button(pane || previous).focus({preventScroll:true});
  }
  function sync() {
    box.classList.toggle('compact-studio', media.matches);
    if (media.matches && active() === 'all') show('material', true);
    if (box.contains(document.activeElement) && !document.activeElement.getClientRects().length) {
      button(active()).focus({preventScroll:true});
    }
  }
  for (const tab of rail.querySelectorAll('[data-studio-open]')) {
    tab.addEventListener('click', () => show(active() === tab.dataset.studioOpen ? '' : tab.dataset.studioOpen, true));
  }
  byId('viewport-panels').addEventListener('click', () => show('all', true));
  media.addEventListener('change', sync);
  sync();
  return {
    show, sync,
    select() {
      if (active() === 'all' || active() === 'textures') return;
      show('material', active() === 'parts');
    },
    dismissMenu:() => menus.dismiss(true),
    dismissPanels() {
      if (!active()) return false;
      show('', true);
      return true;
    },
  };
}
