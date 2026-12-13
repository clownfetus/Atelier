// Repatcher modal controller (extracted from gui/app.js).
(() => {
  'use strict';

  let review = null;
  const extraLinks = document.getElementById("repatch-extra-links");
  const relink = document.getElementById("repatch-relink");
  const batchButton = document.getElementById("repatch-batch");
  const fixFolder = document.getElementById("repatch-fix-folder");

  function updateBatch() {
    batchButton.disabled = review.busy;
    fixFolder.disabled = review.busy || !review.folderToken;
    document.getElementById("repatch-batch-hint").textContent = review.folder
      ? "Check this folder and its subfolders for moved textures. Fix mods replaces verified mods after backing them up."
      : "Check the installed mods folder for moved textures. Fix mods replaces verified mods after backing them up.";
  }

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

  function showProgress() {
    _repatchOverlay.classList.add("active");
    document.getElementById("repatch-close").focus({preventScroll: true});
    document.getElementById("repatch-result").scrollIntoView({block: "nearest"});
  }

  function openRepatcher(options) {
    const project = window.atelierProject?.();
    const job = options?.job || window.AtelierJobs?.current?.("repatch", project);
    // Hiding the window leaves the existing polling loop, controls and review intact.
    // A folder check may even finish while hidden, with a review ready for Fix mods.
    if (review?.project === project && (review?.update || review?.hidden) &&
        (!job || !review.jobId || review.jobId === job.id)) {
      review.hidden = false;
      review.fromActivity = !!options?.job;
      if (job) review.update?.(job);
      showProgress();
      return;
    }
    review = {path: "", busy: false, packages: [], project, fromActivity: !!options?.job};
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
    document.getElementById("repatch-overlay").classList.add("active");
    document.querySelector(".repatch-body").scrollTop = 0;
    if (window.lucide) lucide.createIcons();
    if (job) {
      // A page reload can leave a live job without a local form. Follow its ID only.
      runRepatch(job.label !== "Repatch mod", job.label === "Fix checked mods", job);
      showProgress();
    } else if (options?.repairFolder === true) {
      batchButton.focus();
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

  function closeRepatcher() {
    _repatchOverlay.classList.remove("active");
    if (review?.fromActivity) document.getElementById("job-activity")?.focus();
    if (review?.update) review.hidden = true;
    else review = null;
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
  _repatchOverlay?.addEventListener("click", event => {
    if (event.target === _repatchOverlay) closeRepatcher();
  });
  _repatchOverlay?.addEventListener("keydown", event => {
    if (event.defaultPrevented || event.key !== "Escape") return;
    if (CSS.supports("selector(select:open)") && _repatchOverlay.querySelector("select:open")) return;
    event.preventDefault();
    event.stopPropagation();
    closeRepatcher();
  });

  async function chooseRepatchSource(folder) {
    const selected = review;
    if (!selected || selected.busy) return;
    const pick = document.getElementById("repatch-pick");
    const pickFolder = document.getElementById("repatch-pick-folder");
    const run = document.getElementById("repatch-run");
    pick.disabled = pickFolder.disabled = run.disabled = batchButton.disabled = fixFolder.disabled = selected.busy = true;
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
      selected.folderToken = null;
      if (r.unreadable_archives?.length) {
        toast("Some archives couldn’t be opened. Repair all in folder lists them for review.", "warning");
      }
      clearLinks();
      document.getElementById("repatch-file").textContent = r.path;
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
    resetReplacement();
    document.getElementById("repatch-lockrow").style.display = "none";
    document.getElementById("repatch-unlock").value = "";
    document.getElementById("repatch-result").style.display = "none";
  });

  function showFolderCheck(result, response) {
    const {checked, fixable, packages} = response;
    result.dataset.state = packages.some(row => row.issues?.length) ? "warning" : "success";
    const title = document.createElement("strong");
    title.textContent = `${checked} checked · ${fixable} ready to fix`;
    result.replaceChildren(title, document.createElement("br"), "No mods were replaced.");
    showChanges(result, "Ready to fix", packages.filter(row => row.ready).map(row =>
      Number.isInteger(row.link_count)
        ? `${row.name} · ${row.link_count} texture ${row.link_count === 1 ? "link" : "links"}`
        : row.name));
    showChanges(result, "Needs review", packages.filter(row => row.issues?.length)
      .map(row => [row.name, ...row.issues].join("\n")));
    showChanges(result, "Skipped mods", packages.filter(row => row.skipped)
      .map(row => `${row.name}: ${row.skipped}`));
    showChanges(result, "No moved texture links found", packages
      .filter(row => !row.ready && !row.link_count && !row.skipped && !row.issues?.length)
      .map(row => row.name));
  }

  function showFolderFix(result, response, project) {
    const {fixed, packages} = response;
    result.dataset.state = packages.some(row => !row.fixed) ? "warning" : "success";
    const title = document.createElement("strong");
    title.textContent = fixed + (fixed === 1 ? " mod replaced" : " mods replaced");
    result.replaceChildren(title);
    for (const row of packages.filter(row => row.fixed && row.backup)) {
      result.append(document.createElement("br"), revealLink("Show backup for " + row.name,
        {select: row.backup}, project));
    }
    showChanges(result, "Not replaced", packages.filter(row => !row.fixed)
      .map(row => `${row.name}: ${row.issue}`));
  }

  batchButton.addEventListener("click", () => runRepatch(true));
  fixFolder.addEventListener("click", () => runRepatch(true, true));
  document.getElementById("repatch-run")?.addEventListener("click", () => runRepatch(false));

  function repatchProgress(result, batch, fixing) {
    const line = document.createElement("div");
    line.className = "repatch-progress-line";
    const spinner = document.createElement("span");
    spinner.className = "spinner";
    spinner.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.textContent = !batch ? "Repatching…" : fixing ? "Fixing checked mods…" : "Checking mods for moved textures…";
    line.append(spinner, label);
    result.replaceChildren(line);
    let bar;
    return job => {
      const total = Number(job.total);
      const position = Number(job.current);
      const saving = job.can_cancel === false;
      const counted = !saving && Number.isFinite(total) && total > 1 && Number.isFinite(position);
      if (counted) {
        if (!bar) {
          bar = document.createElement("progress");
          bar.setAttribute("aria-label", !batch ? "Assets processed" : fixing ? "Mod packages fixed" : "Mod packages checked");
          spinner.remove();
        }
        // The worker reports the current item, not a completed count.
        bar.max = total;
        bar.value = Math.max(0, Math.min(total, position - 1));
        if (!bar.isConnected) result.append(bar);
        label.textContent = position < 1 ? job.stage : `${batch ? "Mod" : "Asset"} ${position} of ${total} · ${job.stage}`;
      } else {
        // A single package or the final verification/save has no useful partial count.
        bar?.remove();
        bar = null;
        if (!spinner.isConnected) line.prepend(spinner);
        if (job.stage) label.textContent = job.stage;
      }
    };
  }

  async function runRepatch(batch, fixing = false, existing = null) {
    const selected = review;
    if (!selected || selected.busy) return;
    if (!existing && ((!batch && !selected.path) || (fixing && !selected.folderToken))) return;
    if (batch && !fixing) selected.folderToken = null;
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
    (batch ? batchButton.parentElement : btn).after(result);
    result.style.display = "block";
    let cooked;
    try {
      if (!batch && !existing) cooked = cookedOptions();
    } catch (error) {
      result.dataset.state = "error";
      result.textContent = error.message;
      return;
    }
    btn.disabled = batchButton.disabled = fixFolder.disabled = pick.disabled = pickFolder.disabled = packageSelect.disabled =
      options.disabled = replace.disabled = selected.busy = true;
    result.dataset.state = "busy";
    const progress = repatchProgress(result, batch, fixing);
    if (batch) document.querySelector(".repatch-body").scrollTop = 0;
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
        const payload = batch ? {folder_repair: true, folder_action: fixing ? "fix" : "check",
          ...(fixing ? {folder_token: selected.folderToken} : {}),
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
      if (!r.ok) {
        if (r.needs_check) selected.folderToken = null;
        result.dataset.state = r.cancelled ? "warning" : "error";
        result.textContent = r.error || (batch ? "Couldn’t check this folder." : "Couldn’t repatch this mod.");
        if (r.locked) {
          document.getElementById("repatch-lockrow").style.display = "block";
          if (!selected.hidden) document.getElementById("repatch-unlock").focus();
        }
        showChanges(result, "Review skipped changes", r.skipped || []);
        offerMissingLinks(result, r.manifest?.unlinked_textures);
        return;
      }
      if (r.fixed !== undefined) {
        selected.folderToken = null;
        showFolderFix(result, r, project);
        return;
      }
      if (r.batch) {
        // A reconnected folder job may have requested separate copies through the API.
        const {checked, saved, review: warnings} = r.batch;
        result.dataset.state = warnings ? "warning" : "success";
        result.replaceChildren(checked + " checked · " + saved + " saved · " + warnings + " to review",
          document.createElement("br"), revealLink("Show report and copies", {select: r.report}, project));
        return;
      }
      if (r.fixable !== undefined) {
        // Snapshots deliberately omit inputs. Never bind an unknown folder to the installed one.
        selected.folderToken = !existing && r.fixable > 0 ? r.folder_token : null;
        showFolderCheck(result, r);
        if (existing && r.fixable > 0) {
          result.append(document.createElement("br"), "Check the original folder again before fixing these mods.");
        }
        return;
      }
      const jobId = selected.jobId;
      const m = r.manifest || {};
      const links = m.texture_links || [];
      result.dataset.state = m.skipped ? "warning" : "success";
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
      showChanges(result, "Review skipped changes", r.skipped || []);
      offerMissingLinks(result, m.unlinked_textures);
      if (!selected.hidden) toast(title.textContent, m.skipped ? "warning" : "success", 5000);
    } catch (_) {
      if (review === selected) {
        result.dataset.state = "error";
        result.textContent = batch ? "Couldn’t check this folder." : "Couldn’t repatch this mod.";
      }
    } finally {
      if (review === selected) {
        selected.update = null;
        pick.disabled = pickFolder.disabled = packageSelect.disabled = options.disabled = selected.busy = false;
        updateBatch();
        btn.disabled = !selected.path;
        replace.disabled = !chosenPackage()?.can_replace;
        if (!batch && !selected.hidden) result.scrollIntoView({block: "nearest"});
        else if (!selected.hidden && hadFocus && (document.activeElement === document.body || document.activeElement === folderAction)) {
          (fixFolder.disabled ? batchButton : fixFolder).focus({preventScroll: true});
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
