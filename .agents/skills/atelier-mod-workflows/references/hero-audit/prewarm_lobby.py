"""Batch installed Lobby actor reads for a local Model Studio audit."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--data-dir', type=Path, required=True, help='The running audit server’s profile')
    parser.add_argument('--manifest', type=Path, required=True)
    args = parser.parse_args()
    ids = json.loads(args.manifest.read_text(encoding='utf-8'))
    if not isinstance(ids, list) or not all(isinstance(sid, str) and re.fullmatch(r'[0-9]{7}', sid) for sid in ids):
        parser.error('The manifest must contain a JSON list of costume IDs.')
    os.environ['ATELIER_DATA_DIR'] = str(args.data_dir.resolve())
    sys.path.insert(0, str(args.repo.resolve()))

    from atelier.handlers import gallery_scene, lobby_forms
    from atelier.index import index_lookup

    root = gallery_scene._cache_root()
    index = index_lookup()
    actors = {}
    for key, row in gallery_scene.installed_skin_index(root).items():
        sid = key.split(':', 1)[0]
        if actor := row.get('actor'):
            package = index.get(actor.casefold() + '.uasset')
            if package and package[2].casefold().rstrip('/') == 'marvel/content/marvel':
                actors.setdefault(sid, set()).add(package[0])

    class CacheMiss(Exception):
        pass

    def is_cached(sid):
        def probe(cache_root, key, _build):
            path = cache_root / (hashlib.sha256(key.encode()).hexdigest() + '.json')
            try:
                return json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as error:
                raise CacheMiss from error

        with patch.object(gallery_scene, '_cached', probe):
            try:
                lobby_forms.installed_forms(sid)
            except CacheMiss:
                return False
        return True

    read = gallery_scene._installed_documents
    remaining = [sid for sid in dict.fromkeys(ids) if not is_cached(sid)]
    print(f'{len(remaining)} costume records to prewarm', flush=True)
    for start in range(0, len(remaining), 24):
        began = time.perf_counter()
        batch = remaining[start:start + 24]
        packages = sorted({actor for sid in batch for actor in actors.get(sid, ())})
        documents = read([], optional=packages) if packages else {}

        def from_batch(paths, optional=()):
            known = {path: documents[path] for path in (*paths, *optional) if path in documents}
            required = [path for path in paths if path not in known]
            extra = [path for path in optional if path not in known]
            if required or extra:
                known.update(read(required, extra))
            return known

        warmed = 0
        with patch.object(gallery_scene, '_installed_documents', from_batch):
            for sid in batch:
                try:
                    lobby_forms.installed_forms(sid)
                    warmed += 1
                except (RuntimeError, ValueError, OSError) as error:
                    print(f'{sid} will be retried by Model Studio. {error}', flush=True)
        print(f'{warmed}/{len(batch)} costumes in {time.perf_counter() - began:.1f}s', flush=True)


if __name__ == '__main__':
    main()
