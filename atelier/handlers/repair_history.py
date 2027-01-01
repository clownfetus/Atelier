# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Local receipts for verified batch outputs. A miss always means check normally."""
from hashlib import sha256
import json
import os
from pathlib import Path

from atelier import config, index, jobs, mod_archive, project_meta, storage


def _key(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _digest(path):
    digest = sha256()
    with open(path, "rb") as stream:
        while block := stream.read(1024 * 1024):
            jobs.checkpoint()
            digest.update(block)
    return digest.hexdigest()


def _location(paths):
    # Include the whole companion set, including numbered UCAS partitions.
    return _key(sorted(os.path.normcase(os.path.abspath(path)) for path in paths))


class History:
    """Only hash files at a known location, never rely on their names or dates alone."""

    def __init__(self):
        self.path = Path(config.DATA_ROOT, "_state", "batch-repairs.json")
        self.records = {}
        self.context = None
        try:
            self.context = _key([1, project_meta.current_version(), str(config.PAKS), index._utoc_key(),
                                 str(config.USMAP), _digest(config.USMAP)])
            with self.path.open("rb") as stream:
                data = json.loads(stream.read(2 * 1024 * 1024))
            if (isinstance(data, dict) and data.get("context") == self.context
                    and isinstance(data.get("records"), dict)):
                self.records = {k: v for k, v in data["records"].items()
                                if len(k) == 64 and isinstance(v, str) and len(v) == 64}
        except (OSError, TypeError, ValueError, RecursionError):
            pass

    def matches(self, package):
        if package.signed or not self.records:
            return False
        paths = [Path(package.archive)] if package.archive else list(map(Path, package.files.values()))
        expected = self.records.get(_location(paths))
        if not expected:
            return False
        try:
            return _key({path.name: _digest(path) for path in paths}) == expected
        except OSError:
            return False

    def copies(self, output, destination, rows):
        """Fingerprint private copies under their final names before making them visible."""
        receipts = []
        for row in rows:
            if not self.context or row["issues"] or not row["files"]:
                continue
            paths = [Path(name) for name in row["files"]]
            hashes = {p.name: _digest(output / p) for p in paths}
            receipts.append((destination / paths[0].parent, hashes))
        return receipts

    def remember(self, receipts):
        """Record only completed publications, never a pre-repair snapshot."""
        if not self.context or not receipts:
            return
        for destination, digests in receipts:
            location = _location(Path(destination, name) for name in digests)
            self.records.pop(location, None)
            self.records[location] = _key(digests)
        while len(self.records) > mod_archive.MAX_ENTRIES:
            self.records.pop(next(iter(self.records)))
        try:
            storage.atomic_json(self.path, {"context": self.context, "records": self.records})
        except (OSError, ValueError):
            # Forgetting a receipt must not make a completed replacement look like a failure.
            pass
