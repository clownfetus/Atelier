// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Repatcher modal controller (extracted from gui/app.js).
(() => {
  'use strict';

  let review = null;
  const extraLinks = document.getElementById("repatch-extra-links");
  const relink = document.getElementById("repatch-relink");
  const batchButton = document.getElementById("repatch-batch");
  const fixFolder = document.getElementById("repatch-fix-folder");
  const replaceFolder = document.getElementById("repatch-replace-folder");
  const folderMode = document.getElementById("repatch-mode-folder");
  const packageMode = document.getElementById("repatch-mode-package");
  const back = document.createElement("button");
  back.type = "button";
  back.className = "btn";
  back.textContent = "Back to Activity";
  back.hidden = true;
  document.getElementById("repatch-close").before(back);
  back.addEventListener("click", () => closeRepatcher(true));

  function showMode(batch) {
    if (!review || review.busy) return;
    if (review.batch !== batch) {
      // A passive return must never re-arm an in-place replacement.
      replaceFolder.checked = false;
      resetReplacement();
      review.updateSelection?.();
    }
    review.batch = batch;
    _repatchOverlay.dataset.scope = batch ? "folder" : "package";
    folderMode.setAttribute("aria-pressed", String(batch));
    packageMode.setAttribute("aria-pressed", String(!batch));
    document.getElementById("repatch-folder").hidden = !batch;
    document.getElementById("repatch-single").hidden = batch;
    document.getElementById("repatch-pick").hidden = batch;
    document.getElementById("repatch-file").hidden = batch && !review.folder;
    const result = document.getElementById("repatch-result");
    result.hidden = result.dataset.scope !== _repatchOverlay.dataset.scope;
    _repatchOverlay.querySelector(".repatch-body").scrollTop = 0;
    updateBatch();
  }
  folderMode.addEventListener("click", () => showMode(true));
  packageMode.addEventListener("click", () => showMode(false));

  const forcedColours = matchMedia("(forced-colors: active)");
  function canMove() {
    return !document.hidden && !forcedColours.matches && _repatchOverlay.classList.contains("active") &&
      window.AtelierMotionPolicy?.mode?.() === "full";
  }

  // Cues decorate the actual setting/job. No animation owns a state change.
  function settle(piece, from, duration) {
    if (!canMove() || !piece?.animate) return;
    try {
      for (const cue of piece.getAnimations()) cue.cancel();
      piece.animate([{translate: from}, {translate: "0 0"}], {
        duration, easing: window.AtelierMotion?.ease?.standard || "ease-out",
      });
    } catch (_) { /* The final pose and label are already in place. */ }
  }

  function stopCues() {
    for (const piece of _repatchOverlay.querySelectorAll(".repatch-sheet, .repatch-bookmark, .repatch-reviewed")) {
      if (piece.classList.contains("repatch-reviewed")) window.AtelierMotion?.unfoldStop?.(piece);
      else for (const cue of piece.getAnimations()) cue.cancel();
    }
  }

  function revealReceipt(details) {
    if (!canMove() || !details.querySelector(".repatch-mod-list > *") ||
        _repatchOverlay.querySelector("button:hover") || details.matches(":hover")) return;
    try {
      if (!window.AtelierMotion?.unfold?.(details, "top")) return;
    } catch (_) { return; } // A display failure cannot invalidate a checked folder.
    const stop = () => window.AtelierMotion.unfoldStop?.(details);
    details.addEventListener("pointerenter", stop, {once: true});
    details.addEventListener("focusin", stop, {once: true});
  }

  document.getElementById('repatch-result').addEventListener('animationend', event => {
    if (event.animationName === 'north-repair-contact') event.currentTarget.classList.remove('north-repair-complete');
  });

  function updateBatch() {
    const count = review.packageIds.length;
    const replacing = replaceFolder.checked;
    const changedProject = review.project !== window.atelierProject?.();
    folderMode.disabled = packageMode.disabled = review.busy;
    batchButton.disabled = review.busy || changedProject;
    replaceFolder.disabled = review.busy || review.copiesOnly || changedProject;
    fixFolder.disabled = review.busy || changedProject || !review.folderToken || !count ||
      (replacing && !review.verifiedSelection);
    const safeNext = !fixFolder.disabled && !replacing && review.verifiedSelection;
    fixFolder.classList.toggle("primary", safeNext);
    fixFolder.classList.toggle("danger", replacing && !fixFolder.disabled);
    batchButton.classList.toggle("primary", !batchButton.disabled && !safeNext && fixFolder.disabled);
    batchButton.textContent = (review.folderToken || (review.checkingFolder && review.lastCheck))
      ? "Check again" : "Check folder";
    fixFolder.textContent = replacing ? `Back up and replace ${count} ${count === 1 ? "mod" : "mods"}` : "Save copies";
    const destination = document.getElementById("repatch-folder-destination");
    if (changedProject) destination.textContent = "Project changed. Reopen Repatch in the current project.";
    else if (review.checkingFolder) destination.textContent = "Finish the new check before saving copies or replacing mods.";
    else if (review.folderReason) destination.textContent = review.folderReason;
    else if (review.folderToken && !count) destination.textContent = replacing
      ? "Select a mod marked Ready to fix. Archives marked Copies only cannot be replaced."
      : "Select at least one checked mod to save a separate copy.";
    else if (review.copiesOnly) destination.textContent = "These repairs can only be saved as separate copies.";
    else if (replacing) destination.textContent = review.folderToken
      ? "Back up and replace the selected mods. Close Marvel Rivals first."
      : "Check the folder first to find mods that can be replaced.";
    else destination.textContent = "Save repaired copies separately and leave the originals unchanged.";
    document.getElementById("repatch-batch-hint").textContent = review.folder
      ? "Check this folder and its subfolders for moved textures."
      : "Check the installed mods folder for moved textures.";
  }

  function resetFolderChoice({keepMode = false, keepPrevious = false, reason = ""} = {}) {
    review.folderToken = null;
    review.folderReason = reason;
    review.copiesOnly = false;
    review.packageIds = [];
    review.verifiedSelection = false;
    review.updateSelection = null;
    if (!keepPrevious) review.lastCheck = null;
    if (!keepMode) replaceFolder.checked = false;
  }

  replaceFolder.addEventListener("change", event => {
    if (review.updateSelection) review.updateSelection();
    else updateBatch();
    if (!event.isTrusted || !canMove()) return;
    const [original, copy] = _repatchOverlay.querySelectorAll(".repatch-sheet");
    settle(original, replaceFolder.checked ? "0 4px" : "0 -4px", 160);
    settle(copy, replaceFolder.checked ? "4px 0" : "-4px 0", 160);
  });

  function updateRunLabel() {
    document.getElementById("repatch-run-label").textContent =
      document.getElementById("repatch-replace").checked ? "Repatch and replace" : "Repatch";
  }

  function chosenPackage() {
    const packageId = document.getElementById("repatch-package").value;
    return review?.packages.find(entry => entry.id === packageId);
  }

  function resetReplacement() {
    const selected = chosenPackage();
    const canReplace = selected?.can_replace === true;
    const replace = document.getElementById("repatch-replace");
    replace.checked = false;
    replace.disabled = !canReplace;
    document.getElementById("repatch-replace-row").hidden = !canReplace;
    const reason = document.getElementById("repatch-replace-unavailable");
    reason.textContent = selected?.replacement_reason || "";
    reason.hidden = !reason.textContent;
    updateRunLabel();
  }

  function clearLinks() {
    extraLinks.replaceChildren();
    extraLinks.hidden = true;
  }

  function offerMissingLinks(result, paths) {
    if (!paths?.length) return;
    const add = document.createElement("button");
    add.type = "button";
    add.className = "btn";
    add.textContent = "Link a missing texture…";
    add.addEventListener("click", () => {
      const row = document.createElement("fieldset");
      const legend = document.createElement("legend");
      legend.textContent = "Extra texture link for this run";
      const file = document.createElement("select");
      file.append(...paths.map(path => new Option(path, path)));
      const owner = document.createElement("input");
      owner.placeholder = "Characters/…/Materials/MI_Head";
      const slot = document.createElement("input");
      slot.placeholder = "BaseColor";
      row.append(legend);
      for (const [field, name] of [[file, "Mod texture"], [owner, "Current material path"], [slot, "Texture slot"]]) {
        const label = document.createElement("label");
        label.textContent = name;
        field.className = "setup-input repatch-field";
        label.append(field);
        row.append(label);
      }
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn";
      remove.textContent = "Remove link";
      remove.addEventListener("click", () => {
        row.remove();
        extraLinks.hidden = !extraLinks.childElementCount;
        relink.focus();
      });
      row.append(remove);
      extraLinks.append(row);
      relink.checked = true;
      extraLinks.hidden = false;
      document.querySelector(".repatch-repair-options").open = true;
      file.focus();
    });
    result.append(document.createElement("br"), add);
  }

  function showProgress(source, recognise = false) {
    _repatchOverlay.classList.add("active");
    const line = _repatchOverlay.querySelector(".repatch-progress-line");
    line?.querySelector(".repatch-bookmark")?.remove();
    let tab;
    if (line && source && review.update && review.jobId === source.id && review.project === source.project) {
      tab = document.createElement("span");
      tab.className = "repatch-bookmark";
      tab.textContent = source.label;
      line.prepend(tab);
    }
    // On an Activity handoff, focus the return action. Close owns a delayed
    // tooltip which would otherwise consume Escape after reading the progress.
    const focusTarget = back.hidden ? document.getElementById("repatch-close") : back;
    focusTarget.focus({preventScroll: true});
    document.getElementById("repatch-result").scrollIntoView({block: "nearest"});
    const motion = window.AtelierNorthContinuity;
    if (recognise && tab && motion?.mode() === "full") motion.destination(tab, focusTarget);
  }

  function openRepatcher(options) {
    const project = window.atelierProject?.();
    const source = options?.job;
    // Recheck the exact Activity run, never another active job or a stale snapshot.
    const job = window.AtelierJobs?.current?.("repatch", project, source?.id);
    if (source && (!job || source.id !== job.id || source.project !== project || source.kind !== job.kind)) return;
    back.hidden = !options?.returnToActivity;
    // Hiding the window leaves the existing polling loop, controls and review intact.
    // A folder check may even finish while hidden, with the review ready to reopen.
    if (review?.project === project && (review?.update || review?.hidden) &&
        (!job || !review.jobId || review.jobId === job.id)) {
      review.hidden = false;
      review.fromActivity = !!options?.job;
      review.returnToActivity = options?.returnToActivity;
      if (job) review.update?.(job);
      showProgress(source && job, options?.recogniseJob);
      return;
    }
    review = {path: "", busy: false, packages: [], project, fromActivity: !!options?.job,
      returnToActivity: options?.returnToActivity};
    resetFolderChoice();
    updateBatch();
    document.getElementById("repatch-pick").disabled = false;
    document.getElementById("repatch-pick-folder").disabled = false;
    window.AtelierModRepair?.select();
    document.getElementById("repatch-file").textContent = "";
    document.getElementById("repatch-package-row").hidden = true;
    document.getElementById("repatch-package").replaceChildren();
    document.getElementById("repatch-package").disabled = false;
    resetReplacement();
    document.getElementById("repatch-lockrow").style.display = "none";
    document.getElementById("repatch-unlock").value = "";
    document.getElementById("repatch-stage").checked = false;
    document.querySelector(".repatch-repair-options").open = false;
    document.getElementById("repatch-cooked-options").disabled = false;
    relink.checked = true;
    clearLinks();
    document.getElementById("repatch-kawaii").checked = true;
    document.getElementById("repatch-rebuild-chains").checked = false;
    document.getElementById("repatch-kawaii-json").value = "";
    document.getElementById("repatch-visibility").value = "auto";
    document.getElementById("repatch-visibility-mesh").value = "";
    document.getElementById("repatch-visibility-values").value = "";
    updateCookedOptions();
    document.getElementById("repatch-run").disabled = true;
    const res = document.getElementById("repatch-result"); res.style.display = "none"; res.innerHTML = ""; delete res.dataset.state;
    showMode(job ? job.label !== "Repatch mod" : !options?.onePackage);
    document.getElementById("repatch-overlay").classList.add("active");
    document.querySelector(".repatch-body").scrollTop = 0;
    if (window.lucide) lucide.createIcons();
    if (job) {
      // A page reload can leave a live job without a local form. Follow its ID only.
      runRepatch(job.label !== "Repatch mod", ["Fix checked mods", "Save repaired copies"].includes(job.label), job);
      showProgress(source && job, options?.recogniseJob);
    } else {
      (review.batch ? batchButton : document.getElementById("repatch-pick")).focus();
    }
  }

  function showChanges(container, label, changes) {
    if (!changes.length) return;
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = label;
    const list = document.createElement("ul");
    for (const change of changes) {
      const item = document.createElement("li");
      item.textContent = change;
      list.append(item);
    }
    details.append(summary, list);
    container.append(details);
  }

  function closeRepatcher(returnToJob = false) {
    const restore = returnToJob === true && review?.returnToActivity;
    stopCues();
    _repatchOverlay.querySelector(".repatch-bookmark")?.remove();
    document.getElementById('repatch-result').classList.remove('north-repair-complete');
    _repatchOverlay.classList.remove("active");
    if (review?.fromActivity) document.getElementById("job-activity")?.focus();
    if (review?.update) review.hidden = true;
    else review = null;
    if (restore) restore();
  }

  function updateCookedOptions() {
    extraLinks.hidden = !relink.checked || !extraLinks.childElementCount;
    document.getElementById("repatch-kawaii-settings").hidden = !document.getElementById("repatch-kawaii").checked;
    document.getElementById("repatch-visibility-masks").hidden =
      document.getElementById("repatch-visibility").value !== "masks";
  }

  function cookedOptions() {
    const kawaii = document.getElementById("repatch-kawaii").checked;
    const visibility = document.getElementById("repatch-visibility").value;
    const options = { kawaii, visibility, relink_textures: relink.checked };
    if (relink.checked && extraLinks.childElementCount) {
      options.extra_links = Array.from(extraLinks.children, row => {
        const [texture, material, slot] = row.querySelectorAll("select, input");
        if (!material.value.trim() || !slot.value.trim()) {
          throw new Error("Enter the material path and slot for each extra texture link.");
        }
        return {texture: texture.value, material: material.value.trim(), slot: slot.value.trim()};
      });
    }
    if (kawaii) {
      options.rebuild_chains = document.getElementById("repatch-rebuild-chains").checked;
      const settings = document.getElementById("repatch-kawaii-json").value.trim();
      if (settings) {
        try {
          options.settings = JSON.parse(settings);
        } catch (_) {
          throw new Error("Enter valid JSON for the KawaiiPhysics overrides.");
        }
        if (!options.settings || typeof options.settings !== "object" || Array.isArray(options.settings)) {
          throw new Error("KawaiiPhysics overrides must be a JSON object.");
        }
      }
    }
    if (visibility === "masks") {
      options.mesh = document.getElementById("repatch-visibility-mesh").value.trim();
      options.bitmaps = document.getElementById("repatch-visibility-values").value.trim();
      if (!options.mesh || !options.bitmaps) throw new Error("Enter a mesh path and at least one LOD mask.");
    }
    return options;
  }

  document.getElementById("repatch-kawaii")?.addEventListener("change", updateCookedOptions);
  relink.addEventListener("change", updateCookedOptions);
  document.getElementById("repatch-visibility")?.addEventListener("change", updateCookedOptions);
  document.getElementById("repatch-replace")?.addEventListener("change", updateRunLabel);

  document.getElementById("repatch-close")?.addEventListener("click", closeRepatcher);
  const _repatchOverlay = document.getElementById("repatch-overlay");
  window.addEventListener("atelier:preferences", stopCues);
  document.addEventListener("visibilitychange", stopCues);
  forcedColours.addEventListener("change", stopCues);
  _repatchOverlay?.addEventListener("click", event => {
    if (event.target === _repatchOverlay) closeRepatcher();
  });
  _repatchOverlay?.addEventListener("keydown", event => {
    if (event.defaultPrevented || event.key !== "Escape") return;
    if (CSS.supports("selector(select:open)") && _repatchOverlay.querySelector("select:open")) return;
    event.preventDefault();
    event.stopPropagation();
    closeRepatcher(true);
  });

  async function chooseRepatchSource(folder) {
    const selected = review;
    if (!selected || selected.busy) return;
    const pick = document.getElementById("repatch-pick");
    const pickFolder = document.getElementById("repatch-pick-folder");
    const run = document.getElementById("repatch-run");
    pick.disabled = pickFolder.disabled = run.disabled = batchButton.disabled = fixFolder.disabled =
      replaceFolder.disabled = selected.busy = true;
    updateBatch();
    try {
      const r = await api("/api/pick_mod_file", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ folder }),
      });
      if (review !== selected) return;
      if (!r?.ok) {
        toast(r?.error || "Couldn’t choose a mod.", "warning");
        return;
      }
      if (!r.path) return;
      selected.path = r.path;
      selected.folder = folder;
      resetFolderChoice({reason: folder && selected.folderToken ? "Folder changed. Check the folder again." : ""});
      if (r.unreadable_archives?.length) {
        toast("Some archives couldn’t be opened. Check folder lists them for review.", "warning");
      }
      clearLinks();
      document.getElementById("repatch-file").textContent = r.path;
      document.getElementById("repatch-file").hidden = false;
      const packages = selected.packages = r.packages || [];
      const quickCheck = !folder && packages.length <= 1 && /\.(zip|pak|utoc|ucas)$/i.test(r.path);
      window.AtelierModRepair?.select(quickCheck ? r.path : "");
      const packageSelect = document.getElementById("repatch-package");
      packageSelect.replaceChildren(...packages.map(entry => new Option(entry.name, entry.id)));
      document.getElementById("repatch-package-row").hidden = packages.length <= 1;
      resetReplacement();
      document.getElementById("repatch-lockrow").style.display = r.locked ? "block" : "none";
      document.getElementById("repatch-unlock").value = "";
      document.getElementById("repatch-result").style.display = "none";
    } catch (_) {
      if (review === selected) toast("Couldn’t choose a mod.", "warning");
    } finally {
      if (review === selected) {
        pick.disabled = pickFolder.disabled = selected.busy = false;
        updateBatch();
        run.disabled = !selected.path;
      }
    }
  }

  document.getElementById("repatch-pick")?.addEventListener("click", () => chooseRepatchSource(false));
  document.getElementById("repatch-pick-folder")?.addEventListener("click", () => chooseRepatchSource(true));
  document.getElementById("repatch-package")?.addEventListener("change", () => {
    clearLinks();
    resetFolderChoice();
    updateBatch();
    resetReplacement();
    document.getElementById("repatch-lockrow").style.display = "none";
    document.getElementById("repatch-unlock").value = "";
    document.getElementById("repatch-result").style.display = "none";
  });

  function folderRows(result, response, project, readOnly = false) {
    const {packages = []} = response;
    const owner = review;
    const token = readOnly ? null : owner.folderToken;
    const isChoice = row => token && eligibleRepair(row);
    const choices = packages.filter(isChoice);
    const selected = new Set(choices.map(row => row.id));
    const list = document.createElement("div");
    list.className = "repatch-mod-list";
    list.tabIndex = 0;
    list.setAttribute("role", "region");
    list.setAttribute("aria-label", "Checked mods");
    const all = document.createElement("input");
    all.type = "checkbox";
    const allLabel = document.createElement("label");
    const label = document.createTextNode("Select all");
    allLabel.append(all, label);
    const count = document.createElement("span");
    count.setAttribute("role", "status");
    const selection = document.createElement("div");
    selection.className = "repatch-selection";
    selection.append(allLabel, count);
    const inputs = new Map();
    const eligible = row => !replaceFolder.checked || (row.ready === true && !row.copy_only);
    function updateSelection() {
      if (review !== owner || review.folderToken !== token) return;
      const available = choices.filter(eligible);
      review.packageIds = available.filter(row => selected.has(row.id)).map(row => row.id);
      review.verifiedSelection = available.some(row => row.ready === true && !row.copy_only && selected.has(row.id));
      let visible = 0, checked = 0;
      for (const [row, input] of inputs) {
        input.disabled = !eligible(row);
        input.checked = !input.disabled && selected.has(row.id);
        if (!input.disabled) visible++;
        if (input.checked) checked++;
      }
      all.disabled = !visible;
      all.checked = visible > 0 && checked === visible;
      all.indeterminate = checked > 0 && checked < visible;
      label.data = visible === available.length ? "Select all" : "Select all shown";
      const hidden = review.packageIds.length - checked;
      count.textContent = `${review.packageIds.length} of ${available.length} selected` +
        (hidden ? ` · ${hidden} selected outside this filter` : "");
      updateBatch();
    }
    all.addEventListener("change", () => {
      for (const row of inputs.keys()) {
        if (eligible(row)) all.checked ? selected.add(row.id) : selected.delete(row.id);
      }
      updateSelection();
    });
    function draw(rows) {
      list.replaceChildren();
      inputs.clear();
      if (!rows.length) list.textContent = "No mods match these filters.";
      for (const row of rows) {
        const canSelect = isChoice(row);
        const item = document.createElement(canSelect ? "label" : "div");
        if (canSelect) {
          const input = document.createElement("input");
          input.type = "checkbox";
          input.setAttribute("aria-label", row.name);
          input.addEventListener("change", () => {
            input.checked ? selected.add(row.id) : selected.delete(row.id);
            updateSelection();
          });
          inputs.set(row, input);
          item.append(input);
        }
        const info = document.createElement("span");
        info.textContent = row.name;
        const note = document.createElement("span");
        note.className = "muted";
        const category = window.AtelierJobs?.repairCategory?.(row) ||
          (row.issues?.length || row.issue ? "Needs review" : row.already_fixed ? "Already fixed" : "");
        if (category === "Needs review") {
          item.classList.add("repatch-row-warning");
          const icon = document.createElement("span");
          icon.className = "repatch-warning-symbol";
          icon.setAttribute("aria-hidden", "true");
          icon.textContent = "!";
          item.append(icon);
        }
        note.textContent = [category,
          row.link_count ? (row.link_count === 1 ? "1 texture link" : `${row.link_count} texture links`) : "",
          row.skipped, row.issue, ...(row.issues || []), !row.files?.length && row.copy_only,
          row.compatibility?.state !== 'unavailable' && row.compatibility?.message].filter(Boolean).join(" · ");
        info.append(note);
        if (row.fixed && row.backup) info.append(revealLink("Show backup for " + row.name, {select: row.backup}, project));
        item.append(info);
        list.append(item);
      }
      if (choices.length) updateSelection();
    }
    if (window.AtelierJobs?.repairFilters) result.append(window.AtelierJobs.repairFilters(packages, draw));
    if (choices.length) {
      result.append(selection);
      review.updateSelection = updateSelection;
    }
    result.append(list);
    draw(packages);
  }

  function showPreviousCheck(result, response, project) {
    if (!response) return;
    const history = document.createElement("details");
    history.className = "repatch-previous-check";
    history.open = true;
    const heading = document.createElement("summary");
    heading.textContent = "Previous check · Not available for repair";
    const summary = document.createElement("p");
    summary.textContent = `${response.checked} checked · ${response.fixable} ready to fix at the time`;
    const rows = document.createElement("div");
    history.append(heading, summary, rows);
    folderRows(rows, response, project, true);
    result.append(history);
  }

  function eligibleRepair(row) {
    return typeof row.id === "string" && row.id && (row.ready === true || row.copy_only) &&
      !row.skipped && !row.already_fixed && !row.issue && !row.issues?.length && row.status !== "review";
  }

  function showFolderCheck(result, response) {
    const {checked, fixable, packages} = response;
    const needsReview = packages.some(row => row.issues?.length || row.issue || row.status === "review");
    const skipped = packages.some(row => row.skipped);
    result.dataset.state = needsReview || skipped ? "warning" : "success";
    const title = document.createElement("strong");
    title.textContent = `${checked} checked · ${fixable} ready to fix`;
    if (response.already_fixed) title.textContent += ` · ${response.already_fixed} already fixed`;
    const copyOnly = packages.filter(row => row.copy_only);
    if (copyOnly.length) title.textContent += ` · ${copyOnly.length} for separate copies only`;
    const recovery = needsReview ? " Review the flagged mods before repairing them."
      : !fixable && !copyOnly.length ? skipped ? " Check the skipped items." : " No repairs needed." : "";
    result.replaceChildren(title, document.createElement("br"), "No mods were replaced." + recovery);
  }

  function showFolderCopies(result, response, project) {
    const {batch, report} = response;
    result.dataset.state = batch.review || batch.user_skipped || batch.vfx_skipped ? "warning" : "success";
    const title = document.createElement("strong");
    title.textContent = batch.saved + (batch.saved === 1 ? " copy saved" : " copies saved");
    if (batch.already_fixed) title.textContent += ` · ${batch.already_fixed} already fixed`;
    result.replaceChildren(title, " · Originals unchanged", document.createElement("br"),
      revealLink("Show report and copies", {select: report}, project));
  }

  function showFolderFix(result, response) {
    const {fixed, packages} = response;
    result.dataset.state = packages.some(row => row.fixed === false) ? "warning" : "success";
    const title = document.createElement("strong");
    title.textContent = fixed + (fixed === 1 ? " mod replaced" : " mods replaced");
    result.replaceChildren(title);
  }

  batchButton.addEventListener("click", () => runRepatch(true));
  fixFolder.addEventListener("click", () => runRepatch(true, true));
  document.getElementById("repatch-run")?.addEventListener("click", () => runRepatch(false));

  function repatchProgress(result, batch, action) {
    const stage = !batch ? "Repatching…" : action === "copy" ? "Saving repaired copies…"
      : action === "fix" ? "Replacing checked mods…" : "Checking mods for moved textures…";
    if (!window.AtelierJobs?.repatchHeader) {
      result.textContent = stage;
      return () => {};
    }
    const label = !batch ? "Repatch mod" : action === "copy" ? "Save repaired copies"
      : action === "fix" ? "Fix checked mods" : "Check mods folder";
    return window.AtelierJobs.repatchHeader(result, {label, stage, state:"starting"});
  }

  async function runRepatch(batch, fixing = false, existing = null) {
    const selected = review;
    if (!selected || selected.busy || selected.batch !== batch) return;
    if (!existing && batch && selected.project !== window.atelierProject?.()) {
      resetFolderChoice({reason: "Project changed. Reopen Repatch in the current project."});
      updateBatch();
      return;
    }
    if (!existing && ((!batch && !selected.path) ||
        (fixing && (!selected.folderToken || !selected.packageIds.length ||
          (replaceFolder.checked && !selected.verifiedSelection))))) return;
    const previous = batch && !fixing ? selected.lastCheck : null;
    if (batch && !fixing) resetFolderChoice({keepMode: true, keepPrevious: true});
    const replacing = existing ? existing.label === "Fix checked mods" : replaceFolder.checked;
    const action = !fixing ? "check" : replacing ? "fix" : "copy";
    const folderAction = fixing ? fixFolder : batchButton;
    const hadFocus = batch && document.activeElement === folderAction;
    const project = window.atelierProject?.();
    const btn = document.getElementById("repatch-run");
    const pick = document.getElementById("repatch-pick");
    const pickFolder = document.getElementById("repatch-pick-folder");
    const packageSelect = document.getElementById("repatch-package");
    const options = document.getElementById("repatch-cooked-options");
    const replace = document.getElementById("repatch-replace");
    const replacementAvailable = !replace.disabled;
    const replaceOriginal = replacementAvailable && replace.checked;
    const replacementToken = chosenPackage()?.replace_token;
    const result = document.getElementById("repatch-result");
    result.dataset.scope = batch ? "folder" : "package";
    // Announce the summary, not every control in a long folder report.
    result.removeAttribute("role");
    result.hidden = false;
    result.style.display = "block";
    let cooked;
    try {
      if (!batch && !existing) {
        resetFolderChoice();
        updateBatch();
        cooked = cookedOptions();
      }
    } catch (error) {
      result.dataset.state = "error";
      result.setAttribute("role", "status");
      result.textContent = error.message;
      return;
    }
    btn.disabled = batchButton.disabled = fixFolder.disabled = pick.disabled = pickFolder.disabled = packageSelect.disabled =
      options.disabled = replace.disabled = replaceFolder.disabled = selected.busy = true;
    selected.checkingFolder = batch && !fixing;
    updateBatch();
    result.classList.remove('north-repair-complete');
    result.dataset.state = "busy";
    // A blocked replacement (e.g. the game is running) keeps the review and its selection.
    const reviewed = fixing ? result.querySelector(".repatch-reviewed") : null;
    const progress = repatchProgress(result, batch, action);
    showPreviousCheck(result, previous, project);
    if (reviewed) {
      // Keep the reviewed packages legible while saving. Use the live nodes but
      // freeze their controls until the worker returns; never duplicate their IDs.
      reviewed.inert = true;
      reviewed.classList.add('north-repair-hold');
      result.append(reviewed);
    }
    const stage = !batch && document.getElementById("repatch-stage").checked;
    selected.jobId = null;
    const onUpdate = job => {
      if (review !== selected || (selected.jobId && selected.jobId !== job.id)) return;
      selected.jobId = job.id;
      if (["queued", "running", "cancelling"].includes(job.state)) progress(job);
    };
    if (window.AtelierJobs) selected.update = onUpdate;
    try {
      let r;
      if (existing) {
        onUpdate(existing);
        r = await window.AtelierJobs.follow(existing.id, project, onUpdate);
      } else {
        const payload = batch ? {folder_repair: true, folder_action: action,
          ...(fixing ? {folder_token: selected.folderToken, package_ids: selected.packageIds} : {}),
          ...(selected.folder ? {path: selected.path} : {})}
          : {path: selected.path, unlock: document.getElementById("repatch-unlock").value,
             package_id: packageSelect.value || null, stage_as_project: stage, cooked_repair: cooked,
             ...(replaceOriginal ? {replace_original: true, replace_token: replacementToken} : {})};
        r = await (window.AtelierJobs?.run || api)("/api/repatch", {
          project, ...(window.AtelierJobs ? {onUpdate} : {}),
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      }
      if (r.ok && stage && project === window.atelierProject?.()) renderGrid();
      if (review !== selected) return;
      if (reviewed) {
        reviewed.inert = false;
        reviewed.classList.remove('north-repair-hold');
        reviewed.remove();
      }
      result.replaceChildren();
      if (!r.ok) {
        if (r.needs_check || (batch && (r.cancelled || r.interrupted))) {
          resetFolderChoice({reason: r.needs_check ? "Review out of date. Check the folder again."
            : "Review interrupted. Check the folder again before saving.", keepPrevious: !!previous});
        }
        if (previous && !selected.folderReason) selected.folderReason = "Check the folder again before saving copies or replacing mods.";
        result.dataset.state = r.cancelled ? "warning" : "error";
        result.textContent = r.error || (batch ? "Couldn’t check this folder." : "Couldn’t repatch this mod.");
        if (r.cancelled || r.interrupted) result.append(" Check Activity before starting again.");
        else if (r.needs_check) result.append(" Check the folder again before saving.");
        if (previous || (reviewed && selected.folderToken)) {
          const blocked = document.createElement("div");
          blocked.className = "repatch-blocked";
          blocked.setAttribute("role", "status");
          blocked.textContent = result.textContent;
          result.replaceChildren(blocked);
          if (!previous) {
            result.append(reviewed);
            result.style.display = "flex";
          }
        } else result.setAttribute("role", "status");
        if (batch && !r.cancelled && window.AtelierJobs?.repairDiagnostics) result.append(window.AtelierJobs.repairDiagnostics(r));
        if (r.locked) {
          document.getElementById("repatch-lockrow").style.display = "block";
          if (!selected.hidden) document.getElementById("repatch-unlock").focus();
        }
        showChanges(result, "Game compatibility check", window.AtelierJobs?.compatibilityLines(r) || []);
        showChanges(result, "Review skipped changes", r.skipped || []);
        offerMissingLinks(result, r.manifest?.unlinked_textures);
        showPreviousCheck(result, previous, project);
        return;
      }
      if (batch) {
        if (r.batch || r.fixed !== undefined) {
          resetFolderChoice();
          if (r.batch) showFolderCopies(result, r, project);
          else showFolderFix(result, r);
        } else {
          // A job followed after a reload has no original folder or selection.
          const hasRepairs = (r.copyable ?? r.fixable) > 0;
          const offered = r.packages.filter(eligibleRepair);
          const unique = new Set(offered.map(row => row.id));
          const complete = unique.size === offered.length && offered.length === (r.copyable ?? offered.length) &&
            offered.filter(row => row.ready === true && !row.copy_only).length === r.fixable;
          selected.folderToken = !existing && hasRepairs && complete ? r.folder_token : null;
          if (!selected.folderToken) {
            resetFolderChoice({reason: existing ? "Check the original folder again before saving."
              : hasRepairs ? "Selection unavailable. Check the folder again." : "No verified repairs to save."});
          }
          selected.copiesOnly = !!selected.folderToken && !r.fixable;
          if (!r.fixable) replaceFolder.checked = false;
          showFolderCheck(result, r);
          if (existing && hasRepairs) {
            result.append(document.createElement("br"), "Check the original folder again before saving these repairs.");
          }
          if (!existing) selected.lastCheck = {checked: r.checked, fixable: r.fixable, packages: r.packages};
        }
        const summary = document.createElement("div");
        result.style.display = "flex";
        summary.className = "repatch-summary";
        summary.setAttribute("role", "status");
        summary.append(...result.childNodes);
        result.append(summary);
        const details = document.createElement("div");
        details.className = "repatch-reviewed";
        folderRows(details, r, project);
        result.append(details);
        if (window.AtelierJobs?.repairDiagnostics) result.append(window.AtelierJobs.repairDiagnostics(r));
        showChanges(result, "Game compatibility check", window.AtelierJobs?.compatibilityLines(r) || []);
        if (window.AtelierJobs?.compatibilityWarning(r)) result.dataset.state = "warning";
        if (!r.batch && r.fixed === undefined && !selected.hidden && project === window.atelierProject?.()) {
          revealReceipt(details);
        }
        const clean = fixing && !existing && !selected.hidden && result.dataset.state === 'success' &&
          (r.batch?.saved > 0 || r.fixed > 0) &&
          !r.batch?.review && !r.batch?.user_skipped && !r.batch?.vfx_skipped && !r.batch?.not_selected &&
          !r.packages?.some(pkg => pkg.skipped || pkg.fixed === false || pkg.issues?.length);
        if (clean && window.AtelierNorthContinuity?.mode() === 'full') result.classList.add('north-repair-complete');
        return;
      }
      const jobId = selected.jobId;
      const m = r.manifest || {};
      const links = m.texture_links || [];
      result.dataset.state = m.skipped || window.AtelierJobs?.compatibilityWarning(r) ? "warning" : "success";
      result.setAttribute("role", "status");
      const title = document.createElement("strong");
      title.textContent = (r.replacement ? "Replaced " : "Repatched ") + r.mod;
      const counts = document.createElement("span");
      counts.className = "muted";
      counts.textContent = [
        ...(m.materials || !links.length ? [(m.materials || 0) + " materials"] : []),
        ...(m.textures || !links.length ? [(m.textures || 0) + " textures"] : []),
        ...(links.length ? [links.length + (links.length === 1 ? " texture link restored" : " texture links restored")] : []),
        (m.skipped || 0) + " skipped",
        ...(m.ported_anim_nodes ? [m.ported_anim_nodes + " physics nodes repaired"] : []),
        ...(m.skipped_existing_chains ? [m.skipped_existing_chains + " existing physics chains kept"] : []),
        ...(m.patched_hidden_material_lods ? [m.patched_hidden_material_lods + " LOD visibility masks written"] : []),
        ...(m.restored_pak_entries ? [m.restored_pak_entries + " PAK file names restored"] : []),
        ...(m.repaired_material_layouts ? [m.repaired_material_layouts + " material layouts repaired"] : []),
        ...(m.recovered_materials ? [m.recovered_materials + " recovered from older layouts"] : []),
        ...(stage ? [(m.staged_project || 0) + " staged to project"] : []),
      ].join(" · ");
      const open = revealLink(r.replacement ? "Show replaced mod" : "Open export folder",
        r.replacement && jobId ? {job_id:jobId, artifact:"replacement"} : {select:r.replacement?.path || r.pak || ""}, project);
      open.id = "repatch-open";
      result.replaceChildren(title, document.createElement("br"), counts, document.createElement("br"), open);
      if (r.replacement?.backup) {
        result.append(document.createElement("br"), revealLink("Show backup", jobId ? {job_id:jobId, artifact:"backup"} : {select:r.replacement.backup}, project));
        if (r.replacement.source && selected.path !== r.replacement.source) {
          selected.path = r.replacement.source;
          document.getElementById("repatch-file").textContent = selected.path;
          window.AtelierModRepair?.select(selected.path);
        }
        // Members of the same ZIP share a snapshot. Other archives retain their own tokens.
        if (r.replacement.selection) {
          for (const entry of selected.packages) {
            if (entry.replace_token === replacementToken) Object.assign(entry, r.replacement.selection);
          }
        }
        resetReplacement();
      }
      showChanges(result, "Review restored texture links", links.map(link =>
        `${link.material} · ${link.slot}\n${link.before} → ${link.after}`));
      if (r.compatibility) {
        const compatibility = document.createElement("span");
        compatibility.className = "muted";
        compatibility.textContent = r.compatibility.message;
        result.append(compatibility);
        showChanges(result, "Game compatibility check", window.AtelierJobs?.compatibilityLines(r) || []);
      }
      showChanges(result, "Review skipped changes", r.skipped || []);
      offerMissingLinks(result, m.unlinked_textures);
    } catch (error) {
      if (review === selected) {
        if (fixing) resetFolderChoice({reason: "Result unknown. Check Activity, then check the folder again."});
        else if (previous) selected.folderReason = "Check the folder again before saving copies or replacing mods.";
        result.dataset.state = "error";
        const failure = document.createElement("div");
        failure.setAttribute("role", "status");
        failure.textContent = fixing ? "Couldn’t confirm the result. Check Activity before trying again."
          : batch ? "Couldn’t check this folder." : "Couldn’t repatch this mod.";
        result.replaceChildren(failure);
        if (error?.message) {
          const details = document.createElement("details");
          const summary = document.createElement("summary");
          summary.textContent = "Error details";
          details.append(summary, error.message);
          result.append(details);
        }
        showPreviousCheck(result, previous, project);
      }
    } finally {
      if (review === selected) {
        selected.update = null;
        pick.disabled = pickFolder.disabled = packageSelect.disabled = options.disabled = selected.busy = false;
        selected.checkingFolder = false;
        updateBatch();
        btn.disabled = !selected.path;
        replace.disabled = !chosenPackage()?.can_replace;
        if (!batch && !selected.hidden) result.scrollIntoView({block: "nearest"});
        else if (!selected.hidden && hadFocus && (document.activeElement === document.body || document.activeElement === folderAction)) {
          (fixFolder.classList.contains("primary") ? fixFolder : batchButton).focus({preventScroll: true});
        }
      }
    }
  }

  function revealLink(label, input, project) {
    const link = document.createElement("a");
    link.href = "#";
    link.textContent = label;
    link.addEventListener("click", async event => {
      event.preventDefault();
      try {
        const result = await api("/api/open_export_folder", {project, method:"POST", body:JSON.stringify(input)});
        if (!result.ok) throw Error(result.error || "Could not open the file manager.");
      } catch (error) { toast(error.message, "warning"); }
    });
    return link;
  }

  window.openRepatcher = openRepatcher;
})();
