// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createComparisonTextures, createCompressedTextureLoader} from '../gui/showcase-texture.js';

function pending() {
  let resolve;
  const promise = new Promise(complete => { resolve = complete; });
  return {promise, resolve};
}

function mockTexture() {
  return {disposed: 0, dispose() { this.disposed++; }};
}

test('uses PNG for unsupported GPUs without asking for KTX2', async () => {
  const renderer = {extensions: {has: () => false}};
  const compressed = createCompressedTextureLoader(renderer, () => assert.fail('KTX2 requested'));
  assert.equal(compressed, null);
  const png = mockTexture();
  const session = createComparisonTextures(() => png, compressed);
  await session.load('map', texture => assert.equal(texture, png));
  session.close();
  assert.equal(png.disposed, 1);
});

test('compressed texture replaces the shared PNG when it arrives late', async () => {
  const first = pending(), next = pending();
  const png = mockTexture(), compressed = mockTexture();
  let pngRequests = 0, compressedRequests = 0;
  const session = createComparisonTextures(
    () => { pngRequests++; first.resolve(); return png; },
    () => { compressedRequests++; return next.promise; },
    0,
  );
  const outputs = [[], []];
  await Promise.all(outputs.map(seen => session.load('map', texture => seen.push(texture))));
  await first.promise;
  assert.deepEqual([pngRequests, compressedRequests], [1, 1]);
  assert.equal(png.disposed, 0);
  next.resolve(compressed);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(outputs, [[png, compressed], [png, compressed]]);
  assert.equal(png.disposed, 1);
  session.close();
  assert.equal(compressed.disposed, 1);
});

test('uses ready compressed maps before requesting PNG and disposes them on close', async () => {
  const compressed = mockTexture();
  const session = createComparisonTextures(
    () => assert.fail('PNG requested'),
    () => compressed,
  );
  await session.load('map', texture => assert.equal(texture, compressed));
  session.close();
  assert.equal(compressed.disposed, 1);
});

test('closing disposes a stale compressed result and drops queued requests', async () => {
  const next = pending(), started = pending();
  let requests = 0;
  const session = createComparisonTextures(
    () => assert.fail('requested stale PNG'),
    () => { if (++requests === 2) started.resolve(); return next.promise; },
  );
  const loads = ['first', 'second', 'queued'].map(path => session.load(path, () => assert.fail('bound stale texture')));
  await started.promise;
  session.close();
  await Promise.all(loads);
  const late = mockTexture();
  next.resolve(late);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(requests, 2);
  assert.equal(late.disposed, 2);
});
