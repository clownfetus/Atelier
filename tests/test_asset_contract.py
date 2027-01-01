# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic consumers of the installed asset and material proof interfaces."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from atelier.asset_records import (Asset, Binding, MaterialInput, PairContext,
                                  References, Snapshot)

_SKIN = "1001001"
_ROOT = "Characters/1001/1001001/"
_BODY = _ROOT + "Meshes/SK_Example"
_SRC = _ROOT + "Materials/MI_Outer"
_DST = _ROOT + "Materials/Lobby/MI_Cloth"
_WRONG = _ROOT + "Materials/Lobby/MI_Outer"
_TEXTURE = _ROOT + "Textures/T_Fabric"
_MASTER = "Characters/Common/Materials/M_Common_Body"
_KEY = ("vector", "BaseTint", "GlobalParameter", -1)
_FORMS = ("gameplay", "lobby")
_GEN = sha256(b"synthetic stock").hexdigest()


def surface():
    meshes = (_BODY, _BODY + "_Lobby")
    paths = (_SRC, _DST)
    slots = tuple(Binding(
        side, "0", _ROOT + ("ShowBP" if n else "ChildBP"), "Mesh1" if n else "Mesh",
        "body", mesh, "Outer_fabric", idx, mi, mi, "imports",
        ((0, idx, idx, idx),), ("actor.Mesh", "Materials[slot]", "LOD0.Sections"), "verified",
    ) for n, (side, mesh, mi, idx) in enumerate(zip(_FORMS, meshes, paths, (3, 5))))
    deps = (*meshes, *paths, _WRONG, _TEXTURE, _MASTER, *(b.actor for b in slots))
    assets = tuple(Asset(path, "Marvel/Content/Marvel/", "Test.utoc",
                         f"{n:016x}", sha256(path.encode()).hexdigest())
                   for n, path in enumerate(deps, 1))
    users = {**dict(zip(paths, ((m,) for m in meshes))), _TEXTURE: paths, _MASTER: paths}
    refs = tuple(References(p, _GEN, users.get(p, ()), "complete") for p in deps)
    snap = Snapshot(_GEN, _SKIN, _FORMS, slots, assets, refs, "complete")
    inputs = tuple(MaterialInput(p, _MASTER, _TEXTURE, (_KEY,),
                                 ("Exports[0].VectorParameterValues",)) for p in paths)
    return snap, PairContext(inputs, tuple(zip(paths, meshes)))


class Contract(unittest.TestCase):
    def test_reader_interfaces(self):
        from atelier import asset_evidence
        from atelier.handlers import costume_components
        self.assertTrue(callable(asset_evidence.generation))
        self.assertTrue(callable(asset_evidence.snapshot))
        self.assertTrue(callable(asset_evidence.references))
        self.assertTrue(callable(costume_components.stock_evidence))

    def test_slot_beats_filename(self):
        from atelier.handlers.material_pairing import resolve_pair
        snapshot, context = surface()
        decision = resolve_pair(snapshot, _SRC, context, (_KEY,))
        self.assertEqual((decision.action, decision.target), ("allow", _DST))

    def test_missing_or_ambiguous_proof_cannot_authorise_a_write(self):
        from atelier.handlers.material_pairing import resolve_pair
        stock, context = surface()
        row = stock.bindings[1]
        for bad in (replace(stock, outcome="partial"), replace(stock, bindings=()),
                    replace(stock, bindings=stock.bindings + (replace(row, material=_WRONG),)),
                    replace(stock, bindings=(stock.bindings[0], replace(row, via="name"))),
                    replace(stock, references=tuple(
                        replace(r, importers=(*r.importers, "Other/Consumer"))
                        if r.path == _DST else r for r in stock.references))):
            with self.subTest(outcome=bad.outcome, bindings=len(bad.bindings)):
                decision = resolve_pair(bad, _SRC, context, (_KEY,))
                self.assertNotEqual(decision.action, "allow")
                self.assertTrue(decision.reason)
                self.assertTrue(decision.code)


if __name__ == "__main__":
    unittest.main()
