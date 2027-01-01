# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Short-lived, project-scoped replacement proofs. Nothing here enters the mod tray."""
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import shutil
from tempfile import TemporaryDirectory
from threading import RLock, Timer

from atelier import config, jobs
from atelier.storage import project_transaction, publish_project_files

_TTL = 1800
_LIMIT = 4
_lock = RLock()
_pending = {}


@dataclass
class Proof:
    root: str
    game_rel: str
    folder: TemporaryDirectory
    changes: list
    preview: str
    blend: str | None
    validation: dict
    timer: Timer | None = None
    hair_materials: object | None = None


def _remove(token):
    with _lock:
        proof = _pending.pop(token, None)
        if proof:
            proof.timer.cancel()
            proof.folder.cleanup()


def remember(root, game_rel, preview, blend, changes, validation):
    folder = TemporaryDirectory(prefix='atelier-fit-proof-', ignore_cleanup_errors=True)
    try:
        kept = []
        saved = {}
        for index, change in enumerate(changes):
            source = change['source']
            # Fixed scratch filenames never depend on uploaded names.
            name = f'{index}{Path(source).suffix}'
            if source == preview:
                name = 'preview.glb'
            elif source == blend:
                name = 'fitted.blend'
            dest = str(Path(folder.name, name))
            shutil.copyfile(source, dest)
            kept.append(dict(change, source=dest))
            saved[source] = dest
        proof = Proof(os.path.realpath(root), game_rel, folder, kept, saved[preview], saved.get(blend), validation)
        token = secrets.token_hex(24)
        timer = Timer(_TTL, _remove, args=(token,))
        timer.daemon = True
        proof.timer = timer
        with _lock:
            while len(_pending) >= _LIMIT:
                _remove(next(iter(_pending)))
            _pending[token] = proof
            timer.start()
        return token
    except BaseException:
        folder.cleanup()
        raise


@contextmanager
def use(token):
    with _lock:
        proof = _pending.get(token) if isinstance(token, str) else None
        if not proof or proof.root != os.path.realpath(config.get_import_root()):
            raise ValueError('This fit preview is no longer available. Fit the model again.')
        yield proof


def discard(token):
    with use(token):
        _remove(token)


def accept(token):
    with use(token) as proof:
        jobs.checkpoint()
        hair = proof.validation.get('hair_swap') is True
        if proof.hair_materials is not None:
            from atelier.handlers import hair_materials
            hair_materials.check(proof, recipe_only=True)
        if hair:
            from atelier.handlers.hair_swap import check_proof, _check_project
            check_proof(proof)
        with project_transaction():
            if hair:
                _check_project(proof.game_rel)
            if proof.hair_materials is not None:
                hair_materials.check(proof)
            jobs.begin_publication('Adding the reviewed replacement to the mod tray.')
            publish_project_files(proof.root, proof.changes)
        result = {'ok': True, 'game_rel': proof.game_rel, 'state': 'hair-swap' if hair else 'replacement',
                  'validation': proof.validation}
        _remove(token)
        return result


def blender_copy(token):
    with use(token) as proof:
        if not proof.blend:
            raise ValueError('Save the hair swap, then export the model to Blender from Assembly.')
        path = Path(proof.folder.name, 'Review fit in Blender.blend')
        # Save As is required to keep edits. Never pass the proof itself to Blender.
        if not path.is_file():
            shutil.copyfile(proof.blend, path)
        return str(path)
