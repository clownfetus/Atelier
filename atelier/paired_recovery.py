# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Short-lived Undo for a reviewed material pair, including its intensity settings.

Only the server sees the original documents. Publication and restoration use
the existing project transaction. Intensity settings are saved separately,
so a receipt records what actually persisted, including a partial update.
"""
from collections import OrderedDict
from hashlib import sha256
import json
from pathlib import Path
import secrets
import tempfile
from time import monotonic

from atelier.path_safety import ordinary_location
from atelier import config, project_meta, storage


_MAX_BYTES = 8 << 20
_RECEIPTS = OrderedDict()
_CHANGED = "The pair has changed. Review both materials before making another edit."
_EXPIRED = "This save can no longer be undone here. Review the materials in the original project."


def _read(root, relative, limit=None):
    path = Path(config.project_base(relative, root))
    if not ordinary_location(path, exact=False, host_root=root):
        raise ValueError(_CHANGED)
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not path.is_file() or info.st_nlink != 1:
        raise ValueError(_CHANGED)
    with path.open("rb") as stream:
        raw = stream.read() if limit is None else stream.read(limit + 1)
    if limit is not None and len(raw) > limit:
        raise ValueError("This material is too large for paired Undo. Save one form at a time.")
    return raw


def _hash(raw):
    return None if raw is None else sha256(raw).hexdigest()


def _identity(root):
    info = Path(root).stat()
    return info.st_dev, info.st_ino


def _options(doc, paths):
    opts = (doc or {}).get("asset_opts") or {}
    if any(not isinstance(opts.get(gr, {}), dict) for gr in paths):
        raise ValueError(_CHANGED)
    return {gr: opts.get(gr, {}) for gr in paths}


def _splits(doc, paths):
    return {gr: opts.get("color_inten") for gr, opts in _options(doc, paths).items()}


def _assignment_digest(doc, owners):
    # Only a newly created owner would disappear on Undo. A later option on
    # a material we restore in place can stay attached to its original file.
    values = {gr: {k: v for k, v in opts.items() if k != "color_inten"}
              for gr, opts in _options(doc, owners).items()}
    return _hash(json.dumps(values, sort_keys=True, allow_nan=False).encode())


def _trim():
    now = monotonic()
    while _RECEIPTS:
        oldest = next(iter(_RECEIPTS.values()))
        if len(_RECEIPTS) <= 8 and oldest.expires > now:
            break
        _RECEIPTS.popitem(last=False)


class Receipt:
    """Capture only the publisher's validated files, including absent aliases."""

    def __init__(self):
        self.root = config.get_import_root()
        self.identity = _identity(self.root)
        self.expected = {}
        self.originals = {}
        self.expires = None

    def capture(self, game_rel, lobby, changes):
        self.paths = (game_rel, lobby)
        allowed = {gr + ".json" for gr in self.paths}
        allowed.update(gr.rsplit("/", 1)[-1] + ".json" for gr in self.paths)
        edited = {change["path"]: change for change in changes}
        if (not edited or len(edited) != len(changes) or not edited.keys() <= allowed
                or self.expected or game_rel.casefold() == lobby.casefold()):
            raise ValueError(_CHANGED)
        with storage.project_transaction():
            budget = _MAX_BYTES
            for name in sorted(allowed):
                raw = _read(self.root, name, budget)
                budget -= len(raw or b"")
                current = _hash(raw)
                if name in edited:
                    change = edited[name]
                    if current != change["before"]:
                        raise ValueError(_CHANGED)
                    self.originals[name] = raw
                    # publish_project_json uses these same JSON settings.
                    current = _hash(json.dumps(change["data"], allow_nan=False).encode())
                self.expected[name] = current
            self.new_owners = [gr for gr in self.paths if any(
                name in self.originals and self.originals[name] is None
                for name in (gr + ".json", gr.rsplit("/", 1)[-1] + ".json"))]
            doc = project_meta.load(self.root)
            self.assignments = _assignment_digest(doc, self.new_owners)
            self.before = _splits(doc, self.paths)
            self.after = self.before.copy()

    def expect_split(self, path, split):
        """Record only a split this request wrote and read back successfully."""
        if path not in self.paths or self.expires is not None:
            raise ValueError(_CHANGED)
        self.after[path] = split or None

    def _check_options(self, doc, *, restored=False):
        if (_splits(doc, self.paths) != (self.before if restored else self.after)
                or _assignment_digest(doc, self.new_owners) != self.assignments):
            raise ValueError(_CHANGED)

    def check_splits(self):
        self._check_options(project_meta.load(self.root))

    def check_documents(self, *, restored=False):
        if (not self.originals or config.get_import_root() != self.root
                or _identity(self.root) != self.identity):
            raise ValueError(_CHANGED)
        for name, expected in self.expected.items():
            if restored and name in self.originals:
                expected = _hash(self.originals[name])
            if _hash(_read(self.root, name, _MAX_BYTES)) != expected:
                raise ValueError(_CHANGED)

    def finish(self):
        """Issue an opaque key only after both material and metadata attempts."""
        with storage.project_transaction():
            if self.expires is not None:
                return None
            try:
                self.check_documents()
                self.check_splits()
            except (ValueError, OSError):
                return None
            key = secrets.token_urlsafe(24)
            self.expires = monotonic() + 600
            _RECEIPTS[key] = self
            _trim()
            return key

    def _metadata(self):
        relative = ".atelier/project.json"
        raw = _read(self.root, relative)
        doc = project_meta._read_document(self.root)
        if doc != (json.loads(raw) if raw is not None else None):
            raise ValueError(_CHANGED)
        self._check_options(doc)
        if self.after == self.before:
            return None
        # Merge into the latest options so a changed tray selection, palette
        # or unrelated setting survives Undo.
        doc = doc or {}
        options = doc.setdefault("asset_opts", {})
        for gr, split in self.before.items():
            opts = options.setdefault(gr, {})
            if split is not None:
                opts["color_inten"] = split
            else:
                opts.pop("color_inten", None)
            if not opts:
                options.pop(gr)
        return relative, _hash(raw), json.dumps(doc, indent=1, allow_nan=False).encode()


def restore(key):
    """Never accept client paths, document content or replacement values."""
    root = config.get_import_root()
    with storage.project_transaction():
        _trim()
        receipt = _RECEIPTS.get(key) if isinstance(key, str) else None
        if receipt is None or receipt.root != root:
            raise ValueError(_EXPIRED)
        del _RECEIPTS[key]
        receipt.check_documents()
        files = [(name, receipt.expected[name], raw) for name, raw in receipt.originals.items()]
        metadata = receipt._metadata()
        if metadata is not None:
            files.append(metadata)
        with tempfile.TemporaryDirectory(prefix="atelier-pair-undo-") as folder:
            changes = []
            for i, (name, expected, raw) in enumerate(files):
                change = {"path": name, "before": expected}
                if raw is None:
                    change["remove"] = True
                else:
                    staged = Path(folder) / str(i)
                    staged.write_bytes(raw)
                    change["source"] = staged
                changes.append(change)
            # Ambient inputs such as an absent flat alias or an unchanged
            # project.json have no transaction entry. Verify on both sides.
            restored = False

            def verify():
                nonlocal restored
                receipt.check_documents(restored=restored)
                receipt._check_options(project_meta._read_document(root), restored=restored)
                restored = True

            storage.publish_project_files(root, changes, verify=verify)
        return {"game_rel": receipt.paths[0], "lobby": receipt.paths[1]}
