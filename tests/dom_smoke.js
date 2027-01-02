// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Phase 3 front-end checks. Run via tests/test_phase3.py, or directly:
//     node tests/dom_smoke.js
//
// gui/app.js is a classic script that expects a real DOM, so its render paths cannot be imported.
// This stubs just enough document/localStorage to load the file, then runs tests/dom_checks.js in
// THE SAME context so it can call the app's own functions — asserting what the editors actually
// produce rather than that a string appears in the source. The four Phase 3 UI features are
// covered: #11 region overlay + legend, #16 projects search, #17 colour notation, #18 multi-select.
// Throws on the first failure; prints one line and exits 0 when everything renders.
const fs = require("fs"), path = require("path"), vm = require("vm");
const ROOT = path.join(__dirname, "..");

const sandbox = {};
// Minimal DOM stub: enough to load app.js and drive the render functions.
const els = {};
function mkEl(id) {
  if (els[id]) return els[id];
  const el = {
    id, value: "", textContent: "", _html: "", dataset: {},
    style: { setProperty(name, value){ this[name] = String(value); }, getPropertyValue(name){ return this[name] || ""; } },
    children: [], parentNode: null,
    get parentElement(){ return this.parentNode; },
    get firstElementChild(){ return this.children[0] ?? null; },
    get nextElementSibling(){
      const siblings = this.parentNode?.children;
      return siblings?.[siblings.indexOf(this) + 1] ?? null;
    },
    attributes: {},
    setAttribute(name, value){ this.attributes[name] = String(value); },
    getAttribute(name){ return this.attributes[name] ?? null; },
    removeAttribute(name){ delete this.attributes[name]; },
    toggleAttribute(name, force = !(name in this.attributes)){
      if (force) this.setAttribute(name, ""); else this.removeAttribute(name);
      return !!force;
    },
    contains(){ return false; },
    classList: { add(){}, remove(){}, toggle(){}, contains(){return false;} },
    addEventListener(){}, removeEventListener(){},
    insertBefore(child, before){
      if (child === before) return child;
      if (before != null && before.parentNode !== this) throw new Error("Invalid reference node");
      child.remove();
      this.children.splice(before == null ? this.children.length : this.children.indexOf(before), 0, child);
      child.parentNode = this;
      return child;
    },
    appendChild(child){ return this.insertBefore(child, null); },
    append(...nodes){ for (const node of nodes) this.appendChild(node); },
    prepend(...nodes){ for (const node of nodes.reverse()) this.insertBefore(node, this.firstElementChild); },
    replaceChildren(...nodes){
      for (const child of this.children) child.parentNode = null;
      this.children.length = 0;
      for (const node of nodes) this.appendChild(node);
    },
    remove(){
      if (!this.parentNode) return;
      const siblings = this.parentNode.children;
      siblings.splice(siblings.indexOf(this), 1);
      this.parentNode = null;
    },
    querySelector(){ return mkEl(id + "-q"); },
    querySelectorAll(selector){
      return selector === ".sb-item" ? this.children.filter(c => c.className?.split(" ").includes("sb-item")) : [];
    },
    closest(){ return mkEl(id + "-c"); }, scrollIntoView(){}, focus(){}, select(){},
    insertAdjacentHTML(){}, getBoundingClientRect(){ return {top:0,left:0,width:0,height:0}; },
  };
  // innerHTML = "" must also drop appended children, like a real node does
  Object.defineProperty(el, "innerHTML",
    { get(){ return this._html; }, set(v){ this._html = v; this.replaceChildren(); } });
  return (els[id] = el);
}
mkEl("material-editor-workspace").append(mkEl("mat-stage"), mkEl("mat-dye-stage"), mkEl("mat-body"));
sandbox.document = {
  getElementById: mkEl,
  createElement: () => mkEl("created" + Math.random()),
  addEventListener(){}, querySelectorAll(){ return []; }, querySelector(){ return mkEl("q"); },
  body: mkEl("body"), documentElement: mkEl("html"),
};
// Browser classic scripts share the window and global namespace. Shared modules
// publish their registry on window; app.js uses the corresponding global name.
const beforeUnloadListeners = [];
const dispatchBeforeUnload = () => {
  const event = { defaultPrevented: false, preventDefault(){ this.defaultPrevented = true; } };
  beforeUnloadListeners.forEach(listener => listener(event));
  return event.defaultPrevented;
};
Object.assign(sandbox, { addEventListener(type, listener){ if (type === "beforeunload") beforeUnloadListeners.push(listener); }, dispatchEvent(){ return true; }, location: { href: "" }, matchMedia: () => ({matches:false, addEventListener(){}}) });
sandbox.window = sandbox;
sandbox.AbortController = AbortController;
sandbox.CustomEvent = class { constructor(type, init = {}) { this.type = type; this.detail = init.detail ?? null; } };
sandbox.localStorage = { _d:{}, getItem(k){return this._d[k] ?? null;}, setItem(k,v){this._d[k]=String(v);} };
sandbox.lucide = { createIcons(){} };
sandbox.EventSource = class { constructor(){} addEventListener(){} close(){} };
// app.js announces project changes with window.dispatchEvent(new CustomEvent(...)).
sandbox.CustomEvent = class { constructor(type, init){ this.type = type; this.detail = init?.detail; } };
sandbox.dispatchEvent = () => true;
sandbox.fetch = async () => ({ ok:false, json: async()=>({}), blob: async()=>({}) });
sandbox.URL = { createObjectURL: () => "blob:x", revokeObjectURL(){} };
sandbox.CSS = { escape: s => s };
sandbox.setInterval = () => 0;
sandbox.console = console;
sandbox.globalThis = sandbox;
sandbox.clearTimeout = clearTimeout; sandbox.setTimeout = setTimeout;
sandbox.requestAnimationFrame = callback => setTimeout(() => callback(Date.now()), 0);
sandbox.cancelAnimationFrame = clearTimeout;

vm.createContext(sandbox);
// Same shared-service order as index.html. Motion/SVG rendering is covered by the
// real-browser suite; this harness exercises the existing editor render assertions.
for (const filename of ["folder-icons.js", "library-pins.js", "thumbnails.js", "library-tools.js", "review-tables.js", "export-review.js", "job-tools.js", "costume-textures.js", "material-pair.js", "viewer-rail.js", "material-navigation.js", "app.js", "curve-graph.js", "curve-vfx-editors.js", "setup-settings.js", "context-menu-texopts.js"]) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, "gui", filename), "utf8"), sandbox, { filename: "gui/" + filename });
  if (filename === "app.js") {
    // Upgraded WebView2 can reload between these two parser-blocking scripts.
    if (dispatchBeforeUnload()) throw new Error("early reload was unexpectedly blocked");
  }
}
// No Web Crypto is provided in this VM. Virtual range requests should still
// load their exact visible paths with the unscoped legacy prefetch payload.
sandbox.ResizeObserverEntry = class {};
sandbox.ResizeObserver = class { disconnect(){} };
sandbox.AbortController = AbortController;
sandbox.URLSearchParams = URLSearchParams;
vm.runInContext(`{
  const calls = [];
  const thumbnails = AtelierThumbnails.create({
    project: 'Smoke',
    request(path, opts) {
      calls.push([path, JSON.parse(opts.body)]);
      return Promise.resolve({ok: true});
    },
  });
  for (const game_rel of ['Textures/Visible', 'Textures/Offscreen']) {
    thumbnails.attach({game_rel}, document.createElement('img'), document.createElement('div'));
  }
  thumbnails.start(false, ['Textures/Visible']);
  thumbnails.destroy();
  if (JSON.stringify(calls) !== '[["/api/prefetch_thumbs",{"game_rels":["Textures/Visible"]}]]') {
    throw new Error('No-Web-Crypto thumbnail legacy payload: ' + JSON.stringify(calls));
  }
}`, sandbox);
if (dispatchBeforeUnload()) throw new Error("clean editor state blocked reload after boot");
vm.runInContext('curveEditor = { savedChannels: {}, channels: {} }; _curveSaving.add(curveEditor);', sandbox);
if (!dispatchBeforeUnload()) throw new Error("an in-flight curve save must still block reload");
vm.runInContext('curveEditor = null; vfxEditor = {}; _vfxSaving.add(vfxEditor);', sandbox);
if (!dispatchBeforeUnload()) throw new Error("an in-flight VFX save must still block reload");
vm.runInContext('vfxEditor = null;', sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, "dom_checks.js"), "utf8"), sandbox, { filename: "tests/dom_checks.js" });
