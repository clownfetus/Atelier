# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Compact, optional SQLite candidate index for Atelier's literal substring search."""

from hashlib import sha256
from itertools import islice
import sqlite3
import threading

from atelier.storage import _atomic_bytes

_GROUPS = ('assets', 'folders')
_CANDIDATE_LIMIT = 16_384
_BATCH_SIZE = 4096
_CACHE_VERSION = b'Atelier search trigrams 1\n'


def _cache_key(groups, is_current):
    digest = sha256(_CACHE_VERSION)
    for rows in groups:
        digest.update(len(rows).to_bytes(8, 'little'))
        for start in range(0, len(rows), _BATCH_SIZE):
            if not is_current():
                return None
            for text in rows[start:start + _BATCH_SIZE]:
                encoded = text.encode('utf-8')
                digest.update(len(encoded).to_bytes(4, 'little'))
                digest.update(encoded)
    return _CACHE_VERSION + digest.digest()


def _restore(db, path, key):
    try:
        with path.open('rb') as stream:
            if stream.read(len(key)) != key:
                return False
            digest = stream.read(32)
            payload = stream.read()
        if digest == sha256(payload).digest():
            db.deserialize(payload)
            return True
    except (OSError, sqlite3.Error):
        pass
    return False


def _populate(db, groups, is_current):
    with db:
        for group, rows in zip(_GROUPS, groups):
            db.execute(f"create virtual table {group} using fts5(text, "
                       "tokenize='trigram case_sensitive 1', content='', detail=none, columnsize=0)")
            db.execute(f'create virtual table {group}_vocab using fts5vocab({group}, row)')
            numbered = enumerate(rows, start=1)
            for _ in range(0, len(rows), _BATCH_SIZE):
                if not is_current():
                    db.rollback()
                    return False
                db.executemany(f'insert into {group}(rowid, text) values (?, ?)', islice(numbered, _BATCH_SIZE))
    return True


class TrigramIndex:
    def __init__(self, db, counts):
        self._db = db
        self._counts = counts
        self._lock = threading.Lock()

    @classmethod
    def build(cls, groups, cache_path, is_current):
        if not sqlite3.threadsafety or not is_current():
            return None
        db = None
        ready = False
        try:
            db = sqlite3.connect(':memory:', check_same_thread=False)
            can_cache = hasattr(db, 'serialize') and hasattr(db, 'deserialize')
            key = _cache_key(groups, is_current) if can_cache else None
            if not is_current():
                return None
            restored = key is not None and _restore(db, cache_path, key)
            if not restored and not _populate(db, groups, is_current):
                return None
            if not is_current():
                return None
            counts = tuple(dict(db.execute(f'select term, doc from {group}_vocab')) for group in _GROUPS)
            if key is not None and not restored and is_current():
                try:
                    payload = db.serialize()
                    _atomic_bytes(cache_path, key + sha256(payload).digest() + payload)
                except (OSError, sqlite3.Error):
                    # Search can use the in-memory index when its optional cache cannot be saved.
                    pass
            ready = True
            return cls(db, counts)
        except (sqlite3.Error, UnicodeError):
            # FTS5 and its trigram tokenizer depend on the system SQLite build.
            return None
        finally:
            if db is not None and not ready:
                db.close()

    def close(self):
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def matches(self, groups, terms):
        grams = {term[i:i + 3] for term in terms for i in range(len(term) - 2)}
        if not grams or any('\0' in term for term in terms) or not self._lock.acquire(blocking=False):
            return None, None
        try:
            if self._db is None:
                return None, None
            return tuple(self._matches_group(group, rows, counts, grams, terms)
                         for group, rows, counts in zip(_GROUPS, groups, self._counts))
        except (sqlite3.Error, UnicodeError):
            return None, None
        finally:
            self._lock.release()

    def _matches_group(self, group, rows, counts, grams, terms):
        rarest = sorted(grams, key=lambda term: (counts.get(term, 0), term))
        frequency = counts.get(rarest[0], 0)
        if not frequency:
            return []
        if frequency > _CANDIDATE_LIMIT:
            return None
        # Only a candidate filter: a match needs every gram, wherever it occurs in the row.
        # The six rarest keep SQLite work bounded. Python then checks each original term.
        query = ' AND '.join('"' + gram.replace('"', '""') + '"' for gram in rarest[:6])
        cursor = self._db.execute(f'select rowid from {group} where {group} match ? order by rowid', (query,))
        candidates = (rowid - 1 for (rowid,) in cursor)
        return [index for index in candidates if all(term in rows[index] for term in terms)]
