"""Bind a colour draft to the project document and intensity split the editor read."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from atelier import asset_evidence, config, project_meta, storage
from atelier.handlers import material

_CHANGED = "The saved material changed. Reopen it to see the latest values before saving."


@dataclass(frozen=True)
class Revision:
    path: str
    key: str
    saved: bool
    intensity: dict | None
    document_digest: str | None
    project: tuple

    def verify(self, *, stock=None):
        if revision(self.path, stock=stock).key != self.key:
            raise ValueError(_CHANGED)


def revision(game_rel, *, stock=None):
    """Lightweight file stamps bind pristine drafts. Pairing also verifies package bytes."""
    if '/'.join(config.validate_game_rel(game_rel)) != game_rel:
        raise ValueError("Reopen the original material path before editing.")
    with storage.project_transaction():
        root = Path(config.get_import_root())
        info = root.stat() if root.is_dir() else None
        identity = (info.st_dev, info.st_ino) if info else None
        path = material._saved_material_path(game_rel)
        document = storage._revision(path) if path else None
        if path and not document:
            raise ValueError(_CHANGED)
        split = project_meta.get_asset_opts(root, game_rel).get('color_inten')
        if split is not None and not isinstance(split, dict):
            raise ValueError("Check this material's saved colour intensity settings.")
    source = (stock or asset_evidence.draft_revision()) if document is None else None
    record = [str(root), identity, game_rel, str(path) if path else None, document, split, source]
    digest = sha256(json.dumps(record, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return Revision(game_rel, digest, document is not None, split, document[-1] if document else None,
                    (root, identity))


def after_import(opening, document):
    """Advance the open draft only across its own first Colour ID or texture import."""
    if opening is None or document is None:
        return {}
    try:
        current = revision(opening.path)
        expected = sha256(json.dumps(document, allow_nan=False).encode()).hexdigest()
        if (not opening.saved and current.project == opening.project
                and current.document_digest == expected and current.intensity == opening.intensity):
            return {"edit_revision": current.key}
    except (OSError, ValueError, RuntimeError):
        pass
    return {"partial": True, "warning": "The option was saved. " + _CHANGED}


def option_guard(opening, document):
    """Check both sides of a settings transaction that may itself add the material."""
    if opening is None:
        return None
    if document is None:
        return opening.verify
    checked_once = False

    def check():
        nonlocal checked_once
        if not checked_once:
            opening.verify()
            checked_once = True
        elif not after_import(opening, document).get('edit_revision'):
            raise ValueError(_CHANGED)

    return check


class SingleSave:
    """Check the bytes this operation published before assigning separate metadata."""

    def __init__(self, opening):
        self.path = opening.path
        self.expected = opening.document_digest
        self.project = opening.project

    def capture(self, game_rel, lobby, changes):
        change, = changes
        if game_rel != self.path or lobby is not None or change["before"] != self.expected:
            raise ValueError(_CHANGED)
        self.expected = sha256(json.dumps(change["data"], allow_nan=False).encode()).hexdigest()

    def check_documents(self):
        root = Path(config.get_import_root())
        current_root = root.stat()
        if (root, (current_root.st_dev, current_root.st_ino)) != self.project:
            raise ValueError(_CHANGED)
        path = material._saved_material_path(self.path)
        current = storage._revision(path) if path else None
        if not current or current[-1] != self.expected:
            raise ValueError(_CHANGED)


def checked(game_rel, body):
    """A first direct edit of pristine stock can start without a recorded project value."""
    current = revision(game_rel)
    if 'edit_revision' in body or current.saved or current.intensity:
        if body.get('edit_revision') != current.key:
            raise ValueError(_CHANGED)
    return current


def read(game_rel, reader, *, stock=None):
    """The viewport can bracket its whole batch with one pair of stock stamps."""
    before = revision(game_rel, stock=stock)
    result = reader(game_rel, cache_only=True)
    before.verify(stock=stock)
    return {**result, 'edit_revision': before.key}
