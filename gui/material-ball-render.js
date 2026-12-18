// One deliberately lazy, short-lived renderer. Displays existing texture maps only.
import * as THREE from 'three';
import { RoomEnvironment } from './vendor/three/jsm/environments/RoomEnvironment.js';

const SIZE = 192;
let rig, expire;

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

function studio() {
  if (rig) return rig;
  const render = new THREE.WebGLRenderer({alpha:true, antialias:true, preserveDrawingBuffer:true});
  try {
    render.setSize(SIZE, SIZE, false);
    render.setClearColor(0, 0);
    render.outputColorSpace = THREE.SRGBColorSpace;
    render.toneMapping = THREE.NeutralToneMapping;
    const scene = new THREE.Scene();
    const room = new RoomEnvironment();
    const pmrem = new THREE.PMREMGenerator(render);
    let lighting;
    try {
      lighting = pmrem.fromScene(room, .04);
    } finally {
      room.dispose();
      pmrem.dispose();
    }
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
    return rig = {render, lighting, scene, camera, ball};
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

export async function paint(spec, get, guard) {
  const bitmaps = {};
  const maps = {};
  let material;
  try {
    const results = await Promise.allSettled(Object.entries(spec.maps).map(async ([role, url]) => {
      bitmaps[role] = await imageFor(url, get);
    }));
    guard();
    const failed = results.find(result => result.status === 'rejected');
    if (failed) throw failed.reason;
    const {render, scene, camera, ball} = studio();
    for (const [role, bitmap] of Object.entries(bitmaps)) maps[role] = texture(bitmap, role);
    const {tint, roughness, metallic, normalStrength} = spec.options;
    material = new THREE.MeshStandardMaterial({color:new THREE.Color().setRGB(...tint),
      map:maps.basecolour, normalMap:maps.normal, normalScale:new THREE.Vector2(normalStrength, normalStrength),
      roughnessMap:maps.orm, metalnessMap:maps.orm, aoMap:maps.orm, roughness, metalness:metallic});
    ball.material = material;
    render.render(scene, camera);
    if (render.getContext().isContextLost()) { dispose(); throw new Error('Material preview lost its graphics context.'); }
    const src = render.domElement.toDataURL('image/webp', .88);
    if (!src.startsWith('data:image/')) throw new Error('Material raster unavailable.');
    return src;
  } finally {
    material?.dispose();
    for (const value of Object.values(maps)) value.dispose();
    for (const bitmap of Object.values(bitmaps)) bitmap.close();
    clearTimeout(expire);
    if (rig) expire = setTimeout(dispose, 15_000);
  }
}

window.addEventListener('pagehide', dispose);
