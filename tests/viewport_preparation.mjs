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
const program = {program:{}, isReady:()=>ready, getUniforms:()=>warm++, getAttributes:()=>warm++};
const renderer = {
  extensions:{has:()=>true}, info:{programs:[]},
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
