// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Keep Ctrl+S, disabled states, retry and focus on the original controls.
// The renderer never copies an action or infers inclusion from "saved".
export function createStudioTaskRail() {
  const byId = id => document.getElementById(id);
  const slot = byId('viewport-task-rail'), overlay = byId('viewport-overlay');
  const save = byId('viewport-mat-save'), review = byId('workspace-review');
  const dock = review.parentElement;
  let apply, actions;

  function sync() {
    // Match the existing save shortcut: material changes first if both are pending.
    const preview = apply && save.disabled && !save.hasAttribute('data-saving');
    const ready = overlay.matches('.mounted.active') && !review.disabled &&
      !apply && save.disabled && !save.hasAttribute('data-saving');
    const target = ready ? slot : dock;
    if (review.parentElement !== target) target.append(review);
    if (apply) {
      if (preview && apply.parentElement !== slot) slot.append(apply);
      if (!preview && apply.parentElement !== actions) actions.prepend(apply);
    }
    save.hidden = !!preview || ready;
  }
  // The tray owns the Review button; it can change on a project refresh,
  // exclusion or export. Never poll, and never observe live renderer updates.
  const observer = new MutationObserver(sync);
  observer.observe(review, {attributes:true, attributeFilter:['disabled']});
  observer.observe(overlay, {attributes:true, attributeFilter:['class']});
  return {
    sync,
    setApply(button, home) {
      if (apply && apply !== button && apply.parentElement === slot) actions.prepend(apply);
      apply = button; actions = home;
      sync();
    },
  };
}
