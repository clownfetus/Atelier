# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read-only records shared by the stock readers and the material editor.

Paths are exact indexed names without the extension. The project overlay and
decisions are request-local. Neither belongs in the stock cache. A reference
is a direct import, not proof of which surface an actor selects.
"""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    path: str
    reason: str
    recovery: str


@dataclass(frozen=True, slots=True)
class Asset:
    path: str
    mount: str
    container: str
    package_id: str
    digest: str
    ext: str = ".uasset"


@dataclass(frozen=True, slots=True)
class Binding:
    form: str
    shape: str
    actor: str
    component: str
    kind: str
    mesh: str
    slot: str
    slot_index: int
    default: str
    material: str
    via: str
    # (LOD, section, original material index, remapped slot index)
    sections: tuple[tuple[int, int, int, int], ...] = ()
    proof: tuple[str, ...] = ()
    confidence: str = "unknown"


@dataclass(frozen=True, slots=True)
class Components:
    bindings: tuple[Binding, ...]
    issues: tuple[Issue, ...] = ()
    dependencies: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class References:
    path: str
    generation: str
    importers: tuple[str, ...]
    outcome: str
    issues: tuple[Issue, ...] = ()


@dataclass(frozen=True, slots=True)
class Snapshot:
    generation: str
    skin_id: str
    forms: tuple[str, ...]
    bindings: tuple[Binding, ...]
    assets: tuple[Asset, ...]
    references: tuple[References, ...]
    outcome: str
    issues: tuple[Issue, ...] = ()


# (kind, name, association, index) uses material_rebuild.parameter_values.
Parameter = tuple[str, str, str, int]


@dataclass(frozen=True, slots=True)
class MaterialInput:
    path: str
    master: str
    base_colour: str
    parameters: tuple[Parameter, ...]
    proof: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PairContext:
    """Server observations only. Selection narrows a proof, never grants it."""
    inputs: tuple[MaterialInput, ...]
    # The material and mesh tuples that passed the conservative owner check.
    owners: tuple[tuple[str, str], ...]
    mesh: str = ""
    shape: str = ""
    slot_index: int | None = None
    issues: tuple[Issue, ...] = ()


@dataclass(frozen=True, slots=True)
class PairDecision:
    action: str
    code: str
    reason: str
    target: str | None = None
    recovery: str = ""
