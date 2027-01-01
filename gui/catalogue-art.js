// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Optional identity artwork. A missing image always falls back without blocking the UI.
(() => {
  'use strict';
  let identities = {};
  function resolveIds(value, leafOnly = false) {
    if (typeof value !== 'string' || !value) return null;
    const path = value.replaceAll('\\', '/').replace(/^\/Game\/Marvel\//, '');
    if (path.startsWith('/') || /[:?#\x00-\x1f\x7f]/.test(path)) return null;
    const parts = path.replace(/\/+$/, '').split('/');
    if (parts.some(part => ['', '.', '..'].includes(part)) ||
        leafOnly && !/^\d{4}(?:\d{3})?$/.test(parts.at(-1))) return null;
    let cid = null, sid = null, heroPath = null, skinPath = null;
    for (const [index, part] of parts.entries()) {
      const tokens = /^\d{4}(?:\d{3})?$/.test(part) ? [part] : index === parts.length - 1 && !leafOnly ?
        [...part.matchAll(/(?<!\d)(\d{7}|\d{4})(?!\d)/g)].map(match => match[1]) : [];
      for (const key of tokens) {
        const entry = identities[key], owner = key.slice(0, 4);
        const conventional = index > 0 && parts[index - 1].toLowerCase() === 'characters' && key.length === 4;
        if (key === part && key.length === 7 && heroPath && owner !== cid) return null;
        if (!entry && !conventional && (key !== part || key.length !== 7 || !identities[owner] && owner !== cid)) continue;
        if (entry && (entry.kind || (key.length === 4 ? 'hero' : 'skin')) !== (key.length === 4 ? 'hero' : 'skin')) continue;
        if (entry && key.length === 7 && entry.hero && entry.hero !== owner) return null;
        if ((cid && cid !== owner) || (sid && key.length === 7 && sid !== key)) return null;
        cid = owner;
        if (key.length === 4) heroPath = parts.slice(0, index + 1).join('/');
        else { sid = key; skinPath = parts.slice(0, index + 1).join('/'); }
      }
    }
    return cid ? {char_id: cid, skin_id: sid, hero_path: heroPath, skin_path: skinPath} : null;
  }
  function entryFor(id) {
    if (!id) return null;
    const entry = identities[id], hero = identities[id.slice(0, 4)];
    if (!entry && !hero) return null;
    const skin = id.length === 7;
    return {...(entry || {}), id, unlisted: !entry,
      path: 'Characters/' + (skin ? id.slice(0, 4) + '/' + id : id),
      name: entry?.name || (skin ? 'Skin ' + id.slice(-3) : id),
      hero_fallback: entry?.hero_fallback ?? (!entry && skin),
      thumbnail: entry?.thumbnail || hero?.thumbnail,
      ...(!skin ? {avatar:'/api/catalogue/hero/'+id+'/avatar', logo:'/api/catalogue/hero/'+id+'/logo'} : {}),
      ...(skin && entry && !entry.hero_fallback && entry.thumbnail ? {icon:'/api/catalogue/icon/'+id} : {})};
  }
  function describe(path) {
    const ids = resolveIds(path);
    if (!ids) return null;
    const hero = entryFor(ids.char_id), skin = entryFor(ids.skin_id);
    return hero || skin ? {...ids, hero, skin} : null;
  }
  function formFolderName(path) {
    if (typeof path !== 'string') return null;
    const match = /^(?:\/Game\/Marvel\/)?(?:Marvel_LQ\/)?Characters\/(\d{4})\/(\d{7})\/(?:Animations|Cues|Materials|Meshes|Textures|Weapons)\/(\d{4,5})\/?$/i.exec(path.replaceAll('\\', '/'));
    if (!match || !match[2].startsWith(match[1])) return null;
    return identities[match[1]]?.form_folders?.[match[3]] || null;
  }
  function pathLabel(path) {
    if (typeof path !== 'string') return '';
    const identity = describe(path);
    if (!identity) return path;
    let prefix = '', namedHero = false;
    return path.split('/').map((part, index) => {
      prefix = index ? prefix + '/' + part : part;
      const formName = formFolderName(prefix);
      if (formName) return formName;
      if (part === identity.char_id && identity.hero) { namedHero = true; return identity.hero.name; }
      if (part === identity.skin_id && identity.skin) return [!namedHero && identity.hero?.name,
        identity.skin.name].filter(Boolean).join(' — ');
      return part;
    }).join('/');
  }
  function setIdentities(result) {
    if (result.identities && typeof result.identities === 'object') identities = {...result.identities};
    else {
      identities = {};
      for (const hero of result.heroes || []) {
        const cid = hero.path?.split('/').at(-1);
        if (!/^\d{4}$/.test(cid || '')) continue;
        identities[cid] = {...hero, id:cid, kind:'hero', hero:cid};
        for (const skin of hero.skins || []) {
          const sid = skin.path?.split('/').at(-1);
          if (/^\d{7}$/.test(sid || '') && sid.startsWith(cid))
            identities[sid] = {...skin, id:sid, kind:'skin', hero:cid};
        }
      }
    }
    window.dispatchEvent(new CustomEvent('atelier:identities-updated', {detail:result}));
  }
  function heroId(value) {
    if (value && typeof value === 'object') {
      const path = heroId(value.game_rel || value.path || '');
      return path || (/^10\d{2}$/.test(value.char_id || '') ? value.char_id :
        /^10\d{5}$/.test(value.skin_id || '') ? value.skin_id.slice(0,4) : null);
    }
    if (typeof value !== 'string') return null;
    const resolved = resolveIds(value);
    if (resolved) return /^10\d{2}$/.test(resolved.char_id) ? resolved.char_id : null;
    if (/^10\d{2}$/.test(value)) return value;
    if (Object.keys(identities).length) return null;
    const match = /^(?:Characters|VFX\/Materials\/Characters)\/(10\d{2})(?:\/(\d{7}))?(?:\/|$)/i.exec(value);
    return match && (!match[2] || match[2].startsWith(match[1])) ? match[1] : /^10\d{2}$/.test(value) ? value : null;
  }
  function load(image, sources) {
    const urls = [...new Set(sources.filter(Boolean))];
    image.onerror = () => { if (urls.length) image.src = urls.shift(); else image.remove(); };
    image.onerror(); return image;
  }
  function skinAssetId(path) {
    if (typeof path !== 'string') return null;
    const match = /^Characters\/(\d{4})\/(\d{7})(?:\/|$)/i.exec(path.replaceAll('\\', '/').replace(/^\/Game\/Marvel\//i, ''));
    return match && match[2].startsWith(match[1]) ? match[2] : null;
  }
  function fullSkinPath(id) {
    return /^\d{7}$/.test(id || '') ? '/api/catalogue/fullskin/' + id : '';
  }
  function framedFullSkin(path) {
    return /^\/api\/catalogue\/fullskin\/\d{7}$/.test(path || '') ? path + '?framing=subject' : '';
  }
  function costumeCutout(skin) {
    const path = fullSkinPath(skinAssetId(skin.path));
    return path && path === skin.fullskin ? framedFullSkin(path) : '';
  }
  function heroChip(value) {
    const id = heroId(value); if (!id) return null;
    const image = document.createElement('img'); image.className = 'hero-chip-art'; image.alt = '';
    image.dataset.heroChipId = id;
    image.decoding = 'async';
    return load(image, ['/api/catalogue/hero/'+id+'/lord', '/api/catalogue/hero/'+id+'/avatar', '/api/catalogue/thumbnail/'+id]);
  }
  function identityChip(value) {
    const path = typeof value === 'string' ? value : value?.game_rel || value?.rel_path || value?.path || '';
    if (value?.form_folder || formFolderName(path)) return null;
    const identity = describe(path), skin = identity?.skin;
    if (!skin || skin.hero_fallback || !skin.thumbnail) return heroChip(value);
    const image = document.createElement('img'); image.className = 'hero-chip-art skin-chip-art';
    image.alt = ''; image.decoding = 'async';
    return load(image, [skin.icon, skin.badge, skin.thumbnail, identity.hero?.avatar, identity.hero?.thumbnail]);
  }
  window.addEventListener('atelier:catalogue-updated', () => {
    for (const image of document.querySelectorAll('.hero-chip-art[data-hero-chip-id]')) {
      const id = image.dataset.heroChipId;
      if (heroId(id)) load(image, ['/api/catalogue/hero/'+id+'/lord', '/api/catalogue/hero/'+id+'/avatar', '/api/catalogue/thumbnail/'+id]);
    }
  });
  function bannerUrl(url) {
    return url && url.startsWith('/api/catalogue/banner/') ?
      url + (url.includes('?') ? '&' : '?') + 'sharp=1' : url;
  }
  let cornerGeneration = 0;
  function corner(path) {
    const host = document.getElementById('library-corner-art'); if (!host) return;
    const generation = ++cornerGeneration, identity = describe(path), ids = resolveIds(path), cid = heroId(path);
    host.replaceChildren(); host.hidden = true; delete host.dataset.kind;
    if (!cid) return;
    const image = new Image(); image.alt = ''; image.decoding = 'async'; image.draggable = false;
    const spray = identity?.skin?.spray || (ids?.skin_id && '/api/catalogue/spray/'+ids.skin_id);
    const sources = [spray, '/api/catalogue/hero/'+cid+'/prestige'].filter(Boolean);
    const current = () => generation === cornerGeneration;
    const next = () => {
      if (!current()) return;
      host.hidden = true;
      if (sources.length) image.src = sources.shift(); else image.remove();
    };
    image.onerror = next;
    image.onload = () => {
      if (!current()) return;
      host.dataset.kind = image.getAttribute('src').includes('/spray/') ? 'spray' : 'prestige';
      host.hidden = false;
      if (window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
        const frames = window.AtelierMotion.springs.frames(v => ({
          translate: `${((1 - v) * 14).toFixed(2)}px ${((1 - v) * 6).toFixed(2)}px`,
          scale: (0.94 + 0.06 * v).toFixed(4),
        }), {preset: 'snappy', steps: 18});
        window.AtelierMotion.animate(image, frames, {duration: 340, easing: 'linear'}, 'corner-reveal');
      }
    };
    host.append(image); next();
  }
  const banners = new WeakMap();
  function watchBanner(image) {
    const source = image.getAttribute('src');
    if (!source || banners.get(image)?.source === source) return;
    const url = new URL(source, location.href);
    if (url.origin !== location.origin || url.searchParams.has('upscale') ||
        !/^\/api\/catalogue\/(?:hero\/\d{4}\/story|banner\/\d{4}(?:\d{3})?)$/.test(url.pathname)) return;
    if (url.pathname.includes('/banner/') && url.searchParams.get('sharp') !== '1') return;
    const state = {source}; banners.set(image, state);
    const current = () => banners.get(image) === state && image.isConnected &&
      image.getAttribute('src') === source && image.getClientRects().length;
    async function check(attempt = 0) {
      if (!current()) return;
      try {
        const response = await fetch(url, {method:'HEAD', cache:'no-store', signal:AbortSignal.timeout(10000)});
        if (!current() || !response.ok) return;
        const status = response.headers.get('X-Atelier-Upscale');
        if (status === 'ready') {
          // Decode the replacement first; the original stays visible until it is ready. A sharper copy that
          // arrives while the art is on screen opens down over it from its top edge (the image swap); one that
          // was already waiting, or that lands while the art is still opening, replaces it at once so the art
          // never opens twice.
          url.searchParams.set('upscale', '4');
          const sharp = new Image();
          sharp.onload = () => {
            if (!current()) return;
            const src = url.pathname + url.search, polish = window.AtelierPolish;
            if (attempt > 0 && polish?.swapImage && !image.getAnimations?.().length) polish.swapImage(image, src);
            else image.src = src;
          };
          sharp.src = url.href;
          return;
        }
        if (status !== 'pending') return;
      } catch (_) { /* Keep the original through a temporary local connection failure. */ }
      if (attempt < 80 && current()) setTimeout(() => check(attempt + 1), 2500);
    }
    // Run after the image's own load handler has made it visible.
    setTimeout(check, 0);
  }
  document.addEventListener('load', event => {
    // The image swap's outgoing copy is decoration; only the real image is watched.
    if (event.target instanceof HTMLImageElement &&
        event.target.matches('.library-hero-art:not(.image-swap), #viewport-skin-card img:not(.image-swap)'))
      watchBanner(event.target);
  }, true);
  let trayBannerToken = 0;
  function tray(items) {
    const host = document.getElementById('mod-tray-heroes'); if (!host) return;
    const heroes = new Map();
    for (const item of items) {
      const id = heroId(item);
      if (id) {
        let entry = heroes.get(id);
        if (!entry) { entry = { name: item.char_name || id, skins: new Set() }; heroes.set(id, entry); }
        const desc = describe(item.game_rel || '');
        const sid = /^\d{7}$/.test(item.skin_id || '') ? item.skin_id : desc?.skin_id;
        if (sid && sid.startsWith(id)) entry.skins.add(sid);
      }
    }
    const activeHero = window.AtelierTrayFilters?.selectedHero?.() || '';
    const signature = JSON.stringify([...heroes].map(([id, entry]) => [id, entry.name, [...entry.skins].sort()]));
    if (host.dataset.heroes === signature) {
      host.querySelectorAll('button.tray-hero-chip').forEach(btn => {
        btn.setAttribute('aria-pressed', String(!!activeHero && btn.dataset.heroId === activeHero));
      });
      return;
    }
    host.dataset.heroes = signature; host.replaceChildren(); host.hidden = !heroes.size;
    host.classList.toggle('is-single-hero', heroes.size === 1);
    const token = ++trayBannerToken;
    for (const [id, entry] of heroes) {
      const single = heroes.size === 1;
      const chip = document.createElement(single ? 'div' : 'button');
      if (!single) chip.type = 'button';
      chip.className = 'tray-hero-chip' + (single ? ' is-static' : '');
      chip.dataset.heroId = id;
      if (!single) {
        chip.setAttribute('aria-pressed', String(!!activeHero && activeHero === id));
        chip.title = `Filter Mod tray by ${entry.name}`;
      }
      const art = heroChip(id), label = document.createElement('span'); label.textContent = entry.name;
      if (art) chip.append(art); chip.append(label);
      if (!single) chip.addEventListener('click', () => window.AtelierTrayFilters?.toggleHero(id));
      host.append(chip);
      if (heroes.size === 1 && /^\d{4}$/.test(id)) {
        const singleSkin = entry.skins.size === 1 ? [...entry.skins][0] : '';
        const sources = [
          singleSkin && bannerUrl('/api/catalogue/banner/' + singleSkin),
          bannerUrl('/api/catalogue/banner/' + id),
          '/api/catalogue/hero/' + id + '/story',
        ].filter(Boolean);
        const probe = new Image(); probe.decoding = 'async';
        const next = () => {
          if (token !== trayBannerToken || !chip.isConnected) return;
          if (!sources.length) return;
          probe.src = sources.shift();
        };
        probe.onload = () => {
          if (token !== trayBannerToken || !chip.isConnected) return;
          const loaded = probe.getAttribute('src');
          if (loaded) {
            chip.style.setProperty('--tray-banner', `url("${loaded}")`);
            chip.classList.add('has-banner');
          }
        };
        probe.onerror = next;
        next();
      }
    }
  }
  window.AtelierCatalogueArt = Object.freeze({heroId, heroChip, identityChip, resolveIds, describe,
    formFolderName, pathLabel, setIdentities, load, skinAssetId, fullSkinPath, framedFullSkin, costumeCutout, bannerUrl, corner, tray});
})();
