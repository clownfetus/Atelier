// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import {createViewportPreparation, presentationClock} from '../gui/viewport-preparation.js';

const clock = presentationClock(225);
assert.equal(clock(800),0);
assert.ok(clock(1300) < .08, 'a slow first draw cannot consume the separation');
assert.ok(clock(1316) > .14);
for (let i = 1320; i < 1540; i+= 10) clock(i);
assert.equal(clock(1540),1);

let compiles = 0, ready = false;
let warm = 0;
const program = {program:{}, destroy(){this.program = undefined;}, isReady:()=>ready, getUniforms:()=>warm++, getAttributes:()=>warm++};
const renderer = {
  extensions:{has:()=>true}, info:{programs:[]}, domElement:new EventTarget(),
  compile(){ compiles++; renderer.info.programs = [program]; },
};
const setup = createViewportPreparation(renderer, {}, {});
const mesh = {visible:true, material:{version:0}, geometry:{}};
function prepare(){
  setup.observe(mesh);
  return setup.ready();
}
assert.equal(prepare(), false);
assert.equal(prepare(), false);
assert.equal(compiles, 1);
ready = true;
assert.equal(prepare(), true);
assert.equal(prepare(), true);
assert.equal(compiles, 1);
assert.equal(warm,2);
mesh.material.version++;
setup.reset();
ready = false;
assert.equal(prepare(), false);
assert.equal(compiles, 2);
program.program = undefined;
assert.equal(prepare(), true);
setup.reset();
mesh.material = [{version:3}, {version:7}];
assert.equal(prepare(), true);
assert.equal(compiles, 3);
assert.equal(prepare(), true);
assert.equal(compiles, 3);
const map = {isTexture:true, version:1, image:{}};
const uploads = [];
renderer.initTexture = texture => uploads.push(texture);
mesh.material = {version:0, transparent:true, side:2, map, alphaMap:map};
assert.equal(prepare(), true);
mesh.material.version += 2;
setup.finish();
assert.equal(prepare(), true);
assert.equal(compiles, 4);
assert.deepEqual(uploads, [map]);
map.version++;
mesh.material.version++;
assert.equal(prepare(), true);
assert.equal(compiles, 5);
assert.deepEqual(uploads, [map,map]);
setup.finish();
const fallback = createViewportPreparation({extensions:{has:()=>false}}, {}, {});
fallback.observe(mesh);
assert.equal(fallback.ready(), true);
console.log('PASS cold shader preparation, reuse, map change, disposal, reset and fallback');

// Model Three's releaseProgram contract. A shared program leaves the cache
// only when the last owning material is disposed, before destroy() is called.
const frames = new Map();
let frameId = 0;
globalThis.requestAnimationFrame = callback => {frames.set(++frameId, callback); return frameId;};
globalThis.cancelAnimationFrame = id => frames.delete(id);
function tick() {
  const callbacks = [...frames.values()];
  frames.clear();
  for (const callback of callbacks) callback();
}
const canvas = new EventTarget();
let lost = false;
const gl = {isContextLost:()=>lost};
const live = [];
const parallel = createViewportPreparation({
  extensions: {has:()=>true}, domElement:canvas, getContext:()=>gl,
  info: {programs:live}, compile(){},
}, {}, {});
function linking(owners = 1) {
  const link = {
    program:{}, usedTimes:owners, checks:0, reflections:0, deletes:0, linked:false,
    isReady() {
      assert.ok(this.program && !lost, 'only valid handles can be polled');
      this.checks++;
      return this.linked;
    },
    getUniforms(){assert.ok(this.linked); this.reflections++;}, getAttributes(){assert.ok(this.linked);},
    destroy(){this.deletes++; this.program = undefined;},
    release(){
      if (!--this.usedTimes) {
        live.splice(live.indexOf(this), 1);
        this.destroy();
      }
    },
  };
  live.push(link);
  return link;
}
const draw = () => {
  parallel.observe({visible:true, material:{version:0}});
  return parallel.ready();
};
const original = linking(2);
assert.equal(draw(), false);
assert.equal(draw(), false, 'a second compile can reuse an unfinished link');
original.release();
assert.equal(frames.size, 0, 'a shared program is still owned by Three');
parallel.reset();
original.release();
parallel.reset();
assert.equal(original.deletes, 0, 'closing during a parallel link must defer final deletion');
assert.equal(live.length, 0, 'a cancelled program leaves the renderer cache immediately');
assert.equal(frames.size, 1);
const replacement = linking();
replacement.linked = true;
assert.equal(draw(), true, 'a new model does not wait for cancelled links');
replacement.release();
assert.equal(replacement.deletes, 1, 'ready programs release immediately');
tick();
assert.equal(original.deletes, 0);
original.linked = true;
tick();
assert.equal(original.deletes, 1, 'release once, even if the viewport stays closed');
assert.equal(original.reflections, 1);
assert.equal(frames.size, 0);

// The upload budget can end a frame before the first KHR query.
const uploading = linking();
parallel.observe({visible:true, material:{version:1, map}});
function slowFrame(run) {
  let time = 0;
  const now = Object.getOwnPropertyDescriptor(performance, 'now');
  Object.defineProperty(performance, 'now', {configurable:true, value:() => time += 6});
  try { return run(); }
  finally {
    if (now) Object.defineProperty(performance, 'now', now);
    else delete performance.now;
  }
}
assert.equal(slowFrame(parallel.ready), false);
assert.equal(uploading.checks, 0);
parallel.reset();
uploading.release();
assert.equal(uploading.deletes, 0);
uploading.linked = true;
tick();
assert.equal(uploading.deletes, 1);
assert.equal(uploading.reflections, 1, 'unqueried shaders are released by Three on first reflection');

// A cancelled slow shader cannot take the entire budget on every frame.
const slow = linking(), fast = linking();
assert.equal(draw(), false);
slow.release();
fast.release();
fast.linked = true;
slowFrame(tick);
assert.equal(fast.checks, 1, 'each retirement frame respects the work budget');
slowFrame(tick);
assert.equal(fast.deletes, 1);
assert.equal(slow.deletes, 0);
slow.linked = true;
tick();
assert.equal(slow.deletes, 1);
assert.equal(frames.size, 0);

const transient = linking();
assert.equal(draw(), false);
transient.release();
const check = transient.isReady;
transient.isReady = () => { throw new Error('readiness diagnostic'); };
assert.throws(tick, /readiness diagnostic/);
transient.isReady = check;
transient.linked = true;
tick();
assert.equal(transient.deletes, 1, 'a failed readiness check still owns its unfinished link');

for (const step of ['getUniforms', 'destroy']) {
  const broken = linking(), next = linking();
  const invoke = broken[step];
  broken[step] = function () {
    invoke.call(this);
    throw new Error('shader diagnostic');
  };
  assert.equal(draw(), false);
  broken.release();
  next.release();
  broken.linked = next.linked = true;
  assert.throws(tick, /shader diagnostic/);
  assert.equal(broken.deletes, 1, 'destruction runs even if reflection throws');
  assert.equal(frames.size, 1, 'a diagnostic cannot orphan later retirements');
  tick();
  assert.equal(next.deletes, 1);
  assert.equal(frames.size, 0);
}

const front = linking(), back = linking();
assert.equal(draw(), false);
front.release();
back.release();
assert.equal(parallel.ready(), true, 'retired programs cannot block a partial scene change');
assert.equal(frames.size, 1, 'both sides share a single retirement frame');
const late = [...frames.values()][0];
lost = true;
canvas.dispatchEvent(new Event('webglcontextlost'));
assert.equal(frames.size, 0);
lost = false;
parallel.reset();
late();
tick();
assert.equal(front.checks + back.checks, 2, 'no polls on old handles after context recovery');
assert.equal(front.deletes + back.deletes, 0, 'lost handles never reach the restored context');
delete globalThis.requestAnimationFrame;
delete globalThis.cancelAnimationFrame;
console.log('PASS parallel program disposal, shared ownership, model switches and context loss');
