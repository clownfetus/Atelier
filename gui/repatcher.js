// Repatcher modal controller (extracted from gui/app.js).
(() => {
  'use strict';

  let review = null;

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

  function openRepatcher() {
    review = {path: "", busy: false, packages: []};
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
    if (window.lucide) lucide.createIcons();
  }

  function showRepatchSkips(container, skipped = []) {
    if (!skipped.length) return;
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Review skipped changes";
    const list = document.createElement("ul");
    for (const problem of skipped) {
      const item = document.createElement("li");
      item.textContent = problem;
      list.append(item);
    }
    details.append(summary, list);
    container.append(details);
  }

  function closeRepatcher() {
    review = null;
    document.getElementById("repatch-overlay")?.classList.remove("active");
  }

  function updateCookedOptions() {
    document.getElementById("repatch-kawaii-settings").hidden = !document.getElementById("repatch-kawaii").checked;
    document.getElementById("repatch-visibility-masks").hidden =
      document.getElementById("repatch-visibility").value !== "masks";
  }

  function cookedOptions() {
    const kawaii = document.getElementById("repatch-kawaii").checked;
    const visibility = document.getElementById("repatch-visibility").value;
    const options = { kawaii, visibility };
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
    pick.disabled = pickFolder.disabled = run.disabled = selected.busy = true;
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
        run.disabled = !selected.path;
      }
    }
  }

  document.getElementById("repatch-pick")?.addEventListener("click", () => chooseRepatchSource(false));
  document.getElementById("repatch-pick-folder")?.addEventListener("click", () => chooseRepatchSource(true));
  document.getElementById("repatch-package")?.addEventListener("change", () => {
    resetReplacement();
    document.getElementById("repatch-lockrow").style.display = "none";
    document.getElementById("repatch-unlock").value = "";
    document.getElementById("repatch-result").style.display = "none";
  });

  document.getElementById("repatch-run")?.addEventListener("click", async () => {
    const selected = review;
    if (!selected?.path || selected.busy) return;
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
    result.style.display = "block";
    let cooked;
    try {
      cooked = cookedOptions();
    } catch (error) {
      result.dataset.state = "error";
      result.textContent = error.message;
      return;
    }
    btn.disabled = pick.disabled = pickFolder.disabled = packageSelect.disabled =
      options.disabled = replace.disabled = selected.busy = true;
    result.dataset.state = "busy";
    result.textContent = "Repatching…";
    const stage = document.getElementById("repatch-stage").checked;
    try {
      let jobId;
      const r = await (window.AtelierJobs?.run || api)("/api/repatch", {
        project, ...(window.AtelierJobs ? {onUpdate:job => { jobId = job.id; }} : {}),
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: selected.path, unlock: document.getElementById("repatch-unlock").value,
                               package_id: packageSelect.value || null, stage_as_project: stage, cooked_repair: cooked,
                               ...(replaceOriginal ? {replace_original: true, replace_token: replacementToken} : {}) }),
      });
      if (r.ok && stage && project === window.atelierProject?.()) renderGrid();
      if (review !== selected) return;
      if (!r.ok) {
        result.dataset.state = "error";
        result.textContent = r.error || "Couldn’t repatch this mod.";
        if (r.locked) {
          document.getElementById("repatch-lockrow").style.display = "block";
          document.getElementById("repatch-unlock").focus();
        }
        showRepatchSkips(result, r.skipped);
        return;
      }
      const m = r.manifest || {};
      result.dataset.state = m.skipped ? "warning" : "success";
      const title = document.createElement("strong");
      title.textContent = (r.replacement ? "Replaced " : "Repatched ") + r.mod;
      const counts = document.createElement("span");
      counts.className = "muted";
      counts.textContent = [
        (m.materials || 0) + " materials",
        (m.textures || 0) + " textures",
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
      showRepatchSkips(result, r.skipped);
      toast(title.textContent, m.skipped ? "warning" : "success", 5000);
    } catch (_) {
      if (review === selected) {
        result.dataset.state = "error";
        result.textContent = "Couldn’t repatch this mod.";
      }
    } finally {
      if (review === selected) {
        btn.disabled = pick.disabled = pickFolder.disabled = packageSelect.disabled = options.disabled = selected.busy = false;
        replace.disabled = !chosenPackage()?.can_replace;
      }
    }
  });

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
