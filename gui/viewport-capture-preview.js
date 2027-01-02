// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { reviewMotionAllowed } from './viewport-review-motion.js';

// A view-only proof. Neither the framing guide nor preview timing is an output layer.
export function createCaptureProof({paint, identity}) {
  const button = document.getElementById('viewport-crop-preview');
  const menu = document.getElementById('viewport-capture-menu');
  const dialog = document.createElement('dialog');
  dialog.id = 'viewport-capture-proof';
  dialog.setAttribute('aria-labelledby','viewport-capture-proof-title');
  dialog.innerHTML = '<div class="vp-capture-proof-body"><h2 id="viewport-capture-proof-title">Capture framing</h2>' +
    '<p>Poster and Share card · 1400 × 1520 px</p><label>Framing <select aria-label="Capture framing">' +
    '<option value="fit">Fit to output</option><option value="use">Use this framing</option></select></label>' +
    '<div class="vp-proof-image"><canvas aria-label="Square model framing with poster footer"></canvas><span class="vp-proof-safe" aria-hidden="true"></span></div>' +
    '<p class="vp-proof-line">Dashed line: 8% inset on the square image. Guide only; never saved in the image.</p>' +
    '<p class="vp-proof-status" role="status"></p><div class="vp-proof-actions"><button type="button" class="btn vp-proof-close">Cancel</button>' +
    '<button type="button" class="btn primary vp-proof-accept">Use for posters</button></div></div>';
  document.body.append(dialog);
  const select = dialog.querySelector('select'), canvas = dialog.querySelector('canvas');
  const accept = dialog.querySelector('.vp-proof-accept'), status = dialog.querySelector('.vp-proof-status');
  let selection = null, generation = null, proof = null, request = 0;
  const currentMode = () => selection?.generation === identity() ? selection.mode : 'fit';

  async function preview() {
    proof = null; accept.disabled = true; canvas.hidden = true;
    const ticket=++request, mode=select.value;
    status.textContent = 'Preparing framing preview…';
    try {
      if (identity() !== generation) throw Error('The active model changed. Open Capture framing again.');
      const image = await paint(mode);
      if (ticket!==request || !dialog.open || identity()!==generation) return;
      canvas.width = image.width; canvas.height = image.height;
      canvas.getContext('2d').drawImage(image, 0, 0);
      canvas.hidden = false; proof = {generation, mode}; accept.disabled = false;
      status.textContent = mode === 'fit' ? 'The model is fitted inside the square output.' :
        'The current camera distance and aim are kept in the square output.';
    } catch (error) { if (ticket===request && dialog.open) status.textContent = error.message; }
  }
  function close() {
    if (!dialog.open) return;
    ++request; dialog.close(); proof = null; canvas.width = canvas.height = 0;
    if (document.getElementById('viewport-overlay').classList.contains('active'))
      (menu.open ? button : menu.querySelector('summary'))?.focus({preventScroll:true});
  }
  button?.addEventListener('click', () => {
    generation = identity(); select.value = currentMode();
    // The rail shares width with the stage. Keep the camera aspect and
    // the triggering control stable while the framing dialog is open.
    dialog.showModal(); preview();

    select.focus({preventScroll:true});
  });
  select.onchange = preview;
  accept.onclick = () => {
    if (!proof || proof.generation !== identity()) return;
    selection = proof; close();
  };
  dialog.querySelector('.vp-proof-close').onclick = close;
  dialog.addEventListener('cancel', event => {event.preventDefault();close();});
  return {mode:currentMode, clear:() => {selection = null;close();}};
}

export const ANGLE_BEAT_MS = 1050;
function angle(camera) {
  const position = new THREE.Vector3().fromArray(camera.position), target = new THREE.Vector3().fromArray(camera.target);
  const up = new THREE.Vector3().fromArray(camera.up);
  const distance = position.distanceTo(target);
  if (distance < 1e-6 || !up.lengthSq()) throw Error('This saved angle has no usable camera direction.');
  const rotation = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().lookAt(position, target, up));
  return {camera,target,distance,rotation};
}
export function createAngleBeat(left, right) {
  const a = angle(left), b = angle(right);
  const rotation = new THREE.Quaternion(), vector = new THREE.Vector3(), target = new THREE.Vector3();
  return fraction => {
    if (fraction <= 0) return left;
    if (fraction >= 1) return right;
    const t = fraction*fraction*(3-2*fraction);
    rotation.slerpQuaternions(a.rotation, b.rotation, t);
    target.lerpVectors(a.target,b.target,t);
    const distance = THREE.MathUtils.lerp(a.distance,b.distance,t);
    return {
      position:vector.set(0,0,distance).applyQuaternion(rotation).add(target).toArray(),
      target:target.toArray(), up:vector.set(0,1,0).applyQuaternion(rotation).toArray(),
      zoom:THREE.MathUtils.lerp(left.zoom,right.zoom,t),
      aspect:THREE.MathUtils.lerp(left.aspect,right.aspect,t),
    };
  };
}

// Only the manual preview owns scheduled frames. The real turntable and saved cameras are never changed.
export function playAngleBeat({left,right,valid,paint,done,failed}) {
  const sample = createAngleBeat(left,right);
  let frame = 0, active = true, start = null, last = -Infinity;
  function stop() { active = false; cancelAnimationFrame(frame); frame = 0; }
  function step(now) {
    if (!active || !valid()) { stop(); return; }
    const moving = reviewMotionAllowed(3);
    start ??= now;
    const t = moving ? Math.min(1,(now-start)/ANGLE_BEAT_MS) : 1;
    if (t === 1 || now-last >= 1000/24) {
      try { paint(sample(t)); }
      catch (error) { stop(); failed(error); return; }
      last=now;
    }
    if (t === 1) { stop(); done(); return; }
    frame = requestAnimationFrame(step);
  }
  frame = requestAnimationFrame(step);
  return stop;
}
