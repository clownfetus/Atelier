// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Lobby rim shells carry effect data in vertex colours. Rendering the raw
// mesh as an opaque surface covers the textured model underneath.
export function isRimShell(name) {
  return /(?:^|_)rim(?:light)?(?:_|$)/i.test(name || '');
}

// A cold driver can take several refreshes to submit the first frame.
// Charge long gaps as a single step so the next visible pose cannot jump
// across the whole gesture. Real work, input and reduced motion never wait.
export function presentationClock(duration) {
  let previous, elapsed = 0;
  return (now = performance.now()) => {
    if (previous !== undefined) {
      const delta = Math.max(0, now - previous);
      elapsed += delta > 34 ? 1000/60 : delta;
    }
    previous = now;
    return Math.min(1, elapsed / duration);
  };
}

// Three evicts a program from its cache before calling destroy() for the last
// owner. On ANGLE a parallel link can still be in flight at that point. Let
// materials and textures go immediately, retaining only the unfinished link.
function protectLinks(renderer) {
  let watching = new WeakMap(), frame = null;
  const retired = [];
  function lost() {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    retired.length = 0;
    watching = new WeakMap();
  }
  renderer.domElement.addEventListener('webglcontextlost', lost);
  // The viewport's own render loop stops on close.
  function schedule() {
    if (!retired.length || frame !== null) return;
    const id = requestAnimationFrame(() => { if (frame === id) drain(); });
    frame = id;
  }
  function poll(program) {
    if (!program.program) return;
    let linked = false;
    try { linked = program.isReady(); }
    finally { if (!linked) retired.push(program); }
    if (!linked) return;
    // Three releases both shader objects on first reflection.
    try { program.getUniforms(); }
    finally { program.destroy(); }
  }
  function drain() {
    frame = null;
    if (renderer.getContext().isContextLost()) return lost();
    const start = performance.now();
    // Poll each link at most once per frame. Rotate unfinished links so an
    // expensive batch cannot starve later releases.
    try {
      for (let n = retired.length; n > 0; n--) {
        poll(retired.shift());
        if (performance.now() - start >= 5) break;
      }
    } finally { schedule(); }
  }
  function restore(program) {
    program.destroy = watching.get(program);
    watching.delete(program);
  }
  function retire() {
    if (!watching.has(this)) return;
    restore(this);
    if (!this.program || renderer.getContext().isContextLost()) return;
    retired.push(this);
    schedule();
  }
  function watch(program) {
    if (watching.has(program)) return;
    watching.set(program, program.destroy);
    program.destroy = retire;
  }
  return {watch, restore, active:program => watching.has(program)};
}

// Ask Three to link the display variants as a batch before their first draw.
// Reading uniforms immediately after each link serialises shader compilation on
// WebView2. Poll completion on the viewer's own frames, with no async callback
// retaining a discarded scene or a material that has since been disposed.
export function createViewportPreparation(renderer, scene, camera) {
  const parallel = renderer.extensions?.has('KHR_parallel_shader_compile');
  const links = parallel && protectLinks(renderer);
  let seen = new WeakMap(), queried = new WeakSet(), changed = false, pending = [];
  let uploaded = new WeakMap(), uploading = false;
  const maps = new Set(), twoPass = new Set();
  function observe(mesh, shown = mesh.material) {
    if (!parallel || !mesh.visible) return;
    const materials = Array.isArray(shown) ? shown : [shown];
    for (const material of materials) {
      if (!material || material.visible === false) continue;
      // Three switches sides on transparent DoubleSide materials during both
      // compile and draw. Record their final versions once the pass returns.
      if (material.transparent && material.side === 2 && !material.forceSinglePass) twoPass.add(material);
      const fresh = seen.get(material) !== material.version;
      if (fresh || uploading) {
        for (const value of Object.values(material)) {
          if (value?.isTexture && value.image && value.version && !value.isRenderTargetTexture &&
              uploaded.get(value) !== value.version) maps.add(value);
        }
      }
      if (fresh) {
        seen.set(material, material.version);
        changed = true;
      }
    }
  }
  function ready() {
    if (changed) {
      changed = false;
      renderer.compile(scene, camera);
      // The pinned Three renderer exposes the same non-blocking readiness
      // check used by compileAsync. Include both sides of two-pass materials.
      pending = renderer.info.programs.filter(p => p.program && p.isReady && !queried.has(p));
      for (const program of pending) links.watch(program);
    }
    // Upload maps before issuing the first draw. Alternating a draw and a
    // fresh image upload synchronises ANGLE with the previous shader. Rebuild
    // the remaining set from live materials next frame so a switch drops it.
    const start = performance.now();
    uploading = false;
    for (const map of maps) {
      if (performance.now() - start >= 5) { uploading = true; break; }
      renderer.initTexture(map);
      uploaded.set(map, map.version);
    }
    maps.clear();
    if (uploading) return false;
    if (!pending.length) return true;
    // Query locations before issuing any draw for the batch. Even a linked
    // program's first query otherwise waits on the previous draw on ANGLE.
    pending = pending.filter(program => {
      if (!program.program || !links.active(program)) return false;
      if (!program.isReady()) return true;
      links.restore(program);
      program.getUniforms();
      program.getAttributes();
      queried.add(program);
      return false;
    });
    return !pending.length;
  }
  function finish() {
    for (const material of twoPass) seen.set(material, material.version);
    twoPass.clear();
  }
  function reset() {
    twoPass.clear();
    maps.clear();
    uploaded = new WeakMap();
    uploading = false;
    seen = new WeakMap();
    queried = new WeakSet();
    changed = false;
    pending = [];
  }
  return {observe, ready, finish, reset};
}
