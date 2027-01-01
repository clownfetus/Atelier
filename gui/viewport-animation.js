// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
const $ = id => document.getElementById(id);

const CATEGORY_ORDER = ['idle', 'lobby', 'emote', 'combat', 'other'];
const TITLE_POLL_DELAY = 1000;
const POSE_BLEND_SECONDS = .18;

function boneBindings(root, clip) {
  if (clip.blendMode !== THREE.NormalAnimationBlendMode || !(clip.duration > 0)) return null;
  const bindings = new Set(), channels = new Set();
  for (const track of clip.tracks) {
    let parsed;
    try { parsed = THREE.PropertyBinding.parseTrackName(track.name); }
    catch { return null; }
    if (parsed.objectName || parsed.objectIndex !== undefined || parsed.propertyIndex !== undefined) return null;
    const bone = THREE.PropertyBinding.findNode(root, parsed.nodeName);
    const quaternion = parsed.propertyName === 'quaternion';
    if (!bone?.isBone || (!quaternion && !['position','scale'].includes(parsed.propertyName)) ||
        track.ValueTypeName !== (quaternion ? 'quaternion' : 'vector') ||
        track.getValueSize() !== (quaternion ? 4 : 3)) return null;
    const key = bone.uuid + '.' + parsed.propertyName;
    if (channels.has(key)) return null;
    channels.add(key);
    // Three caches PropertyMixers by exact track name, not just resolved bone.
    bindings.add(key + ':' + track.name);
  }
  return bindings.size ? bindings : null;
}

function canBlendPose() {
  return typeof document !== 'undefined' && !document.hidden &&
    !globalThis.matchMedia?.('(prefers-reduced-motion: reduce), (forced-colors: active)')?.matches &&
    (globalThis.window?.AtelierMotionPolicy?.mode?.() || document.documentElement?.dataset.motionMode) === 'full';
}
const CATEGORY_LABELS = {
  idle: 'Standing idles',
  lobby: 'Lobby & MVP',
  emote: 'Emotes',
  combat: 'Combat & movement',
  other: 'Other poses',
};

const THOR_DRAPED_CAPES = new Set([
  '1039500', '1039501', '1039502', '1039503', '1039506', '1039509', '1039510', '1039800',
]);

function holdThorStandingCape(mesh, clip) {
  const skin = /^Characters\/1039\/(1039\d{3})\/Meshes\/SK_1039_\1(?:_Lobby|_LikeBP)?$/i.exec(mesh)?.[1];
  return THOR_DRAPED_CAPES.has(skin) &&
    /^Characters\/1039\/1039001\/Animations\/HeroDetails\/Lobby_Stand_Idle$/i.test(clip);
}

function hawkeyeSpareArrowRoots(root, mesh, clip) {
  const hidden = new Set();
  if (!/^Characters\/1021\/1021\d{3}\/Meshes\/SK_1021_1021\d{3}(?:_Lobby)?$/i.test(mesh) ||
      !/^Characters\/1021\/1021001\/Animations\/HeroDetails\/Lobby_Stand_Idle$/i.test(clip)) return hidden;
  for (const name of ['BlastArrow_Root', 'BlastArrow1_Root', 'BlastArrow12_Root', 'HypersonicArrow']) {
    const bone = root.getObjectByName(name);
    if (bone?.isBone && bone.parent?.name === 'BowOfCataclysm_Align') hidden.add(bone.uuid);
  }
  return hidden;
}

export function authoredMeshClip(data, root, mesh, clip) {
  if (data.version !== 2 || data.space !== 'atelier-gltf-local') throw Error('Rebuild this clip with the current animation decoder');
  const tracks = [];
  const hiddenArrows = data.duration > 0 ? hawkeyeSpareArrowRoots(root, mesh, clip) : new Set();
  const holdCape = holdThorStandingCape(mesh, clip);
  for (const track of data.tracks || []) {
    // The shared standing sequence folds these capes into a skewed point.
    // Let their bind drape follow the animated spine and shoulders.
    if (holdCape && /^Cope_/i.test(track.bone)) continue;
    const bone = root.getObjectByName(THREE.PropertyBinding.sanitizeNodeName(track.bone));
    if (!bone?.isBone) continue;
    const times = track.times;
    if (!Array.isArray(times) || times.length<2 || !times.every(Number.isFinite)) throw Error('Invalid animation times');
    for (const [field,property,width,Track] of [['positions','position',3,THREE.VectorKeyframeTrack],['rotations','quaternion',4,THREE.QuaternionKeyframeTrack],['scales','scale',3,THREE.VectorKeyframeTrack]]) {
      const values = track[field];
      if (!values || (field === 'scales' && hiddenArrows.has(bone.uuid))) continue;
      if (values.length !== times.length*width || !values.every(Number.isFinite)) throw Error('Invalid bone track');
      tracks.push(new Track(`${bone.uuid}.${property}`,times,values));
    }
  }
  if (!tracks.length) return null;
  // The spare ability arrows are packed into the body rig. Scale only their
  // roots in this idle so other poses and the quiver keep their own tracks.
  for (const uuid of hiddenArrows) {
    tracks.push(new THREE.VectorKeyframeTrack(`${uuid}.scale`, [0, data.duration], [0, 0, 0, 0, 0, 0]));
  }
  return new THREE.AnimationClip(data.name,data.duration,tracks);
}

export function createViewportAnimation(api) {
  let generation = 0, meshRel = '', loaded = '', loading = false, discovering = false, playing = false;
  let mixers = [], embedded = [], entries = [], standingAdjustments = [];
  let clipDuration = 0, currentTime = 0;
  let titlePoll = null, request = null, blend = null;
  let active = [];
  const poses = new Map();
  const verifiedIdles = new Map();
  const automaticIdles = new Map();

  function formatTime(t, total) {
    return `${t.toFixed(1)}s / ${total.toFixed(1)}s`;
  }

  function syncScrub() {
    const wrap = $('viewport-scrub-wrap');
    const scrub = $('viewport-scrub');
    const readout = $('viewport-scrub-time');
    if (!wrap || !scrub) return;
    const active = !loading && !discovering && mixers.length > 0 && clipDuration > 0;
    wrap.hidden = !active;
    if (!active) return;
    scrub.max = String(clipDuration);
    scrub.step = String(Math.max(0.005, +(clipDuration / 200).toFixed(4)));
    scrub.value = String(Math.min(clipDuration, Math.max(0, currentTime)));
    if (readout) readout.textContent = formatTime(currentTime, clipDuration);
  }

  function sync() {
    const button = $('viewport-play');
    button.disabled = loading || discovering || !entries.length;
    button.textContent = discovering ? 'Finding poses…' : loading ? 'Loading pose…' : playing ? 'Pause' : entries.length ? 'Play' : 'No poses';
    button.setAttribute('aria-pressed', String(playing));
    button.title = loading ? 'Decoding the selected pose or animation' : entries.length ? 'Choose a pose or animation, then play, pause or scrub frames' : 'No compatible animations were found for this mesh';
    const select = $('viewport-animation');
    // Keep the previous working pose available while another selection decodes.
    select.disabled = discovering || !entries.length || (loading && (!loaded || request?.applying));
    select.title = select.selectedOptions[0]?.title || '';
    syncScrub();
    api.changed?.();
  }

  function finishBlend() {
    if (!blend) return;
    const {actions} = blend;
    blend = null;
    for (const {mixer,oldAction,nextAction} of actions) {
      nextAction.setEffectiveWeight(1);
      oldAction.stop();
      mixer.uncacheAction(oldAction.getClip(), mixer.getRoot());
      mixer.update(0);
    }
  }
  function cancelRequest() {
    const pending = request;
    request = null; loading = false;
    pending?.controller.abort();
  }
  function restore() {
    finishBlend();
    for (const mixer of mixers) { mixer.stopAllAction(); mixer.uncacheRoot(mixer.getRoot()); }
    mixers = [];
    active = [];
    standingAdjustments = [];
    clipDuration = 0;
    currentTime = 0;
    for (const [node,pose] of poses) { node.position.copy(pose.position); node.quaternion.copy(pose.quaternion); node.scale.copy(pose.scale); }
    poses.clear(); playing = false;
  }

  function reset() {
    cancelTitlePoll();
    generation++; cancelRequest(); restore(); embedded = []; entries = []; meshRel = loaded = ''; loading = discovering = false;
    $('viewport-animation').replaceChildren(new Option('Rest pose','')); sync();
  }

  function remember(root) {
    root.traverse(node => { if (node.isBone && !poses.has(node)) poses.set(node,{position:node.position.clone(),quaternion:node.quaternion.clone(),scale:node.scale.clone()}); });
  }

  function register(gltf) {
    for (const clip of gltf.animations || []) if (/idle/i.test(clip.name)) embedded.push({root:gltf.scene,clip});
  }

  function seek(time) {
    finishBlend();
    if (!mixers.length || clipDuration <= 0) return;
    const clamped = Math.min(clipDuration, Math.max(0, Number(time) || 0));
    playing = false;
    currentTime = clamped;
    for (const mixer of mixers) mixer.setTime(clamped);
    for (const adjust of standingAdjustments) adjust();
    sync();
  }

  function startAction(mixer, clip) {
    return mixer.clipAction(clip).reset().setLoop(THREE.LoopRepeat,Infinity).play();
  }

  function prepareAuthored(data, object, mesh, clip) {
    const {root} = object;
    const authored = authoredMeshClip(data,root,mesh,clip);
    return authored && {root, clip:authored, adjust:api.prepareStandingAdjustment?.(object, clip)};
  }

  function mount(record) {
    const {root,clip,adjust} = record;
    remember(root);
    const mixer = new THREE.AnimationMixer(root);
    const action = startAction(mixer,clip);
    mixer.update(0); mixers.push(mixer);
    active.push({...record,mixer,action,bindings:boneBindings(root,clip)});
    if (adjust) { adjust(); standingAdjustments.push(adjust); }
  }

  function matchesActive(prepared) {
    if (prepared.length !== active.length || standingAdjustments.length || prepared.some(item=>item.adjust)) return null;
    if (new Set(prepared.map(item=>item.root)).size !== prepared.length) return null;
    const matched = [];
    for (const item of prepared) {
      const previous = active.find(old=>old.root===item.root);
      if (!previous) return null;
      const before = previous.bindings, after = boneBindings(item.root,item.clip);
      if (!before || !after || before.size!==after.size || ![...before].every(key=>after.has(key))) return null;
      matched.push([item,previous,after]);
    }
    return matched;
  }

  function apply(prepared, duration, allowBlend) {
    // Validate the entire replacement before mutating a still-good old pose.
    if (!prepared.length) throw Error('This animation has no matching bones on the loaded model');
    const matched = allowBlend && matchesActive(prepared);
    if (matched && canBlendPose()) {
      finishBlend();
      const actions = [];
      active = matched.map(([item,previous,bindings]) => {
        const {mixer, action:oldAction} = previous;
        const nextAction = startAction(mixer,item.clip).setEffectiveWeight(0);
        oldAction.paused = !playing;
        actions.push({mixer,oldAction,nextAction});
        mixer.update(0);
        return {...item,mixer,action:nextAction,bindings};
      });
      blend = {actions,elapsed:0};
    } else {
      restore();
      for (const item of prepared) mount(item);
    }
    clipDuration = Number(duration) || 0;
    currentTime = 0;
    playing = true;
    return !!matched;
  }

  async function loadCompanionAnimation(companion, current) {
    const {object, mesh, paired} = companion;
    const pose = paired && current.clip.split('/').at(-1).toLowerCase().replace(/_lobby$/, '');
    const all = Boolean(pose && pose !== 'lobby_stand_idle');
    try {
      const response = await api.fetch(`/api/idle_animations?game_rel=${encodeURIComponent(mesh)}${all ? '&all=1' : ''}`,{signal:current.controller.signal}).then(result => result.json());
      if (!response.ok || !isCurrent(current)) return;
      const verified = verifiedIdles.get(mesh);
      const matchesPose = entry => Boolean(pose && entry.paired_pose === pose);
      const clips = response.animations.filter(entry => !all || entry.is_idle || matchesPose(entry))
        .sort((a,b) => Number(matchesPose(b)) - Number(matchesPose(a)) ||
          Number(b.game_rel === verified) - Number(a.game_rel === verified));
      for (const {game_rel:clip, is_idle:idle} of clips) {
        const result = await api.fetch('/api/idle_animation', {method:'POST',headers:{'Content-Type':'application/json'},
          signal:current.controller.signal,
          body:JSON.stringify({game_rel:mesh,animation_rel:clip,...(idle === false ? {all:true} : {})})}).then(value => value.json());
        if (!isCurrent(current)) return;
        const prepared = result.ok && prepareAuthored(result,object,mesh,clip);
        if (prepared) {
          mount(prepared);
          if (idle !== false) verifiedIdles.set(mesh, clip);
          mixers.at(-1).setTime(currentTime);
          return;
        }
        if (!/skeleton is incompatible|Additive clips require/i.test(result.error || '')) break;
      }
    } catch (_) { /* The companion's rest pose remains available. */ }
  }

  const isCurrent = cue => request === cue && cue.generation === generation && cue.mesh === meshRel;
  function exactStill() {
    if (blend && !canBlendPose()) {
      finishBlend();
      api.changed?.();
    }
  }
  globalThis.window?.addEventListener?.('atelier:preferences', exactStill);
  document.addEventListener?.('visibilitychange', exactStill);
  globalThis.matchMedia?.('(prefers-reduced-motion: reduce), (forced-colors: active)')?.addEventListener?.('change',exactStill);

  async function play({quiet = false, manual = false} = {}) {
    const next = $('viewport-animation').value || entries[0]?.game_rel;
    if (!next || (loading && (!manual || request?.applying))) return;
    const replacedPending = loading;
    cancelRequest();
    $('viewport-animation').value = next;
    if (next === loaded && mixers.length) {
      // Choosing the still-visible pose cancels a pending replacement, not playback.
      if (!replacedPending) { finishBlend(); playing = !playing; }
      sync();
      return;
    }
    const cue = {generation, mesh:meshRel, clip:next, controller:new AbortController(), applying:false};
    request = cue;
    const companions = api.companions?.() || [];
    loading = true; sync();
    let switched = false;
    try {
      let prepared, duration;
      if (next.startsWith('embedded:')) {
        const item = embedded[Number(next.split(':')[1])];
        if (!item) throw Error('Animation unavailable');
        prepared = [item]; duration = item.clip.duration;
      } else {
        const chosen = entries.find(e => e.game_rel === next);
        const useAll = chosen && chosen.is_idle === false;
        const response = await api.fetch('/api/idle_animation',{method:'POST',headers:{'Content-Type':'application/json'},
          signal:cue.controller.signal,
          body:JSON.stringify({game_rel:cue.mesh,animation_rel:next,...(useAll ? {all:true} : {})})}).then(r=>r.json());
        if (!isCurrent(cue)) return;
        if (!response.ok) throw Error(response.error || 'Animation unavailable');
        prepared = api.objects().filter(object=>!companions.some(companion=>companion.object===object))
          .map(object=>prepareAuthored(response,object,cue.mesh,next)).filter(Boolean);
        duration = response.duration;
      }
      if (!isCurrent(cue)) return;
      const stillSameRig = apply(prepared,duration,manual && !companions.length);
      switched = true;
      cue.applying = true;
      if (companions.length) sync();
      for (const companion of companions) {
        await loadCompanionAnimation(companion,cue);
        if (!isCurrent(cue)) return;
      }
      if (!isCurrent(cue)) return;
      loaded = next;
      if (!stillSameRig) api.frame();
    } catch (error) {
      if (isCurrent(cue)) {
        if (switched || !loaded) { restore(); loaded = ''; }
        if (!quiet) api.notify(`Animation unavailable: ${error.message}`, 'warning');
        return error;
      }
    } finally { if (isCurrent(cue)) { request = null; loading = false; sync(); } }
  }

  function populateSelect(select) {
    function optionFor(item) {
      const option = new Option(item.label, item.game_rel);
      option.title = item.label;
      return option;
    }
    const rest = new Option(entries.length ? 'Rest pose' : 'No compatible pose found', '');
    const categories = new Set(entries.map(item => item.category).filter(Boolean));
    if (categories.size <= 1) {
      select.replaceChildren(rest, ...entries.map(optionFor));
      return;
    }
    const groups = [];
    for (const cat of CATEGORY_ORDER) {
      const items = entries.filter(item => (item.category || 'idle') === cat);
      if (!items.length) continue;
      const group = document.createElement('optgroup');
      group.label = CATEGORY_LABELS[cat] || cat;
      group.append(...items.map(optionFor));
      groups.push(group);
    }
    select.replaceChildren(rest, ...groups);
  }

  function cancelTitlePoll() {
    if (!titlePoll) return;
    clearTimeout(titlePoll.timer);
    titlePoll.controller.abort();
    titlePoll = null;
  }

  function applyTitles(animations) {
    const updates = new Map(animations.map(item => [item.game_rel, item]));
    const next = entries.map(item => {
      const update = updates.get(item.game_rel);
      updates.delete(item.game_rel);
      return update || item;
    });
    next.push(...updates.values());
    if (next.length === entries.length && next.every((item, index) =>
      item.label === entries[index].label && item.category === entries[index].category &&
      item.is_idle === entries[index].is_idle)) return;
    const select = $('viewport-animation');
    const previous = select.value;
    entries = next;
    populateSelect(select);
    select.value = previous;
    sync();
  }

  function pollTitles(url, stamp) {
    cancelTitlePoll();
    const poll = {controller: new AbortController(), timer: null};
    titlePoll = poll;
    const isCurrent = () => titlePoll === poll && stamp === generation;
    const queue = () => { poll.timer = setTimeout(refresh, TITLE_POLL_DELAY); };

    async function refresh() {
      if (!isCurrent()) return;
      try {
        const response = await api.fetch(url, {signal: poll.controller.signal}).then(r => r.json());
        if (!isCurrent()) return;
        if (response.ok) {
          applyTitles(response.animations);
          if (response.labels_pending && isCurrent()) { queue(); return; }
        }
      } catch (_) { /* The original pose options remain usable. */ }
      if (isCurrent()) titlePoll = null;
    }

    queue();
  }

  async function discover(gameRel) {
    cancelTitlePoll();
    meshRel = gameRel; const stamp = generation;
    const select = $('viewport-animation');
    const url = `/api/idle_animations?game_rel=${encodeURIComponent(gameRel)}&all=1`;
    discovering = true; sync();
    entries = embedded.map((item,i) => ({label:item.clip.name,game_rel:`embedded:${i}`,category:'idle',is_idle:true}));
    let needsTitles = false;
    try {
      const response = await api.fetch(url).then(r=>r.json());
      if (stamp !== generation || meshRel !== gameRel) return;
      if (response.ok) {
        entries.push(...response.animations);
        needsTitles = response.labels_pending && response.animations.some(item => !item.is_idle);
      }
    } catch (_) { /* Rest pose and any embedded clips remain usable offline. */ }
    if (stamp !== generation || meshRel !== gameRel) return;
    discovering = false;
    populateSelect(select);
    sync();
    if (needsTitles) pollTitles(url, stamp);
    // Auto-play only standing idles on open so emotes or combat clips never jump unexpectedly.
    const choices = entries.filter(entry => entry.is_idle !== false)
      .sort((a, b) => Number(!!b.is_lobby_idle) - Number(!!a.is_lobby_idle));
    if (!choices.length) return;
    // Cache only automatic compatibility results. A manually chosen pose is
    // local to this view, and a newly available Lobby clip gets a fresh try.
    const first = choices[0].game_rel;
    const verified = automaticIdles.get(gameRel);
    if (verified?.first === first) {
      const index = choices.findIndex(entry => entry.game_rel === verified.clip);
      if (index > 0) choices.unshift(...choices.splice(index, 1));
    }
    let failure;
    for (const entry of choices) {
      select.value = entry.game_rel;
      failure = await play({quiet:true});
      if (stamp !== generation || meshRel !== gameRel) return;
      if (!failure) {
        if (loaded === entry.game_rel) automaticIdles.set(gameRel, {first, clip:loaded});
        return;
      }
      if (!/skeleton is incompatible|Additive clips require|no matching bones/i.test(failure.message)) break;
    }
    if (failure) api.notify(`Standing idle unavailable: ${failure.message}`, 'warning');
  }

  $('viewport-play').addEventListener('click',() => play({manual:true}));
  $('viewport-animation').addEventListener('change',() => {
    if (!$('viewport-animation').value) { cancelRequest(); restore(); loaded = ''; api.frame(); sync(); }
    else play({manual:true});
  });
  $('viewport-scrub')?.addEventListener('input', event => {
    seek(event.target.value);
  });

  return {
    reset,
    register,
    discover,
    seek,
    snapshot: () => ({clip:loaded || '', time:currentTime || 0,
      label:loaded ? Array.from($('viewport-animation').options || []).find(option=>option.value===loaded)?.text || loaded.split('/').at(-1) : 'Rest pose'}),
    async restorePose({clip, time}) {
      if (loading || discovering) return false;
      const select = $('viewport-animation');
      if (!clip) {
        restore(); loaded = select.value = ''; sync();
        return true;
      }
      if (!Array.from(select.options).some(option => option.value === clip)) return false;
      if (loaded !== clip || !mixers.length) {
        select.value = clip;
        const failure = await play({quiet:true});
        if (failure || loaded !== clip || !mixers.length) return false;
      }
      seek(time);
      playing = false; sync();
      return time <= clipDuration + .001;
    },
    loading: () => loading || discovering,
    playing: () => playing && mixers.length > 0,
    update: delta => {
      if (!playing || !mixers.length) return;
      if (blend) {
        if (!canBlendPose() || (blend.elapsed += delta) >= POSE_BLEND_SECONDS) finishBlend();
        else {
          const t = blend.elapsed / POSE_BLEND_SECONDS;
          const weight = t*t*(3-2*t);
          for (const {oldAction,nextAction} of blend.actions) {
            oldAction.setEffectiveWeight(1-weight);
            nextAction.setEffectiveWeight(weight);
          }
        }
      }
      for (const mixer of mixers) mixer.update(delta);
      for (const adjust of standingAdjustments) adjust();
      if (clipDuration > 0) {
        currentTime = (currentTime + delta) % clipDuration;
        const scrub = $('viewport-scrub');
        const readout = $('viewport-scrub-time');
        if (scrub && document.activeElement !== scrub) scrub.value = String(currentTime);
        if (readout) readout.textContent = formatTime(currentTime, clipDuration);
      }
    },
    pause: () => { const value = playing; finishBlend(); playing = false; sync(); return value; },
    resume: value => { playing = !!value && !!mixers.length; sync(); },
  };
}
