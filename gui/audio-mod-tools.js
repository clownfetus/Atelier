// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
(() => {
  'use strict';

  const workflows = [
    ['compare', 'Inspect and extract a mod'],
    ['merge', 'Merge audio mods'],
    ['update', 'Update an audio mod'],
    ['organise', 'Organise WEM files'],
    ['recompress', 'Recompress audio'],
    ['process', 'Apply gain or mute'],
    ['game_preview', 'Preview game playback'],
    ['layer', 'Add audio to an event'],
    ['voice', 'Add a voice line'],
    ['history', 'Game version history'],
  ];
  const languages = [
    ['English(US)', 'English (US)'], ['Japanese(JP)', 'Japanese (JP)'], ['Chinese(CN)', 'Chinese (CN)'],
  ];
  let dialog;
  let selectedClip;
  let draftProject;
  let additions = [];
  let busy = false;

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function select(choices) {
    const node = element('select');
    for (const [value, label] of choices) {
      const option = element('option', label);
      option.value = value;
      node.append(option);
    }
    return node;
  }

  function field(parent, label, control) {
    const host = element('label', label, 'as-field');
    host.append(control);
    parent.append(host);
    return control;
  }

  function input(parent, label, { type = 'text', accept = '', multiple = false, value = '' } = {}) {
    const node = element('input');
    node.type = type;
    if (accept) node.accept = accept;
    node.multiple = multiple;
    if (value) node.value = value;
    return field(parent, label, node);
  }

  function button(parent, title, callback, primary = false) {
    const control = element('button', title, primary ? 'btn primary' : 'btn');
    control.type = 'button';
    control.addEventListener('click', callback);
    parent.append(control);
    return control;
  }

  function enableBody(enabled) {
    dialog.querySelectorAll('input, select, textarea, button:not([data-close])').forEach(control => {
      control.disabled = !enabled;
    });
  }

  function logResult(payload) {
    const host = dialog.querySelector('.audio-tool-results');
    host.replaceChildren();
    const result = payload.result;
    const counters = [
      ['entries', 'audio change', 'audio changes'], ['collisions', 'overlap', 'overlaps'],
      ['carried', 'carried over'], ['unplaced', 'unplaced'], ['refused', 'refused'], ['converted', 'converted'],
    ];
    const summary = counters.flatMap(([key, label, plural = label]) => {
      const value = Array.isArray(result[key]) ? result[key].length : result[key];
      return Number.isFinite(value) ? [`${value} ${value === 1 ? label : plural}`] : [];
    });
    if (summary.length) host.append(element('p', summary.join(' · ')));
    if (typeof result.summary === 'string' && result.summary) host.append(element('p', result.summary));
    if (Array.isArray(result.unapplied) && result.unapplied.length) {
      host.append(element('p', 'Unapplied game effects ' + result.unapplied.join(', ')));
    }
    for (const warning of (result.warnings || []).slice(0, 10)) {
      host.append(element('p', typeof warning === 'string' ? warning : warning.message));
    }
    if (payload.download) {
      const link = element('a', 'Download results', 'btn primary');
      link.href = '/api/audio/tools/download/' + encodeURIComponent(payload.download.id);
      link.download = payload.download.name;
      host.append(link);
      for (const track of payload.tracks || []) {
        const player = element('audio');
        player.controls = true;
        player.preload = 'none';
        player.src = '/api/audio/tools/preview/' + encodeURIComponent(payload.download.id) + '/' + encodeURIComponent(track);
        const title = { original: 'Original game audio', modded: 'Mod audio', game_preview: 'With game playback settings' }[track];
        host.append(element('p', title), player);
      }
    }
    return result;
  }

  async function run(action, options = {}, groups = {}, onSuccess, current = () => true) {
    if (busy || !current()) return;
    const status = dialog.querySelector('.audio-tool-status');
    const language = dialog.querySelector('#audio-tools-language').value;
    const parameters = { ...options, language };
    const uploaded = Object.entries(groups).flatMap(([name, files]) =>
      Array.from(files || [], file => [name, file]));
    let body;
    if (uploaded.length) {
      body = new FormData();
      body.append('action', action);
      body.append('options', JSON.stringify(parameters));
      for (const [name, file] of uploaded) body.append(name, file, file.webkitRelativePath || file.name);
    } else {
      body = JSON.stringify({ action, options: parameters });
    }
    try {
      busy = true;
      enableBody(false);
      status.textContent = 'Working…';
      const response = await window.atelierFetch('/api/audio/tools/run', { method: 'POST', body });
      const payload = await response.json();
      if (!current()) return;
      if (!response.ok || !payload.ok) throw new Error(payload.error || 'The audio operation failed.');
      if (onSuccess) onSuccess(payload);
      else logResult(payload);
      status.textContent = 'Ready';
    } catch (error) {
      if (current()) status.textContent = error.message || 'The audio operation failed.';
    } finally {
      busy = false;
      enableBody(true);
    }
  }

  function fileWorkflow(form, action) {
    const containers = '.pak,.utoc,.ucas,.bnk,.wem,.zip';
    const sources = {};
    if (action === 'merge') {
      sources.priority = input(form, 'Priority mod', { type: 'file', accept: containers, multiple: true });
      sources.secondary = input(form, 'Second mod', { type: 'file', accept: containers, multiple: true });
    } else if (action === 'organise') {
      sources.input_dir = input(form, 'WEM files', { type: 'file', accept: '.wem,.zip', multiple: true });
      sources.rules = input(form, 'Naming rules (optional)', { type: 'file', accept: '.txt,.csv' });
    } else {
      const label = action === 'process' && selectedClip ? 'WEM file (optional)' : 'Audio mod or container files';
      sources.source = input(form, label, {
        type: 'file', accept: action === 'process' ? '.wem' : containers, multiple: action !== 'process',
      });
    }
    let version;
    let gain;
    let mute;
    if (action === 'update') {
      version = input(form, 'Original game version (optional)');
      version.placeholder = 'Version or saved snapshot label';
    }
    if (action === 'process') {
      gain = input(form, 'Gain in dB', { type: 'number', value: '0' });
      gain.step = '0.5';
      gain.min = '-24';
      gain.max = '12';
      mute = input(form, 'Mute the audio', { type: 'checkbox' });
      if (selectedClip) form.append(element('p', 'Selected clip ' + (selectedClip.label || selectedClip.media_id)));
    }
    let inspectRevision = 0;
    if (action === 'compare') {
      sources.source.addEventListener('change', () => {
        ++inspectRevision;
        dialog.querySelector('.audio-tool-results').replaceChildren();
        dialog.querySelector('.audio-tool-status').textContent = '';
      });
    }
    button(form, {
      compare: 'Inspect mod', merge: 'Merge', update: 'Update', organise: 'Organise',
      recompress: 'Recompress', process: 'Process audio',
    }[action], () => {
      const options = {};
      if (version?.value.trim()) options.made_for = version.value.trim();
      if (gain) {
        options.gain_db = Number(gain.value);
        options.mute = mute.checked;
        if (selectedClip) options.game_rel = selectedClip.game_rel;
      }
      const files = Object.fromEntries(Object.entries(sources).map(([role, control]) => [role, Array.from(control.files)]));
      if (action === 'compare') {
        const revision = ++inspectRevision;
        const current = () => sources.source.isConnected && inspectRevision === revision;
        run(action, options, files, payload => showEntries(payload, files, current), current);
      } else {
        run(action, options, files);
      }
    }, true);
  }

  function showEntries(payload, files, current) {
    const { entries = [] } = logResult(payload);
    if (!entries.length) return;
    const host = dialog.querySelector('.audio-tool-results');
    const search = input(host, 'Filter changed audio');
    const choices = field(host, 'Changed clips', select([]));
    choices.size = Math.min(8, entries.length);
    choices.multiple = true;
    const render = () => {
      const query = search.value.trim().toLowerCase();
      const matches = entries.filter(entry =>
        [entry.media_id, entry.event, entry.path, entry.locale, entry.status]
          .filter(Boolean).join(' ').toLowerCase().includes(query));
      choices.replaceChildren(...matches.map(entry => {
        const label = [entry.event || entry.media_id, entry.locale, entry.path].filter(Boolean).join(' · ');
        const option = element('option', label);
        option.value = entry.key;
        return option;
      }));
    };
    search.addEventListener('input', render);
    render();
    const extract = options => run('extract', options, files,
      output => showEntries({ ...output, result: { ...output.result, entries } }, files, current), current);
    button(host, 'Extract selected or all', () => {
      const keys = Array.from(choices.selectedOptions, item => item.value);
      extract(keys.length ? { keys } : {});
    });
    button(host, 'Listen to selected clip', () => {
      if (!current()) return;
      if (choices.selectedOptions.length !== 1) {
        dialog.querySelector('.audio-tool-status').textContent = 'Choose one changed clip to listen to.';
        return;
      }
      extract({ keys: [choices.value], preview: true });
    });
  }

  function historyWorkflow(form) {
    const source = input(form, 'Snapshot or SoundKit ZIP', { type: 'file', accept: '.xzh,.zip' });
    button(form, 'Record current game', () => run('snapshot'));
    button(form, 'Import version evidence', () => run('import_history', {}, { source: source.files }));
    button(form, 'List saved versions', () => run('history', {}, {}, payload => {
      const result = logResult(payload);
      const host = dialog.querySelector('.audio-tool-results');
      for (const entry of result.versions || result.history || []) {
        host.append(element('p', typeof entry === 'string' ? entry : entry.label || entry.version || entry.name));
      }
    }));
  }

  function addAudio(kind, label, options, files) {
    if (files.length !== 1) {
      dialog.querySelector('.audio-tool-status').textContent = 'Choose one audio file for this addition.';
      return false;
    }
    additions.push({ kind, label, options, file: files[0] });
    renderAdditions();
    dialog.querySelector('.audio-tool-status').textContent = 'Added to the audio package.';
    return true;
  }

  function renderAdditions() {
    const host = dialog.querySelector('.audio-tool-additions');
    host.replaceChildren();
    if (!additions.length) return;
    host.append(element('h3', 'Audio package'));
    for (const addition of additions) {
      const row = element('div', '', 'audio-tool-draft');
      row.append(element('span', addition.label + ' · ' + addition.file.name));
      button(row, 'Remove', () => {
        additions = additions.filter(item => item !== addition);
        renderAdditions();
      });
      host.append(row);
    }
    button(host, 'Build audio package', () => {
      const options = { layers: [], voices: [] };
      const uploads = {};
      additions.forEach((addition, index) => {
        const audio_key = 'audio_' + index;
        options[addition.kind].push({ ...addition.options, audio_key });
        uploads[audio_key] = [addition.file];
      });
      run('stage_authoring', options, uploads);
    }, true);
  }

  function layerWorkflow(form) {
    if (!selectedClip) {
      form.append(element('p', 'Choose a clip in Audio & Voice Studio to find the events that play it.'));
      return;
    }
    const targets = element('div', '', 'audio-tool-form');
    button(form, 'Find events for this clip', () => run('layer_targets', {
      bank_path: selectedClip.kind === 'bank' ? selectedClip.source_path : undefined,
      media_id: Number(selectedClip.media_id),
      event_name: selectedClip.event,
    }, {}, payload => {
      targets.replaceChildren();
      const result = logResult(payload);
      const candidates = result.targets || [];
      if (!candidates.length) {
        targets.append(element('p', result.reason || 'No supported playback event was found.'));
        return;
      }
      const event = field(targets, 'Playback event', select(candidates.map(item =>
        [String(item.event_id), item.event_name || String(item.event_id)])));
      const stops = input(targets, 'Stop with the game event', { type: 'checkbox' });
      const audio = input(targets, 'Audio to add', { type: 'file', accept: '.wav,.wem' });
      button(targets, 'Add layer to package', () => {
        const choice = candidates.find(item => String(item.event_id) === event.value);
        addAudio('layers', choice.event_name || String(choice.event_id), {
          id: crypto.randomUUID(), bank_path: result.bank_path, event_id: choice.event_id,
          event_name: choice.event_name, template_id: choice.template_id, stops_with_event: stops.checked,
        }, audio.files);
      }, true);
    }));
    form.append(targets);
  }

  function voiceWorkflow(form) {
    const targetArea = element('div', '', 'audio-tool-form');
    button(form, 'Load hero voice sets', () => run('voice_sets', {}, {}, payload => {
      targetArea.replaceChildren();
      const sets = logResult(payload).sets || [];
      if (!sets.length) {
        targetArea.append(element('p', 'No hero voice sets were found for this game.'));
        return;
      }
      const set = field(targetArea, 'Hero and costume voice set', select(sets.map(item =>
        [item.key, item.label || item.hero_name])));
      const matching = sets.find(item => String(item.hero_id) === selectedClip?.hero_id &&
        item.skin_ids?.map(String).includes(selectedClip.skin_id));
      if (matching) set.value = matching.key;
      const item = field(targetArea, 'Voice form', select([]));
      const edit = element('div', '', 'audio-tool-form');
      const fillForms = () => {
        const voiceSet = sets.find(candidate => candidate.key === set.value);
        item.replaceChildren(...voiceSet.item_packages.map(path => {
          const option = element('option', path.split('/').at(-1));
          option.value = path;
          return option;
        }));
        edit.replaceChildren();
      };
      set.addEventListener('change', fillForms);
      item.addEventListener('change', () => edit.replaceChildren());
      fillForms();
      button(targetArea, 'Load voice triggers', () => run('voice_targets',
        { set_key: set.value, item_package: item.value,
          taken_voice_ids: additions.filter(row => row.kind === 'voices' && row.options.set_key === set.value)
            .map(row => row.options.voice_id) }, {}, response => {
          edit.replaceChildren();
          edit.append(voiceEditor(logResult(response), set.value, item.value));
        }));
      targetArea.append(edit);
    }));
    form.append(targetArea);
  }

  function voiceEditor(result, setKey, itemPackage) {
    const form = element('div', '', 'audio-tool-form');
    const usable = (result.triggers || []).filter(trigger => trigger.available !== false);
    if (!usable.length) {
      form.append(element('p', 'This voice form has no supported triggers.'));
      return form;
    }
    const trigger = field(form, 'Trigger', select(usable.map(item =>
      [item.field, [item.group, item.name].filter(Boolean).join(' · ')])));
    const entry = field(form, 'Condition', select([]));
    const newKeys = element('div', '', 'audio-tool-form');
    form.append(newKeys);
    const selected = () => usable.find(item => item.field === trigger.value);
    const keyInputs = new Map();
    const renderKeys = () => {
      newKeys.replaceChildren();
      keyInputs.clear();
      if (entry.value !== 'new') return;
      for (const key of selected().keys || []) keyInputs.set(key, input(newKeys, key));
    };
    const renderEntries = () => {
      entry.replaceChildren();
      for (const item of selected().entries.filter(row => row.available !== false)) {
        const label = Object.entries(item.keys || {}).map(([key, value]) => `${key} ${value}`).join(' · ');
        const option = element('option', label || 'Default condition');
        option.value = String(item.index);
        entry.append(option);
      }
      if (selected().allows_new_entry) {
        const option = element('option', 'New condition');
        option.value = 'new';
        entry.append(option);
      }
      renderKeys();
    };
    trigger.addEventListener('change', renderEntries);
    entry.addEventListener('change', renderKeys);
    renderEntries();
    const subtitle = field(form, 'Subtitle (optional)', element('textarea'));
    const self = input(form, 'Heard by you', { type: 'checkbox' });
    const allies = input(form, 'Heard by allies', { type: 'checkbox' });
    const enemies = input(form, 'Heard by enemies', { type: 'checkbox' });
    self.checked = allies.checked = true;
    const audio = input(form, 'Voice recording', { type: 'file', accept: '.wav,.wem' });
    const add = button(form, 'Add voice line to package', () => {
      if (!entry.value) {
        dialog.querySelector('.audio-tool-status').textContent = 'Choose a voice condition.';
        return;
      }
      const condition = { field: trigger.value };
      if (entry.value === 'new') {
        condition.create = true;
        condition.keys = Object.fromEntries(Array.from(keyInputs, ([key, control]) => [key, control.value.trim()]));
      } else {
        condition.entry_index = Number(entry.value);
        const selectedEntry = selected().entries.find(item => item.index === condition.entry_index);
        if (selectedEntry?.keys) condition.keys = selectedEntry.keys;
      }
      const saved = addAudio('voices', selected().name, {
        id: crypto.randomUUID(), voice_id: result.next_voice_id, set_key: setKey, item_package: itemPackage,
        trigger: condition, subtitle: subtitle.value, hear_self: self.checked,
        hear_allies: allies.checked, hear_enemies: enemies.checked,
      }, audio.files);
      if (saved) add.replaceWith(element('p', 'Load voice triggers again to add another line to this form.'));
    }, true);
    return form;
  }

  function gamePreview(form) {
    if (!selectedClip) {
      form.append(element('p', 'Choose a clip in Audio & Voice Studio to preview its game playback settings.'));
      return;
    }
    button(form, 'Render game preview', () => run('game_preview', {
      bank_path: selectedClip.kind === 'bank' ? selectedClip.source_path : undefined,
      source_path: selectedClip.kind === 'stream' ? selectedClip.source_path : undefined,
      media_id: Number(selectedClip.media_id),
      event_name: selectedClip.event,
    }), true);
  }

  function draw() {
    const form = dialog.querySelector('.audio-tool-fields');
    form.replaceChildren();
    dialog.querySelector('.audio-tool-results').replaceChildren();
    dialog.querySelector('.audio-tool-status').textContent = '';
    const action = dialog.querySelector('#audio-tools-workflow').value;
    if (action === 'voice') voiceWorkflow(form);
    else if (action === 'layer') layerWorkflow(form);
    else if (action === 'history') historyWorkflow(form);
    else if (action === 'game_preview') gamePreview(form);
    else fileWorkflow(form, action);
    renderAdditions();
  }

  function open(clip) {
    if (!dialog) {
      dialog = element('dialog', '', 'audio-tools-dialog');
      dialog.setAttribute('aria-labelledby', 'audio-tools-title');
      dialog.innerHTML = `
        <header><h2 id="audio-tools-title">Audio mod tools</h2>
          <button type="button" class="btn" data-close>Close</button></header>
        <div class="audio-tool-nav"></div>
        <div class="audio-tool-form audio-tool-fields"></div>
        <section class="audio-tool-form audio-tool-additions"></section>
        <p class="audio-tool-status" role="status"></p>
        <div class="audio-tool-results"></div>`;
      const navigation = dialog.querySelector('.audio-tool-nav');
      const workflow = field(navigation, 'Workflow', select(workflows));
      workflow.id = 'audio-tools-workflow';
      workflow.addEventListener('change', draw);
      const language = field(navigation, 'Game audio language', select(languages));
      language.id = 'audio-tools-language';
      language.addEventListener('change', draw);
      dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
      document.body.append(dialog);
    }
    if (!busy) {
      const project = window.atelierProject?.();
      if (draftProject !== project) additions = [];
      draftProject = project;
      selectedClip = clip;
      const clipLocale = clip?.locale?.replace(/\s+\(/, '(');
      if (languages.some(([value]) => value === clipLocale)) dialog.querySelector('#audio-tools-language').value = clipLocale;
      draw();
    }
    if (!dialog.open) dialog.showModal();
  }

  window.AtelierAudioTools = Object.freeze({ open });
})();
