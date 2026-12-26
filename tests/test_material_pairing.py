"""Synthetic material, component and project controls. No installed game required."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_asset_contract import surface, _BODY, _DST, _KEY, _MASTER, _SKIN, _SRC, _TEXTURE, _WRONG
from atelier.asset_records import Issue


class PairResolution(unittest.TestCase):
    def setUp(self):
        self.stock, self.context = surface()
        self.a, self.b = self.stock.bindings

    def decide(self, *, source=_SRC, context=None, keys=(_KEY,), **changes):
        from atelier.handlers.material_pairing import resolve_pair
        result = resolve_pair(replace(self.stock, **changes), source, context or self.context, keys)
        if result.action != 'allow':
            self.assertTrue(result.reason and result.recovery and result.code)
        return result

    def test_lods_and_indices_can_differ_and_foreign_texture_users_do_not_write_a_texture(self):
        self.a = replace(self.a, sections=((0, 6, 3, 3), (1, 2, 3, 3)))
        refs = tuple(replace(r, importers=(*r.importers, 'Other/Consumer')) if r.path == _TEXTURE
                     else replace(r, importers=('Characters/1001/1001001/Camera/Sequence',)) if r.path == _BODY
                     else r for r in self.stock.references)
        other = Issue('slot_hidden', _WRONG, 'Hidden accessory.', 'Check the accessory.')
        result = self.decide(bindings=(self.b, self.a), references=refs, issues=(other,))
        self.assertEqual((result.action, result.target), ('allow', _DST))

    def test_each_source_and_destination_occurrence_must_be_unambiguous(self):
        for row in (self.a, self.b):
            for bad in (replace(row, slot='Other'), replace(row, slot_index=7),
                        replace(row, kind='weapon'), replace(row, shape='2'), replace(row, via='component'),
                        replace(row, default=row.material, material=_WRONG),
                        replace(row, default=_WRONG, material=_WRONG)):
                with self.subTest(extra=bad):
                    result = self.decide(bindings=(*self.stock.bindings, bad))
                    self.assertEqual((result.action, result.target), ('block', None))

    def test_an_override_or_uncertain_geometry_cannot_grant_inspection(self):
        for changes in (dict(proof=()), dict(actor=''), dict(component='Attachment'), dict(kind='weapon'),
                        dict(slot='outer_fabric'), dict(shape='1'), dict(mesh='Other/SK_Example_Lobby'),
                        dict(slot_index=True), dict(via='component'), dict(default=_WRONG),
                        dict(confidence='candidate'), dict(sections=()), dict(sections=((0, 0, 5, 3),)),
                        dict(sections=((0, 1, 5, 5), (0, 2, 5, 5))), dict(sections=((1, 1, 5, 5),))):
            with self.subTest(changes=changes):
                result = self.decide(bindings=(self.a, replace(self.b, **changes)))
                self.assertEqual((result.action, result.target), ('block', None))

    def test_selection_never_directs_or_bypasses_the_proof(self):
        exact = replace(self.context, mesh=_BODY, shape='0', slot_index=3)
        self.assertEqual(self.decide(context=exact).action, 'allow')
        for changes in (dict(mesh=_BODY.lower()), dict(slot_index=5), dict(shape='2'), dict(owners=()),
                        dict(issues=(Issue('project_slot', _SRC, 'Changed binding.', 'Check the slot.'),))):
            with self.subTest(changes=changes):
                self.assertEqual(self.decide(context=replace(exact, **changes)).action, 'block')
        for source in (_DST, _WRONG, _SRC.lower(), _SRC + '.uasset'):
            with self.subTest(source=source):
                self.assertEqual(self.decide(source=source).action, 'block')

    def test_an_incomplete_or_unaccounted_reference_cannot_grant_authority(self):
        for path in (_BODY, self.b.mesh, _SRC, _DST, _MASTER, _TEXTURE):
            for changes in (dict(generation='old'), dict(outcome='partial'), dict(
                    issues=(Issue('redirect', path, 'Uncertain.', 'Refresh.'),))):
                with self.subTest(path=path, changes=changes):
                    refs = tuple(replace(r, **changes) if r.path == path else r for r in self.stock.references)
                    self.assertEqual(self.decide(references=refs).action, 'block')
            if path not in (_MASTER, _TEXTURE):
                for user in ('Characters/1001/1001002/Meshes/SK_Other', 'Other/Unknown'):
                    with self.subTest(path=path, user=user):
                        refs = tuple(replace(r, importers=(*r.importers, user)) if r.path == path
                                     else r for r in self.stock.references)
                        self.assertEqual(self.decide(references=refs).action, 'block')
        refs = tuple(replace(r, importers=(_SRC,)) if r.path == _TEXTURE else r for r in self.stock.references)
        self.assertEqual(self.decide(references=refs).action, 'block')

    def test_asset_identity_includes_mount_case_and_winner(self):
        for path in (_BODY, _SRC, _DST, _MASTER, _TEXTURE, self.b.actor):
            for changes in (dict(mount='Other/'), dict(container='../Test.utoc'), dict(path=path.lower()),
                            dict(ext='.ubulk'), dict(digest=''), dict(package_id='not-an-id')):
                with self.subTest(path=path, changes=changes):
                    assets = tuple(replace(a, **changes) if a.path == path else a for a in self.stock.assets)
                    self.assertEqual(self.decide(assets=assets).action, 'block')
        duplicate = replace(self.stock.assets[0], container='Other.utoc')
        self.assertEqual(self.decide(assets=(*self.stock.assets, duplicate)).action, 'block')

    def test_only_known_authoritative_fields_can_transfer(self):
        a, b = self.context.inputs
        for changes in (dict(parameters=()), dict(parameters=(_KEY, _KEY)),
                        dict(parameters=(_KEY, ('vector', 'basetint', 'LayerParameter', 1))),
                        dict(parameters=(('vector', 'BaseTint', 'LayerParameter', 0),)),
                        dict(base_colour=_TEXTURE.lower()), dict(master='Other/M_Common_Body'), dict(proof=())):
            with self.subTest(changes=changes):
                self.assertEqual(self.decide(context=replace(self.context, inputs=(a, replace(b, **changes)))).action,
                                 'block')
        other = ('scalar', 'Speed', 'GlobalParameter', -1)
        both = tuple(replace(i, parameters=(_KEY, other)) for i in self.context.inputs)
        self.assertEqual(self.decide(context=replace(self.context, inputs=both), keys=(_KEY, other)).action, 'block')

    def test_shared_material_is_one_edit(self):
        result = self.decide(bindings=(self.a, replace(self.b, default=_SRC, material=_SRC)))
        self.assertEqual((result.action, result.code), ('block', 'shared'))


if __name__ == '__main__':
    unittest.main()
