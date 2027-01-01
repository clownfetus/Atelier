# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Bind a colour draft to the project document and resettable options the editor read."""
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
    document_key: str
    options: dict

    def preview_options(self):
        # The option stages a neutral mask without changing the MI parameters.
        return {'dye_off': True} if self.options.get('dye_off') else {}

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
        settings = project_meta.get_asset_opts(root, game_rel)
        split = settings.get('color_inten')
        options = {k: settings[k] for k in ('dye_off', 'custom_textures') if k in settings}
        if split is not None and not isinstance(split, dict):
            raise ValueError("Check this material's saved colour intensity settings.")
    source = (stock or asset_evidence.draft_revision()) if document is None else None
    record = [str(root), identity, game_rel, str(path) if path else None, document, split, source]
    document_key = sha256(json.dumps(record, sort_keys=True, allow_nan=False).encode()).hexdigest()
    key = sha256(json.dumps([document_key, options], sort_keys=True, allow_nan=False).encode()).hexdigest()
    return Revision(game_rel, key, document is not None, split, document[-1] if document else None,
                    (root, identity), document_key, options)


class OptionChange:
    """Advance only over the editor's own option change and possible first import."""

    def __init__(self, opening, document=None):
        self.opening = opening
        self.imported = (sha256(json.dumps(document, allow_nan=False).encode()).hexdigest()
                         if document is not None else None)
        self.verify = self._check if opening is not None else None
        self.started = False
        self.committed = None

    def _check(self):
        # The transaction also checks the exact old and new metadata bytes.
        if not self.started:
            self.opening.verify()
            self.started = True
            return
        current = revision(self.opening.path)
        if self.imported is None:
            if current.document_key != self.opening.document_key:
                raise ValueError(_CHANGED)
        elif (self.opening.saved or current.project != self.opening.project
              or current.document_digest != self.imported or current.intensity != self.opening.intensity):
            raise ValueError(_CHANGED)
        self.committed = current

    def result(self):
        if self.opening is None:
            return {}
        if self.committed is not None:
            try:
                self.committed.verify()
                return {"edit_revision": self.committed.key}
            except (OSError, ValueError, RuntimeError):
                pass
        return {"partial": True, "warning": "The option was saved. " + _CHANGED}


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
    return {**result, **before.preview_options(), 'edit_revision': before.key}
