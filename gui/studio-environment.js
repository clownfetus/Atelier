// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Both preview renderers use the same fixed Three room. Bake the PMREM once
// with scripts/bake_studio_environment.py instead of compiling the complete
// cube filter on the first click. Never share a GPU texture between contexts.
import * as THREE from 'three';
import { RoomEnvironment } from './vendor/three/jsm/environments/RoomEnvironment.js';

let pending;
const width = 768, height = 1024, size = width * height;

async function readRoom() {
  if (THREE.REVISION !== '185' || !window.DecompressionStream) return null;
  const response = await fetch(new URL('./studio-room-r185.bin', import.meta.url));
  if (!response.ok) return null;
  const stream = response.body.pipeThrough(new DecompressionStream('gzip'));
  const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  if (bytes.length !== size * 3) return null;
  // The neutral room has identical R, G and B and only zero or unit alpha.
  // Reassemble the original linear half floats without colour conversion.
  const pixels = new Uint16Array(size * 4);
  for (let i = 0, j = 0; i < size; i++, j += 4) {
    pixels[j] = pixels[j+1] = pixels[j+2] = bytes[i] | (bytes[size+i] << 8);
    pixels[j+3] = bytes[size*2+i] << 8;
  }
  return pixels;
}

export function studioRoom() {
  return pending ??= readRoom().catch(() => null);
}

export function studioEnvironment(renderer, pixels) {
  if (pixels) {
    const texture = new THREE.DataTexture(pixels, width, height, THREE.RGBAFormat, THREE.HalfFloatType);
    texture.minFilter = texture.magFilter = THREE.LinearFilter;
    texture.mapping = THREE.CubeUVReflectionMapping;
    texture.colorSpace = THREE.LinearSRGBColorSpace;
    texture.needsUpdate = true;
    return {texture, dispose:() => texture.dispose()};
  }
  const room = new RoomEnvironment(), pmrem = new THREE.PMREMGenerator(renderer);
  try { return pmrem.fromScene(room, .04); }
  finally { room.dispose(); pmrem.dispose(); }
}
