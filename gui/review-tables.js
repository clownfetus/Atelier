// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Optional, read-only checks within Review mod. Data stays scoped to the open project. */
(function () {
  'use strict';
  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function appendIssues(host, issues) {
    if (!Array.isArray(issues) || !issues.length) return;
    const details = el('details', undefined, 'coverage-issues');
    details.append(el('summary', 'Unverified links (' + issues.length + ')'));
    const list = el('ul');
    for (const issue of issues) {
      const scope = issue.view === 'lobby' ? 'Lobby · ' : issue.view === 'gameplay' ? 'Gameplay · ' : '';
      const item = el('li', scope + issue.reason);
      item.append(el('small', issue.path), el('small', issue.recovery));
      list.append(item);
    }
    details.append(list);
    host.append(details);
  }

  function reviewTable(label, headings) {
    const region = el('div', undefined, 'review-table-scroll');
    region.setAttribute('role', 'region');
    region.setAttribute('aria-label', label);
    region.tabIndex = 0;
    const table = el('table');
    table.setAttribute('aria-label', label);
    const head = table.createTHead().insertRow();
    for (const heading of headings) {
      const th = el('th'); th.scope = 'col'; th.append(heading); head.append(th);
    }
    const rows = table.createTBody();
    region.append(table);
    return {region, add(path, cells) {
      const tr = rows.insertRow(), th = el('th');
      th.scope = 'row'; th.append(path); tr.append(th);
      for (const cell of cells) tr.insertCell().append(cell);
    }};
  }

  function sharedTexture(item) {
    return item.file_type === 'texture' && item.game_rel &&
      // This is a conservative path warning, not proof of asset ownership.
      // CostumeTextures.isShared now expects verified evidence, not a path.
      (/^Environment\//i.test(item.game_rel) ||
       /\/(?:common|commondedup|shared|\d{4}commonmaterial)\//i.test('/' + item.game_rel));
  }

  function textureNotice(items, variants) {
    const paths = items.filter(sharedTexture).map(item => item.game_rel);
    const rows = [];
    for (const path of new Set(paths)) {
      const profiles = variants?.filter(v => v.included.has(path)).map(v => v.profile);
      if (profiles && !profiles.length) continue;
      const row = el('li');
      row.append(el('code', path));
      if (profiles) row.append(el('div', 'Profiles · ' + profiles.join(', ')));
      rows.push(row);
    }
    if (!rows.length) return null;
    const notice = el('section', undefined, 'export-review-warning export-shared-textures');
    notice.id = variants ? 'export-review-profile-shared' : 'export-review-shared';
    const title = el('strong', variants ? 'Shared textures in saved profiles' : 'Shared textures');
    title.id = notice.id + '-heading';
    notice.setAttribute('aria-labelledby', title.id);
    notice.append(title, el('p', 'Other costumes or scenes that use these textures may also change. Two mods that replace the same texture can conflict.'));
    const list = el('ul');
    list.append(...rows);
    if (rows.length > 1) {
      const details = el('details', undefined, 'export-review-list');
      details.append(el('summary', 'Check texture paths · ' + rows.length), list);
      notice.append(details);
    } else notice.append(list);
    return notice;
  }

  function profileGrid(host, data, variants) {
    const headings = variants.map(v => {
      const name = el('div', v.profile);
      name.append(el('small', v.skipped_reason ? 'Empty · skipped' : v.mod_stem + '.zip'));
      name.append(el('small', v.included.size + ' included · ' + (v.added ? v.added.size + ' new' : 'No history')));
      return name;
    });
    const grid = reviewTable('Effective profile selections', ['Edit path', ...headings]);
    let addedCount = 0;
    for (const path of data.paths) {
      const label = el('div', path);
      const total = variants.filter(v => v.included.has(path)).length;
      label.append(el('small', total + ' of ' + variants.length + ' variants'));
      if (variants.some(v => v.added?.has(path))) addedCount++;
      grid.add(label, variants.map(v => {
        const status = v.bundled.has(path) ? 'With model' : v.included.has(path) ? 'Included' : 'Excluded';
        const cell = el('span', status);
        if (v.added?.has(path)) cell.append(el('strong', 'New', 'review-table-new'));
        return cell;
      }));
    }
    const description = el('p', 'ZIPs are created only with Write release kit.');
    if (addedCount) description.prepend(el('strong', addedCount === 1 ? '1 path added since saving. ' : addedCount + ' paths added since saving. '));
    if (variants.some(v => !v.added)) description.append(' Older profiles have no history.');
    host.replaceChildren(description, grid.region);
    for (const v of variants) {
      if (v.missing?.length) host.append(el('p', v.profile + ' needs linked textures · ' + v.missing.join(', '), 'export-review-notice'));
    }
    if (host.parentElement.contains(document.activeElement)) {
      grid.region.scrollIntoView({block:'nearest', behavior:'instant'});
    }
  }

  function profiles(review, batch) {
    const details = el('details', undefined, 'review-table');
    details.id = 'export-review-profiles';
    const host = el('div');
    const summary = el('summary', 'Compare profile contents');
    details.append(summary, host);
    const items = [...review.snapshot.included, ...review.snapshot.excluded];
    let version = 0, timer, notice;
    function refresh(delay = 0) {
      clearTimeout(timer);
      const request = ++version;
      batch.disabled = true;
      notice?.remove();
      batch.removeAttribute('aria-describedby');
      summary.textContent = 'Compare profile contents';
      const status = el('p', 'Reading saved profiles…');
      status.setAttribute('role', 'status');
      host.replaceChildren(status);
      timer = setTimeout(async () => {
        if (!details.isConnected || request !== version) return;
        try {
          const data = await review.callbacks.compareProfiles(review.snapshot);
          if (!details.isConnected || request !== version || window.atelierProject() !== review.snapshot.project) return;
          if (!data.ok || data.variants.length < 2) throw Error(data.error || 'Profiles changed. Refresh the review.');
          const variants = data.variants.map(v => ({
            ...v, included: new Set(v.items), bundled: new Set(v.bundled),
            added: v.added && new Set(v.added),
          }));
          if (details.open) profileGrid(host, data, variants);
          notice = textureNotice(items, variants);
          if (notice) {
            details.before(notice);
            batch.setAttribute('aria-describedby', notice.id);
          }
          review.profileRevision = data.revision;
          batch.disabled = false;
        } catch (error) {
          if (request === version) {
            status.textContent = error.message || 'Could not compare profiles. Refresh the review to retry.';
            summary.textContent = 'Could not check profiles. Open to retry.';
          }
        }
      }, delay);
    }
    details.addEventListener('toggle', () => { if (details.open) refresh(); });
    // A saved profile can include a texture unticked in the current tray.
    if (items.some(sharedTexture)) refresh();
    review.renameProfilePreview = () => {
      if (details.isConnected && (details.open || version)) refresh(200);
    };
    return details;
  }

  function coverage(review, hide) {
    const {snapshot, callbacks} = review;
    const details = el('details', undefined, 'review-table');
    details.id = 'export-review-coverage';
    const tools = el('form', undefined, 'review-coverage-tools');
    const host = el('div'), status = el('p');
    status.setAttribute('role','status');
    const label = el('label','Costume ID'), input = el('input', undefined, 'setup-input');
    input.maxLength = 7; input.pattern = '[0-9]{7}'; input.required = true; input.inputMode = 'numeric';
    input.setAttribute('list','coverage-costumes');
    const options = el('datalist'); options.id = 'coverage-costumes';
    const ids = new Set([...snapshot.included,...snapshot.excluded].map(item => item.skin_id ||
      /^Characters\/\d{4}\/(\d{7})\//.exec(item.game_rel)?.[1]).filter(id => /^\d{7}$/.test(id)));
    const active = window.AtelierViewport?.workspaceSkinId?.();
    if (active) ids.add(active);
    for (const skin of ids) options.append(new Option(skin, skin));
    input.value = active || [...ids][0] || '';
    const check = el('button','Check forms','btn'); check.type = 'submit';
    label.append(input); tools.append(label, options, check);
    details.append(el('summary','Gameplay and Lobby coverage'),tools,status,host);
    const included = new Set(snapshot.included.map(r => r.game_rel));
    const valid = () => details.isConnected && window.atelierProject() === snapshot.project;
    let pending, running = false;
    function show(data) {
      const grid = reviewTable('Costume coverage',['Surface','Gameplay','Lobby']);
      const seen = new Set();
      for (const row of data.rows) {
        const surface = el('div',row.slot);
        const names = {shared:'Shared', separate:'Separate', missing:'Missing binding', unknown:'Unknown'};
        surface.append(el('small',(row.parameter || 'Material')+' · '+names[row.status]));
        const decision = row.pair_decision;
        if (decision) {
          const paired = decision.action === 'allow' && row.status === 'separate' &&
            row.lobby.length === 1 && row.lobby[0].gameRel === decision.target;
          const verdict = paired ? 'Verified BaseTint pair' : decision.action === 'review'
            ? 'Review both materials' : row.status === 'shared' ? 'One file affects both forms' : 'No paired save';
          surface.append(el('small', verdict));
          if (decision.reason) surface.append(el('small', decision.reason));
          if (!paired && decision.recovery) surface.append(el('small', decision.recovery));
          if (paired && row.gameplay.some(link => included.has(link.gameRel)) && !included.has(decision.target)) {
            surface.append(el('small', row.lobby[0].edited
              ? 'The saved Lobby edit is excluded from this export.'
              : 'Gameplay only. Lobby is unchanged.'));
          }
        }
        surface.title = row.mesh;
        grid.add(surface, ['gameplay', 'lobby'].map(view => {
          const group = el('div');
          if (!row[view].length) group.textContent = row.status === 'unknown' ? 'Unknown' : 'No binding';
          for (const link of row[view]) {
            const edited = link.edited;
            if (edited) seen.add(link.gameRel);
            const state = !edited ? 'Untouched' : included.has(link.gameRel) ? 'Included' : 'Excluded';
            const jump = el('button', state, 'review-coverage-link');
            jump.type = 'button';
            const name = row.status === 'shared' ? link.gameRel.split('/').pop() :
              link.gameRel.replace(/^Characters\/\d{4}\/\d{7}\//, '');
            jump.append(el('small',name + (row[view].length > 1 && link.shape != null ? ' · Form '+link.shape : '')));
            jump.title = link.gameRel;
            if (link.slot !== row.slot) jump.append(el('small',link.slot));
            jump.setAttribute('aria-label','Open '+(view === 'lobby' ? 'Lobby' : 'Gameplay')+' '+link.slot+
              ' · '+(row.parameter || 'Material')+' · '+state+' · '+name+(link.shape != null ? ' · Form '+link.shape : ''));
            jump.addEventListener('click', () => {
              if (!valid()) return;
              if (!callbacks.reviewCurrent(review.snapshot)) {status.textContent = 'The project changed. Refresh the review.';return;}
              hide();
              void window.AtelierViewport.openReviewedSlot(snapshot.project, data.skin_id, link);
            });
            group.append(jump);
          }
          return group;
        }));
      }
      status.textContent = seen.size ? seen.size+' distinct '+(seen.size === 1 ? 'edit' : 'edits')+
        ' on this costume. Choose a binding to inspect it in Assembly.' : 'No edited surface could be verified for this costume.';
      if (data.partial.length) status.append(' Some '+data.partial.map(v=>v==='lobby'?'Lobby':'Gameplay').join(' and ')+' links are unknown.');
      if (seen.size) host.append(grid.region);
      appendIssues(host, data.issues);
      if (data.unmatched.length) {
        const other = el('details');
        other.append(el('summary','Other or unresolved edits ('+data.unmatched.length+')'));
        for (const path of data.unmatched) other.append(el('small',path));
        host.append(other);
      }
    }
    async function refresh() {
      if (running || !valid()) return;
      const skin = input.value;
      if (!skin) { status.textContent = 'Enter the seven-digit costume ID to check shared textures.'; return; }
      running = true; pending = null;
      host.replaceChildren(); status.textContent = 'Reading costume links…';
      check.textContent = 'Cancel'; input.disabled = true;
      try {
        const data = await callbacks.coverage(skin, job => {
          pending = job; check.disabled = !job.can_cancel;
          if (valid()) status.textContent = job.stage;
        });
        if (!valid()) return;
        if (!callbacks.reviewCurrent(review.snapshot)) throw Error('Project edits changed. Refresh the review.');
        if (!data.ok || data.skin_id !== skin) throw Error(data.error || 'Could not check this costume.');
        show(data);
      } catch (error) {
        if (valid()) status.textContent = error.message || 'Could not check these forms.';
      } finally {
        running = false; pending = null;
        input.disabled = check.disabled = false; check.textContent = 'Check forms';
      }
    }
    function cancel() {
      if (pending?.can_cancel) {
        check.disabled = true;
        void window.AtelierJobs.cancelCurrent(pending.kind,snapshot.project,pending.id);
      }
    }
    input.addEventListener('input',()=>{host.replaceChildren();status.textContent='';});
    tools.addEventListener('submit',event=>{event.preventDefault();if (running) cancel(); else void refresh();});
    details.addEventListener('toggle',()=>{if(details.open) void refresh();else cancel();});
    return details;
  }

  window.AtelierReviewTables = {profiles, coverage, appendIssues, textureNotice};
})();
