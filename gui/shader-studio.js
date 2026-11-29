// Shader Studio read-only viewer (extracted from gui/app.js).
(() => {
  'use strict';

  const _sh = { page: 0, total: 0, cur: null, session: 0, listRevision: 0, poll: null };
  const _FREQ_CLASS = { 0: "vtx", 3: "pix", 5: "cmp" };
  let _shQTimer = null;

  function _shEl(id) { return document.getElementById(id); }

  const buildTitle = _shEl("shader-build-title")?.textContent || "";

  async function openShaderStudio() {
    const overlay = _shEl("shader-overlay");
    if (overlay.classList.contains("active")) return;
    const session = ++_sh.session;
    overlay.classList.add("active");
    lucide.createIcons({ nodes: [overlay] });
    await refreshShaderStatus(session);
  }

  function closeShaderStudio() {
    ++_sh.session;
    ++_sh.listRevision;
    clearTimeout(_sh.poll);
    clearTimeout(_shQTimer);
    _shEl("shader-overlay").classList.remove("active");
    _shEl("shader-build").style.display = "none";
    _shEl("shader-browser").style.display = "none";
    clearShaderSelection();
  }

  function showShaderBuildProgress(build) {
    _shEl("shader-build-btn").style.display = "none";
    _shEl("shader-build-err").style.display = "none";
    _shEl("shader-build-prog").style.display = "block";
    _shEl("shader-bar-fill").style.setProperty("--progress", Math.max(0, Math.min(100, build.pct || 0)) / 100);
    _shEl("shader-build-msg").textContent =
      (build.phase || "Working…") + (build.count ? `  (${build.count.toLocaleString()} shaders)` : "");
  }

  function pollShaderBuild(session) {
    _sh.poll = setTimeout(() => refreshShaderStatus(session, true), 1200);
  }

  async function refreshShaderStatus(session, watching = false) {
    let st;
    try { st = await api("/api/shaders/status"); }
    catch (e) {
      if (session !== _sh.session) return;
      if (watching) pollShaderBuild(session);
      else toast("Shader status failed: " + e.message, "warning");
      return;
    }
    if (session !== _sh.session) return;
    const build = st.build || {};
    if (st.ok && st.tools_ok && st.db_ready && !build.running && !build.error) {
      if (watching && build.done) toast("Shader index built", "success");
      showShaderBrowser(st.libraries || []);
      return;
    }

    _shEl("shader-browser").style.display = "none";
    _shEl("shader-build").style.display = "flex";
    _shEl("shader-build-title").textContent = buildTitle;
    _shEl("shader-build-err").style.display = "none";
    _shEl("shader-build-prog").style.display = "none";
    _shEl("shader-build-btn").style.display = "";
    if (!st.ok || !st.tools_ok) {
      _shEl("shader-build-title").textContent = "Shader tools not found.";
      _shEl("shader-build-btn").style.display = "none";
      _shEl("shader-build-err").style.display = "flex";
      _shEl("shader-build-err").textContent = st.error || "Expected retoc + dxc under Tools/shaders.";
    } else if (build.running) {
      showShaderBuildProgress(build);
      pollShaderBuild(session);
    } else if (build.error) {
      _shBuildError(build.error);
    }
  }

  async function startShaderBuild() {
    const session = _sh.session;
    showShaderBuildProgress({phase: "Starting…"});
    try {
      const result = await api("/api/shaders/build", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: "{}",
      });
      if (session !== _sh.session) return;
      if (!result.ok) throw new Error(result.error || "Couldn’t start the build.");
      pollShaderBuild(session);
    } catch (e) {
      if (session === _sh.session) _shBuildError(e.message);
    }
  }

  function _shBuildError(msg) {
    _shEl("shader-build-prog").style.display = "none";
    _shEl("shader-build-btn").style.display = "";
    _shEl("shader-build-err").style.display = "flex";
    _shEl("shader-build-err").textContent = "Build failed: " + msg;
  }

  function showShaderBrowser(libs) {
    _shEl("shader-build").style.display = "none";
    _shEl("shader-browser").style.display = "flex";
    const sel = _shEl("shader-lib");
    sel.innerHTML = libs.map(l =>
      `<option value="${l.name}">${l.short} — ${l.total.toLocaleString()} shaders</option>`).join("");
    const totalAll = libs.reduce((a, l) => a + l.total, 0);
    _shEl("shader-subtitle").textContent = `${totalAll.toLocaleString()} shaders indexed`;
    _sh.page = 0;
    loadShaderList();
  }

  function clearShaderSelection() {
    _sh.cur = null;
    _shEl("shader-detail-empty").style.display = "";
    _shEl("shader-detail-content").style.display = "none";
  }

  function prepareShaderList() {
    clearShaderSelection();
    _shEl("shader-prev").disabled = _shEl("shader-next").disabled = true;
    _shEl("shader-list").innerHTML = `<div class="shader-loading"><div class="spinner"></div></div>`;
    return ++_sh.listRevision;
  }

  async function loadShaderList() {
    clearTimeout(_shQTimer);
    const revision = prepareShaderList();
    const lib = _shEl("shader-lib").value;
    const freq = _shEl("shader-freq").value;
    const q = _shEl("shader-q").value.trim();
    const list = _shEl("shader-list");
    const page = _sh.page;
    let res;
    try {
      res = await api(`/api/shaders/list?lib=${encodeURIComponent(lib)}&freq=${freq}` +
                      `&q=${encodeURIComponent(q)}&page=${page}&page_size=200`);
    } catch (e) {
      res = {ok: false, error: e.message};
    }
    if (revision !== _sh.listRevision) return;
    if (!res.ok) {
      const error = document.createElement("div");
      error.className = "muted";
      error.style.padding = "16px";
      error.textContent = res.error || "Couldn’t load the shader list.";
      list.replaceChildren(error);
      _shEl("shader-prev").disabled = page === 0;
      return;
    }
    _sh.total = res.total;
    if (!res.rows.length) { list.innerHTML = `<div class="muted" style="padding:16px">No shaders match.</div>`; }
    else {
      list.innerHTML = res.rows.map(r => {
        const fc = _FREQ_CLASS[r.freq] || "oth";
        return `<div class="shader-row" data-lib="${r.lib}" data-idx="${r.idx}">
          <span class="sh-badge ${fc}">${r.freq_name}</span>
          <span class="sh-idx">#${r.idx}</span>
          <span class="sh-hash">${r.hash.slice(0, 16)}</span>
          <span class="sh-size">${(r.size / 1024).toFixed(1)}K</span>
        </div>`;
      }).join("");
      list.querySelectorAll(".shader-row").forEach(el =>
        el.addEventListener("click", () => selectShader(el)));
    }
    const start = _sh.total ? _sh.page * 200 + 1 : 0;
    const end = Math.min(_sh.total, (_sh.page + 1) * 200);
    _shEl("shader-count").textContent = `${_sh.total.toLocaleString()} match`;
    _shEl("shader-page").textContent = _sh.total ? `${start.toLocaleString()}–${end.toLocaleString()}` : "0";
    _shEl("shader-prev").disabled = _sh.page === 0;
    _shEl("shader-next").disabled = (_sh.page + 1) * 200 >= _sh.total;
  }

  function renderHighlightedDxil(pre, text) {
    if (!text) { pre.textContent = ""; return; }
    const lines = text.split(/\r?\n/);
    if (lines.length > 4000) { pre.textContent = text; return; }
    const kwRe = /\b(define|declare|call|ret|br|switch|store|load|fadd|fmul|fsub|fdiv|add|sub|mul|and|or|xor|shl|lshr|ashr|bitcast|extractvalue|insertvalue|getelementptr|icmp|fcmp|select|phi|alloca|trunc|zext|sext|fptosi|fptoui|sitofp|uitofp|dx\.op\.[A-Za-z0-9_.]+)\b/g;
    const tokenise = code => {
      const escaped = _esc(code);
      return escaped
        .replace(kwRe, '<span class="dxil-kw">$1</span>')
        .replace(/([%@!][A-Za-z0-9_.$]+)/g, '<span class="dxil-reg">$1</span>')
        .replace(/\b(0x[0-9a-fA-F]+|-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)\b/g, '<span class="dxil-num">$1</span>');
    };
    pre.innerHTML = lines.map((line, i) => {
      const semi = line.indexOf(';');
      const code = semi >= 0 ? line.slice(0, semi) : line;
      const cmt = semi >= 0 ? `<span class="dxil-cmt">${_esc(line.slice(semi))}</span>` : '';
      return `<span class="dxil-line"><span class="dxil-ln">${i + 1}</span><span class="dxil-code">${tokenise(code)}${cmt}</span></span>`;
    }).join('\n');
  }

  async function selectShader(el) {
    document.querySelectorAll(".shader-row.sel").forEach(r => r.classList.remove("sel"));
    el.classList.add("sel");
    const shader = { lib: el.dataset.lib, idx: el.dataset.idx, raw: "" };
    _sh.cur = shader;
    _shEl("shader-detail-empty").style.display = "none";
    _shEl("shader-detail-content").style.display = "block";
    _shEl("shader-meta").innerHTML = `<div class="shader-loading"><div class="spinner"></div><span>Extracting & disassembling…</span></div>`;
    _shEl("shader-disasm").textContent = "";
    let res;
    try { res = await api(`/api/shaders/disasm?lib=${encodeURIComponent(shader.lib)}&idx=${shader.idx}`); }
    catch (e) { res = {ok: false, error: e.message}; }
    if (_sh.cur !== shader) return;
    if (!res.ok) {
      const error = document.createElement("div");
      error.className = "warning";
      error.textContent = res.error || "Couldn’t disassemble the shader.";
      _shEl("shader-meta").replaceChildren(error);
      return;
    }
    const m = res.meta || {};
    shader.raw = res.disasm || "";
    _shEl("shader-meta").innerHTML =
      `<div class="sh-meta-row">
         <b>${_esc(m.stage || "Shader")}</b>
         ${m.entry ? `<span class="sh-chip">entry <code>${_esc(m.entry)}</code></span>` : ""}
         <span class="sh-chip">${(m.dxbc_size || 0).toLocaleString()} B</span>
         <button type="button" class="btn btn-small sh-copy-btn" id="shader-copy-dxil"><i data-lucide="copy" size="12"></i> Copy DXIL</button>
       </div>`;
    const copyBtn = _shEl("shader-copy-dxil");
    copyBtn?.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(shader.raw);
        toast("DXIL copied to clipboard", "success", 2200);
      } catch (_) {
        toast("Could not copy DXIL", "warning", 2500);
      }
    });
    lucide.createIcons({ nodes: [_shEl("shader-meta")] });
    renderHighlightedDxil(_shEl("shader-disasm"), shader.raw);
    renderShaderProps(res.properties || {});
    _shSelectTab("props");
  }

  function _shSelectTab(tab) {
    document.querySelectorAll(".sh-tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
    _shEl("shader-props").style.display = tab === "props" ? "block" : "none";
    _shEl("shader-disasm").style.display = tab === "raw" ? "block" : "none";
  }

  function renderShaderProps(p) {
    const wrap = _shEl("shader-props");
    const res = p.resources || [];
    const cbufs = res.filter(r => r.type === "cbuffer");
    const other = res.filter(r => r.type !== "cbuffer");
    const sigRows = (arr) => arr.length
      ? arr.map(r => `<tr><td class="pk">${_esc(r.name)}</td><td class="pm">${_esc(r.format)}</td>
          <td class="pm">${_esc(r.mask || "")}</td><td class="pm">reg ${_esc(r.register)}</td></tr>`).join("")
      : `<tr><td colspan="4" class="pm">none</td></tr>`;

    let html = `<div class="sh-note"><i data-lucide="info" size="13"></i>
        These are the shader's live properties. Constant buffers are its parameter banks.</div>`;

    html += `<div class="sh-sec">
        <div class="sh-sec-h"><i data-lucide="box" size="13"></i> Constant buffers (params)
          <span class="pm">${cbufs.length}</span></div>
        <table class="sh-tbl">
          ${cbufs.length ? cbufs.map(r => `<tr>
            <td class="pk">${_esc(r.bind)}</td><td>${_esc(r.name)}</td>
            <td><input class="sh-pval" placeholder="read-only" disabled></td></tr>`).join("")
          : `<tr><td class="pm">none</td></tr>`}
        </table></div>`;

    html += `<div class="sh-sec">
        <div class="sh-sec-h"><i data-lucide="plug" size="13"></i> Textures &amp; samplers
          <span class="pm">${other.length}</span></div>
        <table class="sh-tbl">
          ${other.length ? other.map(r => `<tr>
            <td class="pk">${_esc(r.bind)}</td><td class="pm">${_esc(r.type)}</td>
            <td class="pm">${_esc(r.fmt || "")}</td><td>${_esc(r.name)}</td></tr>`).join("")
          : `<tr><td class="pm">none</td></tr>`}
        </table></div>`;

    html += `<div class="sh-sec">
        <div class="sh-sec-h"><i data-lucide="arrow-down-to-line" size="13"></i> Input signature
          <span class="pm">${(p.input || []).length}</span></div>
        <table class="sh-tbl">${sigRows(p.input || [])}</table></div>
      <div class="sh-sec">
        <div class="sh-sec-h"><i data-lucide="arrow-up-from-line" size="13"></i> Output signature
          <span class="pm">${(p.output || []).length}</span></div>
        <table class="sh-tbl">${sigRows(p.output || [])}</table></div>`;

    wrap.innerHTML = html;
    lucide.createIcons({ nodes: [wrap] });
  }

  _shEl("shader-build-btn")?.addEventListener("click", startShaderBuild);
  _shEl("shader-close")?.addEventListener("click", closeShaderStudio);
  const _shOverlay = _shEl("shader-overlay");
  _shOverlay?.addEventListener("click", event => {
    if (event.target === _shOverlay) closeShaderStudio();
  });
  _shOverlay?.addEventListener("keydown", event => {
    if (event.defaultPrevented || event.key !== "Escape") return;
    if (CSS.supports("selector(select:open)") && _shOverlay.querySelector("select:open")) return;
    event.preventDefault();
    event.stopPropagation();
    closeShaderStudio();
  });
  ["shader-lib", "shader-freq"].forEach(id =>
    _shEl(id)?.addEventListener("change", () => { _sh.page = 0; loadShaderList(); }));
  _shEl("shader-q")?.addEventListener("input", () => {
    prepareShaderList();
    clearTimeout(_shQTimer);
    _shQTimer = setTimeout(() => { _sh.page = 0; loadShaderList(); }, 250);
  });
  _shEl("shader-prev")?.addEventListener("click", () => { if (_sh.page > 0) { _sh.page--; loadShaderList(); } });
  _shEl("shader-next")?.addEventListener("click", () => {
    if ((_sh.page + 1) * 200 < _sh.total) { _sh.page++; loadShaderList(); }
  });
  document.querySelectorAll(".sh-tab").forEach(b =>
    b.addEventListener("click", () => _shSelectTab(b.dataset.tab)));

  window.openShaderStudio = openShaderStudio;
  window.closeShaderStudio = closeShaderStudio;
})();
