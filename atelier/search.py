# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Grouped, accent-insensitive search over one immutable index generation."""
import os
from pathlib import Path
import threading
from typing import NamedTuple
import unicodedata

from atelier import index
from atelier.config import _CACHE
from atelier.handlers import asset_labels
from atelier.identity import identity_tokens
from atelier.search_trigrams import TrigramIndex

_lock = threading.Lock()
_table = None
_TRIGRAM_MIN_ROWS = 20_000
_trigram_lock = threading.Lock()
_trigram_wanted = None
_trigram_ready = None
_trigram_worker = None


class _SearchTable(NamedTuple):
    assets: list
    asset_text: list
    folders: list
    folder_text: list
    entries: list
    catalogue_data: dict
    display_entries: dict
    labels: dict


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value))
                   if not unicodedata.combining(c)).lower().replace('\\', '/')


def _name_text(entry):
    return normalize(' '.join((entry.get('name') or '', *((entry.get('forms') or {}).values()))))


def _table_for(entries, catalogue_data, labels=None, display_entries=None):
    global _table
    from atelier.catalogue import catalogue
    if display_entries is None:
        display_entries = catalogue.display_entries(catalogue_data.get('entries', {}))
    if labels is None:
        labels = asset_labels.get_labels(wait=False)
    table = _table
    if (table is not None and table.entries is entries and
            table.catalogue_data is catalogue_data and table.display_entries is display_entries and
            table.labels is labels):
        return table
    with _lock:
        table = _table
        if (table is not None and table.entries is entries and
                table.catalogue_data is catalogue_data and table.display_entries is display_entries and
                table.labels is labels):
            return table
        from atelier.web.browse import _asset_label, _indexed_file_type
        assets, haystacks, folders = [], [], {}
        names = {key: _name_text(entry) for key, entry in display_entries.items()}
        def text(path, label=None):
            parts = path.split('/')
            parts.extend(key for key in identity_tokens(parts[-1]) if key in names)
            context = [names[part] for part in parts if part in names]
            context.extend(names.get(part[:4], '') for part in parts if len(part) == 7 and part in names)
            if label:
                identities = [str(label.get(field) or '') for field in ('hero_id', 'skin_id')]
                context.extend(names.get(key, '') for key in identities)
                context.extend(identities)
                context.extend(normalize(label.get(field) or '')
                               for field in ('label', 'kind', 'asset_id', 'shape_id'))
            return normalize(path) + ' ' + ' '.join(context)
        for path, *_ in entries:
            is_package = path.lower().endswith('.uasset')
            gr = path[:-7] if is_package else path
            label = _asset_label(gr, labels) if is_package else None
            kind = _indexed_file_type(os.path.basename(path), path, label)
            if kind is None:
                continue
            parent = gr.rpartition('/')[0]
            cursor = parent
            while cursor and cursor not in folders:
                folders[cursor] = cursor; cursor = cursor.rpartition('/')[0]
            # Hundreds of assets share a folder; retain one parent string rather than one per row.
            assets.append((gr, kind, folders.get(parent, '')))
            haystacks.append(text(gr, label))
        folder_rows = sorted(folders)
        table = _SearchTable(assets, haystacks, folder_rows, [text(path) for path in folder_rows],
                             entries, catalogue_data, display_entries, labels)
        # A request can wait here while another request installs a newer catalogue or game index.
        if (index._INDEX is entries and catalogue.data is catalogue_data and
                catalogue.display_entries(catalogue_data.get('entries', {})) is display_entries and
                asset_labels.get_labels(wait=False) is labels):
            _table = table
        return table


def _matches(haystacks, terms):
    if not terms:
        return []
    matches = [i for i, text in enumerate(haystacks) if terms[0] in text]
    for term in terms[1:]:
        matches = [i for i in matches if term in haystacks[i]]
    return matches


def _warm_trigrams():
    global _trigram_ready, _trigram_worker
    while True:
        with _trigram_lock:
            wanted = _trigram_wanted
            previous, _trigram_ready = _trigram_ready, None
        if previous is not None:
            previous[1].close()

        def is_current():
            with _trigram_lock:
                return _trigram_wanted is wanted and _table is wanted

        accelerator = None
        if len(wanted.asset_text) + len(wanted.folder_text) >= _TRIGRAM_MIN_ROWS:
            accelerator = TrigramIndex.build((wanted.asset_text, wanted.folder_text),
                                             Path(_CACHE) / 'search-trigrams.cache', is_current)
        with _trigram_lock:
            if _trigram_wanted is wanted:
                if accelerator is not None:
                    _trigram_ready = (wanted, accelerator)
                _trigram_worker = None
                return
        if accelerator is not None:
            accelerator.close()


def _accelerator_for(table):
    global _trigram_wanted, _trigram_worker
    with _trigram_lock:
        if _table is not table:
            return None
        if _trigram_wanted is not table:
            _trigram_wanted = table
            enough_rows = len(table.asset_text) + len(table.folder_text) >= _TRIGRAM_MIN_ROWS
            if _trigram_worker is None and (_trigram_ready is not None or enough_rows):
                _trigram_worker = threading.Thread(target=_warm_trigrams, name='search-trigrams', daemon=True)
                try:
                    _trigram_worker.start()
                except RuntimeError:
                    _trigram_worker = None
        if _trigram_ready is not None and _trigram_ready[0] is table:
            return _trigram_ready[1]
        return None


def search(query, limit=50):
    from atelier.catalogue import catalogue
    from atelier.web.browse import _asset_label, LISTED_FILE_TYPES
    try:
        limit = min(50, max(1, int(limit)))
    except (ValueError, TypeError):
        limit = 50
    terms = list(dict.fromkeys(normalize(query[:200]).split()))
    groups = {'heroes':[], 'skins':[], 'folders':[], 'assets':[]}
    totals = dict.fromkeys(groups, 0)
    if not terms:
        return {**groups, 'totals':totals, 'building':False}
    # Never wait behind the index builder or hold its lock to construct the search table.
    if index._INDEX is None and index.index_progress()['stage'] == 'indexing':
        return {**groups, 'totals':totals, 'building':True}
    with catalogue.lock:
        catalogue_data = catalogue.data
    indexed = index.ensure_index()
    labels = asset_labels.get_labels(wait=False)
    installed = asset_labels.installed_identities()
    entries = catalogue.display_entries(catalogue_data.get('entries', {}), installed=installed)
    table = _table_for(indexed, catalogue_data, labels, entries)
    accelerator = _accelerator_for(table)
    for key, entry in entries.items():
        if entry.get('kind') not in ('hero','skin'):
            continue
        kind = 'heroes' if entry['kind']=='hero' else 'skins'
        path = 'Characters/'+(key if kind=='heroes' else key[:4]+'/'+key)
        hero = entries.get(entry.get('hero')) or {}
        text = ' '.join((_name_text(entry), _name_text(hero), key, normalize(path)))
        if all(term in text for term in terms):
            totals[kind] += 1
            if len(groups[kind]) < min(limit,8):
                groups[kind].append({'name':entry.get('name') or key, 'id':key, 'path':path})
    rows = (table.asset_text, table.folder_text)
    matched_assets, matched_folders = accelerator.matches(rows, terms) if accelerator else (None, None)
    if matched_folders is None:
        matched_folders = _matches(table.folder_text, terms)
    if matched_assets is None:
        matched_assets = _matches(table.asset_text, terms)
    totals['folders'] = len(matched_folders)
    groups['folders'] = [catalogue.decorate({'type': 'folder', 'name': os.path.basename(table.folders[i]),
                                           'path': table.folders[i]}) for i in matched_folders[:min(limit, 8)]]
    totals['assets'] = len(matched_assets)
    for i in matched_assets[:limit]:
        path, kind, parent = table.assets[i]
        item = {'name': os.path.basename(path), 'game_rel': path, 'type': kind, 'parent': parent}
        if kind not in LISTED_FILE_TYPES:
            item['read_only'] = True
        groups['assets'].append(catalogue.decorate(item, asset_label=_asset_label(path, labels)))
    result = {**groups, 'totals': totals, 'building': False}
    if asset_labels.labels_pending_for(labels) or asset_labels.installed_identities() is not installed:
        result['labels_building'] = True
    return result
