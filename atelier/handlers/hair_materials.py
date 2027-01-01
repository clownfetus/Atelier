# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Transient Studio materials for a reviewed hair fit. Never stored in a mesh recipe."""
from dataclasses import dataclass, field
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
from struct import error as StructError
from subprocess import TimeoutExpired

from atelier import asset_evidence, config, index, jobs, project_meta, storage
from atelier.handlers import custom_texture, hair_swap, material, material_preview, mesh_gltf, meshfit_preview, meshreplace
from atelier.web import material_edits

_READING = object()
_CHANGED = 'The hair preview or its materials changed. Preview the hair swap again.'
_UNAVAILABLE = 'The donor material is unavailable. Check the fit using geometry only.'
_READ_ERRORS = (OSError, RuntimeError, ValueError, LookupError, TypeError, AttributeError,
                OverflowError, StructError, TimeoutExpired)


class _MissingMaterial(Exception):
    """Keep a failed parent visible instead of silently falling back to child fields."""


def _preview_stamp(path):
    if not material._ordinary_file(Path(path), host_root=Path(path).parent):
        raise ValueError(_CHANGED)
    stamp = index.file_stamp(path, Path(path).stat())
    return stamp if stamp[-1] else meshreplace.digest(path)


def _recipe(proof):
    path = Path(proof.changes[1]['source'])
    if path.parent != Path(proof.folder.name) or not material._ordinary_file(path, host_root=proof.folder.name):
        raise ValueError(_CHANGED)
    return path.read_bytes()


def _bindings(proof):
    """Match the recipe to the trusted ordered previews produced by donor_previews."""
    preview, recipe = proof.changes
    if (proof.blend or preview['source'] != proof.preview
            or Path(proof.preview).parent != Path(proof.folder.name)
            or preview['path'].replace('\\', '/') != proof.game_rel + '.mesh.glb'
            or recipe['path'].replace('\\', '/') != proof.game_rel + '.mesh.json'):
        raise ValueError(_CHANGED)
    stamp = _preview_stamp(proof.preview)
    recipe_data = _recipe(proof)
    record = json.loads(recipe_data)
    hair_swap._pair(proof.game_rel, record['donor'])
    validation = proof.validation
    bindings = record['bindings']
    names = [item['slot'] for item in validation['material_previews']]
    donors = validation['material_donors'].values()
    if (not bindings or record['version'] != 1 or record['state'] != 'hair-swap'
            or record['game_rel'] != proof.game_rel or record['validation'] != validation
            or len(names) != len(bindings) or dict(zip(names, donors, strict=True)) != bindings
            or record['preview_sha256'] != meshreplace.digest(proof.preview)):
        raise ValueError(_CHANGED)
    document = mesh_gltf._glb_document(proof.preview)
    slots = [item['name'] for item in document['materials']]
    used = {p['material'] for mesh in document['meshes'] for p in mesh['primitives']}
    if (document['asset']['extras']['atelierPreviewVersion'] != mesh_gltf.PREVIEW_VERSION
            or any(type(i) is not int or not 0 <= i < len(slots) for i in used)
            or any(slots.count(name) != 1 or slots.index(name) not in used for name in names)):
        raise ValueError(_CHANGED)
    for slot, donor in bindings.items():
        material._check_material_path(donor)
        match = hair_swap._RIM.fullmatch if slot == record.get('rim_slot') else hair_swap._HAIR.search
        if not match(Path(donor).name):
            raise ValueError(_CHANGED)
    return bindings, sha256(recipe_data).digest(), stamp


def _image(kind, name):
    """Use the same eligible PNG as Studio, including its legacy flat fallback."""
    if kind == 'custom':
        path = Path(custom_texture.store_dir(), name)
    else:
        material._check_material_path(name)
        stem = config.project_base(name)
        if not Path(stem + '.png').exists() and not Path(stem + '.json').exists():
            legacy = config.project_base_legacy(name)
            if Path(legacy + '.png').exists():
                stem = legacy
        path = Path(stem + '.png')
    if not material._ordinary_file(path):
        if kind == 'custom':
            raise ValueError(_UNAVAILABLE)
        return None
    return str(path.stat().st_mtime_ns), storage._revision(path)


@dataclass
class _Review:
    stock: tuple
    recipe_digest: bytes
    preview_stamp: tuple | str
    materials: dict = field(default_factory=dict)
    images: dict = field(default_factory=dict)

    def verify(self, proof, *, recipe_only=False):
        # No conversion or game-package reads in the publication transaction.
        if sha256(_recipe(proof)).digest() != self.recipe_digest:
            raise ValueError(_CHANGED)
        if recipe_only:
            return
        material._ordinary_file(Path(project_meta._paths(proof.root)[1]), host_root=proof.root)
        if asset_evidence.draft_revision() != self.stock or _preview_stamp(proof.preview) != self.preview_stamp:
            raise ValueError(_CHANGED)
        for donor, key in self.materials.items():
            if material_edits.revision(donor, stock=self.stock).key != key:
                raise ValueError(_CHANGED)
        for key, expected in self.images.items():
            if _image(*key) != expected:
                raise ValueError(_CHANGED)


def check(proof, *, recipe_only=False):
    """Check before reading the recipe, then recheck inputs inside the transaction."""
    try:
        if not isinstance(proof.hair_materials, _Review) or not proof.validation.get('hair_swap'):
            raise ValueError(_CHANGED)
        proof.hair_materials.verify(proof, recipe_only=recipe_only)
    except _READ_ERRORS:
        raise ValueError(_CHANGED) from None


def _resolve_materials(review, bindings, target, resolve):
    @cache
    def read(path):
        # Bracket the entire batch once, including parent-only colours and scalars.
        jobs.checkpoint()
        try:
            opening = material_edits.revision(path, stock=review.stock)
            review.materials[path] = opening.key
            return {**material.read_material(path, cache_only=True), **opening.preview_options()}
        except _READ_ERRORS:
            raise _MissingMaterial from None

    @cache
    def assignments(owner):
        return custom_texture.assignments(owner)

    @cache
    def image(kind, name):
        state = _image(kind, name)
        review.images[kind, name] = state
        return state

    @cache
    def payload(donor):
        params = read(donor)
        inputs = material_preview.preview_inputs(params, read, index.by_basename)
        versions = {}
        for slot, path in inputs.get('textures', {}).items():
            owner = inputs.get('inherited_textures', {}).get(slot, donor)
            custom = assignments(owner).get(slot)
            if custom:
                image('custom', custom['file'])
                if custom.get('hdr_file'):
                    image('custom', custom['hdr_file'])
            elif state := image('texture', path):
                versions[path] = state[0]
        row = dict(resolve(donor, params))
        if (row.get('material_error') or row.get('game_rel', donor) != donor
                or row.get('textures', {}) != inputs.get('textures', {})
                or any(row.get('tex_ver', {}).get(path) != version for path, version in versions.items())):
            raise ValueError(_UNAVAILABLE)
        row.pop('token', None)
        row.pop('edit_revision', None)
        return row

    rows = {}
    for name, donor in bindings.items():
        jobs.checkpoint()
        try:
            row = payload(donor)
        except (_MissingMaterial, *_READ_ERRORS):
            row = {'material_error': _UNAVAILABLE}
        rows[name] = {**row, 'slot_name': name, 'game_rel': donor, 'mesh_game_rel': target, 'hair_swap': True}
    return rows


def review(token, resolve):
    """Reserve a live hair proof, then release the fit lock during material reads."""
    with meshfit_preview.use(token) as proof:
        if proof.validation.get('hair_swap') is not True or proof.hair_materials is not None:
            raise ValueError(_CHANGED)
        proof.hair_materials = _READING
    try:
        material._ordinary_file(Path(project_meta._paths(proof.root)[1]), host_root=proof.root)
        bindings, digest, stamp = _bindings(proof)
        snapshot = _Review(asset_evidence.draft_revision(), digest, stamp)
        rows = _resolve_materials(snapshot, bindings, proof.game_rel, resolve)
        snapshot.verify(proof)
    except _READ_ERRORS:
        raise ValueError(_CHANGED) from None
    with meshfit_preview.use(token) as current:
        if current is not proof or current.hair_materials is not _READING:
            raise ValueError(_CHANGED)
        current.hair_materials = snapshot
    return rows
