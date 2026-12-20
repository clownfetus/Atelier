// One deliberately lazy, short-lived renderer. Displays existing texture maps only.
import * as THREE from 'three';
import { studioEnvironment, studioRoom } from './studio-environment.js';

const SIZE = 192;
const DEFAULT_YAW = .22;
let rig, expire, activeSessions = 0;

function scheduleExpiry() {
  clearTimeout(expire);
  if (rig && activeSessions === 0) expire = setTimeout(dispose, 15_000);
}

function dispose() {
  clearTimeout(expire);
  if (!rig) return;
  const {ball, render, lighting} = rig;
  rig = null;
  ball.geometry.dispose();
  lighting.dispose();
  render.dispose();
  render.forceContextLoss();
}

function studio(pixels) {
  if (rig) return rig;
  const render = new THREE.WebGLRenderer({alpha:true, antialias:true, preserveDrawingBuffer:false});
  try {
    render.setSize(SIZE, SIZE, false);
    render.setClearColor(0, 0);
    render.outputColorSpace = THREE.SRGBColorSpace;
    render.toneMapping = THREE.NeutralToneMapping;
    const scene = new THREE.Scene();
    const lighting = studioEnvironment(render, pixels);
    scene.environment = lighting.texture;
    scene.environmentIntensity = .68;
    const key = new THREE.DirectionalLight(0xffffff, 2.1);
    key.position.set(-2.6, 3.1, 3.8);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0xffffff, 1.1);
    fill.position.set(2.7, .2, -2.1);
    scene.add(fill);
    const camera = new THREE.OrthographicCamera(-1.11, 1.11, 1.11, -1.11, .1, 20);
    camera.position.set(0, 0, 4);
    const ball = new THREE.Mesh(new THREE.SphereGeometry(.97, 40, 32), null);
    ball.rotation.y = .22;
    scene.add(ball);
    return rig = {render, lighting, scene, camera, ball, key};
  } catch (error) {
    render.dispose();
    render.forceContextLoss();
    throw error;
  }
}

async function imageFor(url, get) {
  const parsed = new URL(url, location.href);
  if (parsed.origin !== location.origin || !['/api/texture_png', '/api/material_custom_texture/preview'].includes(parsed.pathname)) {
    throw new Error('Unrecognised material map URL.');
  }
  const response = await get(parsed.pathname + parsed.search);
  if (!response.ok || !/^image\/png\b/i.test(response.headers.get('content-type') || '')) {
    throw new Error('Material map unavailable.');
  }
  const blob = await response.blob();
  if (blob.size > 2 * 1024 * 1024) throw new Error('Material map exceeds preview budget.');
  const bitmap = await createImageBitmap(blob, {imageOrientation:'flipY', colorSpaceConversion:'none', premultiplyAlpha:'none'});
  if (bitmap.width > 256 || bitmap.height > 256) {
    bitmap.close();
    throw new Error('Material map exceeds preview dimensions.');
  }
  return bitmap;
}

function texture(image, role) {
  let value;
  if (role === 'normal') {
    // Match the production viewport's BC5 handling: read RG and let Three reconstruct Z.
    const canvas = document.createElement('canvas');
    canvas.width = image.width;
    canvas.height = image.height;
    const context = canvas.getContext('2d', {willReadFrequently:true});
    context.drawImage(image, 0, 0);
    const rgba = context.getImageData(0, 0, canvas.width, canvas.height).data;
    const rg = new Uint8Array(canvas.width * canvas.height * 2);
    for (let i=0, j=0; i<rgba.length; i+=4, j+=2) { rg[j] = rgba[i]; rg[j+1] = rgba[i+1]; }
    value = new THREE.DataTexture(rg, canvas.width, canvas.height, THREE.RGFormat);
  } else value = new THREE.Texture(image);
  value.colorSpace = role === 'basecolour' ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  value.flipY = false;
  value.generateMipmaps = true;
  value.minFilter = THREE.LinearMipmapLinearFilter;
  value.magFilter = THREE.LinearFilter;
  value.needsUpdate = true;
  return value;
}

const key = name => String(name).toLowerCase().replace(/[^a-z0-9]/g, '');
const bound = (value, fallback, limit = 1) =>
  Number.isFinite(value) ? Math.max(0, Math.min(limit, value)) : fallback;

// Draw only on state changes; the same uploaded maps serve the draft and saved still.
export async function prepare(spec, get, guard) {
  const bitmaps = {}, maps = {};
  let material, closed = false, counted = false;
  const release = () => {
    if (closed) return;
    closed = true;
    if (counted) {
      counted = false;
      activeSessions = Math.max(0, activeSessions - 1);
      scheduleExpiry();
    }
    material?.dispose();
    for (const value of Object.values(maps)) value.dispose();
    for (const bitmap of Object.values(bitmaps)) bitmap.close();
  };
  try {
    const room = studioRoom();
    const results = await Promise.allSettled(Object.entries(spec.maps).map(async ([role, url]) => {
      bitmaps[role] = await imageFor(url, get);
    }));
    const pixels = await room;
    guard();
    const failed = results.find(result => result.status === 'rejected');
    if (failed) throw failed.reason;
    for (const [role, bitmap] of Object.entries(bitmaps)) maps[role] = texture(bitmap, role);
    material = new THREE.MeshStandardMaterial({map:maps.basecolour, normalMap:maps.normal,
      roughnessMap:maps.orm, metalnessMap:maps.orm, aoMap:maps.orm});
    activeSessions++;
    counted = true;
    clearTimeout(expire);
    const {render, scene, camera, ball, key:keyLight} = studio(pixels);
    if (render.extensions.has('KHR_parallel_shader_compile')) {
      // Only the synchronous submission needs the shared sphere. Another
      // draft may replace it while this shader program is linking.
      let linked;
      ball.material = material;
      try { linked = render.compileAsync(scene, camera); }
      finally { ball.material = null; }
      await linked;
      guard();
    }
    function renderFrame(draft, size, view) {
      guard();
      if (closed) throw new Error('Material preview closed.');
      const {tint, roughness, metallic, normalStrength} = spec.options;
      const colors = Object.fromEntries((draft?.colors || []).map(row => [key(row.name), row.rgba]));
      const scalars = Object.fromEntries((draft?.scalars || []).map(row => [key(row.name), row.value]));
      const rgb = colors.basecolortint || colors.basetint || tint;
      material.color.setRGB(...tint.map((base, index) => bound(rgb[index], base, 8)));
      material.normalScale.setScalar(bound(scalars.normalintensity, normalStrength, 2));
      material.roughness = bound(scalars.roughness, roughness);
      material.metalness = bound(scalars.metallic ?? scalars.metailic, metallic);
      if (render.domElement.width !== size) render.setSize(size, size, false);
      const yaw = Number.isFinite(view?.yaw) ? view.yaw : DEFAULT_YAW;
      const pitch = Number.isFinite(view?.pitch) ? view.pitch : 0;
      const sweep = bound(view?.light, 0);
      try {
        // Preview-local: no change to the room lighting, mesh or material params.
        if (sweep) keyLight.position.set(-2.6 + 5.2*sweep, 3.1 - .8*sweep, 3.8);
        ball.rotation.set(pitch, yaw, 0);
        ball.material = material;
        render.render(scene, camera);
        if (render.getContext().isContextLost()) { dispose(); throw new Error('Material preview lost its graphics context.'); }
        return render.domElement;
      } finally {
        keyLight.position.set(-2.6,3.1,3.8);
        ball.rotation.set(0, DEFAULT_YAW, 0);
        ball.material = null;
        scheduleExpiry();
      }
    }
    return {
      draw(canvas, draft, view) {
        const source = renderFrame(draft, canvas.width, view);
        const context = canvas.getContext('2d', {alpha:true});
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.drawImage(source, 0, 0);
      },
      standalone(renderSize = SIZE) {
        const size = Math.max(SIZE, renderSize);
        const source = renderFrame(null, size);
        let target = source;
        if (size !== SIZE) {
          target = document.createElement('canvas');
          target.width = target.height = SIZE;
          target.getContext('2d', {alpha:true}).drawImage(source, 0, 0, SIZE, SIZE);
        }
        const src = target.toDataURL('image/webp', .88);
        if (!src.startsWith('data:image/')) throw new Error('Material raster unavailable.');
        return src;
      },
      dispose:release,
    };
  } catch (error) {
    release();
    throw error;
  }
}

export async function paint(spec, get, guard) {
  const prepared = await prepare(spec, get, guard);
  try { return prepared.standalone(); }
  finally { prepared.dispose(); }
}

window.addEventListener('pagehide', dispose);
