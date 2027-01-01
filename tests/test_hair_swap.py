# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Project and geometry boundaries for single-form hair exchanges."""
import atexit
import json
import os
from copy import copy, deepcopy
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
temporary = tempfile.TemporaryDirectory(prefix='atelier-test-hair-')
atexit.register(temporary.cleanup)
os.environ['ATELIER_DATA_DIR'] = temporary.name
from atelier import config
from atelier.handlers import hair_strands, hair_swap as hair, meshfit_preview, meshreplace

TARGET = 'Characters/1015/1015502/Meshes/SK_1015_1015502'
DONOR = 'Characters/1015/1015800/Meshes/SK_1015_1015800'


def islands():
    points = np.arange(18, dtype='f4').reshape(6, 3)
    pairs = np.array([[1, 0], [1, 1], [0, 2], [1, 2], [1, 3], [0, 4]], '<u4')
    links = struct.pack('<6I', 4, 1, 0, 4, 3, 6) + pairs.tobytes()
    part = dict(positions=points, morph_rest=points, morph_ids=np.arange(6)+45, morph_lods=np.zeros(6),
                mat=1, bonemap=[0, 1, 2], triangles=np.array([[0, 1, 2], [3, 4, 5]], dtype='<u4'),
                global_idx=np.array([[0], [0], [1], [2], [1], [2]]), weight=np.ones((6, 1)),
                uv=np.zeros((6, 2, 2)), color=None, normal=points, tangent=points, tan_w=np.ones(6), seams=links)
    bones = [{'name':name} for name in ('Hair_05_L', 'head', 'L_brow_01')]
    return part, bones


def body(*, offset=0, strands=False):
    """Two levels with three fixed-weight vertices per section, on the same head."""
    part, bones = islands()
    surface = hair_strands.portion(part, hair_strands.strand_mask(part, bones))
    sections, parts = [], []
    for i in range(2 if strands else 1):
        ids = np.arange(3*i, 3*i+3)
        sections.append(dict(base_vertex=3*i, num_verts=3))
        parts.append(dict(surface, mat=i, morph_ids=ids, skin_source=ids))
    n = 3*len(parts)
    lod = dict(sections=sections, num_verts=n, max_bone_influences=1, variable_bones=False,
               bone_index_16=False, bone_weight_16=False, sw_esz=1, sw_cnt=2*n, sw_off=0, lookup_cnt=0)
    distant = list(parts)
    distant[-1] = dict(parts[-1], positions=parts[-1]['positions'] + offset)
    model = SimpleNamespace(materials=[dict(slot_name='Hair'), dict(slot_name='Lines')],
                            bones=[dict(name='head', translation=[0]*3, rotation=[0,0,0,1], scale=[1]*3, parent=-1)],
                            lods=[lod, lod], parts=[parts, distant], section_bonemap=lambda _: [0, 1, 2],
                            _blob=lambda _: b'\x00\xff'*n)
    return hair.Body(model, [list(range(len(parts)))]*2, {1:(0,'cut')}, [],
                     (1,'ink') if strands else None, standalone=strands)


def numbered_layers(path, *, change=None, two_roles=False):
    """Two LODs. A retained face alias uses the same MI as the smaller, first hair slot."""
    receiver = path == TARGET or two_roles
    skin = hair._identity(path)[1]
    labels = (2, 1, 3) if receiver else (1, 2)
    imports = (2, 2, 1) if receiver else (1, 2)
    prefix = f'Characters/1015/{skin}/Materials/MI_{skin}_Hair_'
    materials = [dict(slot_name=f'MI_{skin}_Hair_0{n}', pkg_idx=-m) for n, m in zip(labels, imports)]
    slots = [dict(index=i, slot=row['slot_name'], pkg_idx=row['pkg_idx'], mi=prefix+str(-row['pkg_idx']).zfill(2),
                  via='imports', gameplay_tags=[]) for i, row in enumerate(materials)]
    active = hair.meshstudio._slot_bindings(path, slots)
    if change:
        change(slots, active)
    part, bones = islands()
    for bone in bones:
        bone.update(translation=[0]*3, rotation=[0,0,0,1], scale=[1]*3, parent=-1)
    scalp = hair_strands.portion(part, hair_strands.strand_mask(part, bones))
    lods, levels = [], []
    for _ in range(2):
        sections, parts = [], []
        for i, material in enumerate(imports):
            face = receiver and i == 0
            palette = [2, 1] if face else [0, 1]
            ids = np.arange(i*3, i*3+3)
            count = 4 if material == 1 else 1
            sections.append(dict(mat=i, base_vertex=i*3, num_verts=3, num_tris=count, palette=palette))
            parts.append(dict(scalp, mat=i, bonemap=palette, morph_ids=ids, skin_source=ids,
                              global_idx=np.array([[palette[0]], [palette[0]], [1]]),
                              triangles=np.repeat(scalp['triangles'], count, axis=0)))
        levels.append(parts)
        lods.append(dict(body().model.lods[0], sections=sections, hi_prec_tangent=False,
                         num_verts=3*len(parts), sw_cnt=6*len(parts)))
    model = SimpleNamespace(materials=materials, bones=bones, lods=lods, parts=levels,
                            section_bonemap=lambda section: section['palette'],
                            _blob=lambda _: b'\x00\xff\x00\xff\x01\xff'*len(materials))
    lookup = {p.lower()+'.uasset': (p+'.uasset', 'fixture.utoc', 'Marvel/Content/Marvel/')
              for p in (path, prefix+'01', prefix+'02')}
    with (patch('atelier.index.index_lookup', return_value=lookup),
          patch.object(hair.meshedit, '_resolve_base', return_value=config.project_base(path)),
          patch.object(hair.meshsurvey, 'probe', return_value=dict(status='ok')),
          patch.object(hair.mesh, 'Mesh', return_value=model),
          patch.object(hair.mesh_lods, 'load_material_maps', return_value=[]),
          patch.object(hair.meshstudio, 'cooked_slots', return_value=slots),
          patch.object(hair.meshstudio, 'material_bindings', return_value=active)):
        return hair._load(path, donor=not receiver)


def shared_body():
    part, bones = islands()
    part.update(mat=0, morph_ids=np.arange(6))
    shared = body()
    for lod in shared.model.lods:
        lod.update(num_verts=6, sw_cnt=12)
        lod['sections'][0].update(num_verts=6)
    shared.model._blob = lambda _: bytes([0, 255, 0, 255, 1, 255, 2, 255, 1, 255, 2, 255])
    shared.model.parts = [[part], [part]]
    shared.scalp_masks = (hair_strands.scalp_mask(part, bones),)*2
    return shared


def layered_donor(*, strand_offset=0, outline_offset=0):
    """A separate strand layer and an outline shared with protected face geometry."""
    donor = body(strands=True, offset=strand_offset)
    rim, bones = islands()
    donor.rim = (2, 'outline')
    donor.rim_masks = (hair_strands.strand_mask(rim, bones),)*2
    donor.levels = [[0, 1, 2], [0, 1, 2]]
    for level, parts in enumerate(donor.model.parts):
        # An outline can fail before the picker gets to check the distant strands.
        offset = outline_offset if level == 0 else 0
        parts.append(dict(rim, mat=2, positions=rim['positions'] + offset))
    return donor


class Hair(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(config.project_context(directory.name))
        self.base = config.project_base(TARGET)
        Path(self.base).parent.mkdir(parents=True)

    def _numbered_pair(self):
        self.enterContext(patch.object(hair, '_sections', lambda model, level: list(model.parts[level])))
        verify = self.enterContext(patch.object(hair, '_verify_layers', return_value='a'*64))
        return numbered_layers(TARGET), numbered_layers(DONOR), verify

    def test_layer_mismatch_fits_the_independent_cut_and_strands_without_changing_the_original(self):
        target, donor, verify = self._numbered_pair()
        original = dict(target.roles)
        self.assertEqual(set(original), {1, 3})
        candidate = {'game_rel': DONOR, 'label': 'Other costume'}
        with (patch.object(hair, '_installed_choices', return_value={'candidates': [candidate]}),
              patch.object(hair, '_load', side_effect=[target, donor]),
              patch('atelier.handlers.texture.prefetch_exact')):
            choices = hair.choices(TARGET)
        self.assertEqual(choices['candidates'], [dict(candidate, parts=None, layers=['hair-1', 'strands'],
                                                      removes_strands=False)], choices.get('reason'))
        self.assertEqual([c.args for c in verify.call_args_list],
                         [(original[3][1], original[1][1]), (donor.roles[1][1], donor.strands[1])])
        self.assertEqual(target.roles, original)
        self.assertIsNone(target.strands)
        with patch.object(hair, '_verify_layers', side_effect=AssertionError('direct fits need no new proof')):
            self.assertIs(hair._fit_receiver(target, numbered_layers(TARGET)), target)
            self.assertEqual(hair._fitted_choice(target, numbered_layers(TARGET), [], None),
                             (None, ['hair-1', 'hair-3'], False))

    def test_layer_mismatch_requires_exact_distinct_links_and_a_proven_signature_on_each_side(self):
        target, donor, verify = self._numbered_pair()
        def disguised_alias(slots, active):
            # The original object index still aliases the strand material.
            slots[0].update(mi='Materials/MI_Unknown')
            active[0].update(game_rel='Materials/MI_Unknown')

        for change in (
            disguised_alias,
            lambda slots, active: active[0].update(mapping_via='name'),
            lambda slots, active: active[0].update(material_set_override=True),
            lambda slots, active: active[1].update(mapping_error='unknown'),
            lambda slots, active: active.append(dict(active[2])),
            lambda slots, active: active.append(dict(active[1], slot_index=42)),
            lambda slots, active: slots[2].update(gameplay_tags=['MaterialTag.Face']),
            lambda slots, active: slots[0].update(via='name'),
            lambda slots, active: active[0].update(slot_name=slots[1]['slot']),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                hair._check_fit(numbered_layers(TARGET, change=change), donor, None, [])
        with self.assertRaises(ValueError):
            hair._check_fit(target, numbered_layers(DONOR, change=lambda s, a: a[1].update(mapping_error='bad')),
                            ['hair-1'], [])
        verify.assert_not_called()
        for values in ([''], ['not a fingerprint'], ['a'*64, 'b'*63], ['a'*64, ValueError('unreadable')]):
            verify.side_effect = values
            with self.subTest(values=values), self.assertRaises(ValueError):
                hair._check_fit(target, donor, ['hair-1'], [])

    def test_layer_mismatch_requires_consistent_section_proof_at_every_lod(self):
        _, donor, verify = self._numbered_pair()
        for change in (
            lambda p: p[2].update(triangles=p[2]['triangles'][:3]),
            lambda p: p[1].update(triangles=np.repeat(p[1]['triangles'], 18, axis=0)),
            lambda p: p[1].update(bonemap=[0, 1, 2]),
            lambda p: p[1].update(global_idx=np.array([[0], [0], [0]])),
            lambda p: p[1].update(global_idx=np.array([[1], [1], [1]])),
            lambda p: p[0].update(global_idx=np.array([[0], [2], [1]])),
            lambda p: p[2].update(weight=np.array([[0.], [1.], [1.]])),
            lambda p: p[2].update(uv=np.zeros((3, 3, 2))),
            lambda p: p[1].update(color=np.zeros((3, 4))),
            lambda p: p[1].update(positions=p[1]['positions'] + [6, 0, 0]),
        ):
            target = numbered_layers(TARGET)
            change(target.model.parts[1])
            with self.subTest(change=change), self.assertRaises(ValueError):
                hair._check_fit(target, donor, ['hair-1'], [])
        for mapping in ([0, 1, 1], [0, 2, 0]):
            target = numbered_layers(TARGET)
            target.levels[1] = mapping
            with self.assertRaises(ValueError):
                hair._check_fit(target, donor, None, [])
        verify.assert_not_called()

    def test_layer_mismatch_cannot_use_an_undrawn_lock_to_qualify_head_geometry(self):
        target, donor, verify = self._numbered_pair()
        for model, slots in ((target, (1, 2)), (donor, (0, 1))):
            for slot in slots:
                part = model.model.parts[1][slot]
                # Only the unreferenced fourth vertex follows a hair joint.
                extra = {key: np.concatenate((value, value[:1])) for key, value in part.items()
                         if isinstance(value, np.ndarray) and key != 'triangles'}
                extra.update(global_idx=np.array([[1], [1], [1], [0]]), seams=bytes(8))
                with self.subTest(donor=model is donor, slot=slot), patch.dict(part, extra):
                    with self.assertRaisesRegex(ValueError, 'LOD 1'):
                        hair._fit_receiver(target, donor)
        verify.assert_not_called()

    def test_layer_mismatch_mixed_donor_needs_unbroken_seams_no_protected_weights_and_a_real_cut(self):
        target, donor, verify = self._numbered_pair()
        mixed, bones = islands()
        donor.standalone = False
        donor.masks = (hair_strands.strand_mask(mixed, bones),)*2
        for parts in donor.model.parts:
            parts[1] = deepcopy(mixed)
        self.assertEqual(hair._fitted_choice(target, donor, [], None), (None, ['hair-1', 'strands'], False))
        verify.reset_mock()
        detail = donor.model.parts[1][1]
        seam = bytearray(detail['seams'])
        struct.pack_into('<I', seam, 4, 3)
        with patch.dict(detail, seams=bytes(seam)), self.assertRaisesRegex(ValueError, 'seam.*LOD 1'):
            hair._check_fit(target, donor, ['hair-1'], [])
        weights = np.pad(detail['weight'], ((0, 0), (0, 8)))
        indices = np.pad(detail['global_idx'], ((0, 0), (0, 8)))
        weights[0, 8], indices[0, 8] = .01, 2
        with patch.dict(detail, global_idx=indices, weight=weights), self.assertRaisesRegex(
                ValueError, 'donor strands.*LOD 1'):
            hair._check_fit(target, donor, None, [])
        for changed in (dict(cut_only=True), dict(scalp_masks=donor.masks), dict(masks=()), dict(strands=None)):
            with patch.dict(vars(donor), changed), self.assertRaises(ValueError):
                hair._check_fit(target, donor, ['hair-1'], [])
        verify.assert_not_called()

    def test_layer_mismatch_retains_an_independent_verified_outline_after_rejecting_strands(self):
        target, donor, verify = self._numbered_pair()
        rim, bones = islands()
        name, path = 'MI_Rim', 'Characters/1015/1015800/Materials/MI_1015800_Rim_HeroDetails'
        donor.rim = (2, path)
        donor.rim_masks = (hair_strands.strand_mask(rim, bones),)*2
        donor.model.materials.append(dict(slot_name=name, pkg_idx=-3))
        donor.evidence['cooked'].append(dict(index=2, slot=name, pkg_idx=-3, mi=path, via='imports'))
        donor.evidence['bindings'] = hair.meshstudio._slot_bindings(DONOR, donor.evidence['cooked'])
        for mapping, parts in zip(donor.levels, donor.model.parts):
            mapping.append(2)
            parts.append(dict(rim, mat=2))
        donor.model.parts[1][1]['positions'] = donor.model.parts[1][1]['positions'] + [6, 0, 0]
        self.assertEqual(hair._fitted_choice(target, donor, [], None),
                         (['hair-1', 'outline'], ['hair-1', 'outline'], True))
        self.assertEqual(verify.call_count, 2)
        donor.evidence['bindings'][2]['preview_game_rel'] = path
        with self.assertRaises(ValueError):
            hair._check_fit(target, donor, ['hair-1'], [])

    def test_layer_mismatch_checks_both_sides_of_the_strict_maximum_against_the_fitted_cut(self):
        target, donor, _ = self._numbered_pair()
        # One vertex lies 14 cm from the old strand but 17 cm from the fitted cut.
        donor.model.parts[1][0]['positions'] = donor.model.parts[1][0]['positions'] - [3, 0, 0]
        donor.model.parts[1][1]['positions'] = donor.model.parts[1][1]['positions'].copy()
        donor.model.parts[1][1]['positions'][2, 0] += 14
        with self.assertRaisesRegex(hair.PartMismatch, 'Fine strands.*LOD 1'):
            hair._check_fit(target, donor, None, [])
        self.assertEqual(hair._fitted_choice(target, donor, [], None), (['hair-1'], ['hair-1'], True))
        target.model.parts[1][1]['positions'] = target.model.parts[1][1]['positions'].copy()
        target.model.parts[1][1]['positions'][2, 0] += 16
        with self.assertRaisesRegex(ValueError, 'LOD 1'):
            hair._check_fit(target, donor, ['hair-1'], [])

    def test_layer_mismatch_rechecks_strict_distances_and_only_suggests_a_verified_cut(self):
        target, donor, verify = self._numbered_pair()
        # Both styles have detail within 3 cm of their own scalp, 6 cm apart from each other.
        for model, sign in ((target.model, -1), (donor.model, 1)):
            detail = model.parts[1][1]
            detail['positions'] = detail['positions'] + [3 * sign, 0, 0]
        self.assertEqual(hair._fitted_choice(target, donor, [], None), (['hair-1'], ['hair-1'], True))
        self.assertEqual(verify.call_count, 2)
        with self.assertRaisesRegex(hair.PartMismatch, 'Fine strands.*LOD 1'):
            hair._fitted_choice(target, donor, [], ['hair-1', 'strands'])
        with self.assertRaises(ValueError):
            hair._check_fit(target, donor, ['strands'], [])
        for slot in (1, 2):
            with self.assertRaisesRegex(ValueError, 'Show'):
                hair._check_fit(target, donor, ['hair-1'], [dict(slot_index=slot)])
        donor.model.parts[1][0]['positions'] = donor.model.parts[1][0]['positions'] + 100
        with self.assertRaises(ValueError):
            hair._fitted_choice(target, donor, [], None)

    def _layer_rebuild(self, *, parts=None, direct=False):
        """Keep the real fit and row verification. Only the cooked mesh writer is a stand-in."""
        target, donor, verify = self._numbered_pair()
        if direct:
            donor = numbered_layers(DONOR, two_roles=True)
        cooked = copy(target.model)
        cooked.parts = deepcopy(target.model.parts)
        for lod in cooked.lods:
            lod['num_tex_coords'] = 2

        def write(level, sections, **kwargs):
            for old, new in zip(cooked.parts[level], sections, strict=True):
                old.update(new)
            return {}

        target.model.rebuild_lod = write
        self.enterContext(patch.object(hair, '_load', lambda path, **kw: {TARGET: target, DONOR: donor}[path]))
        self.enterContext(patch.object(hair_strands, 'finish_tables'))
        self.enterContext(patch.object(hair.meshsurvey, 'probe', return_value=dict(status='ok')))
        self.enterContext(patch.object(hair.mesh, 'Mesh', return_value=cooked))
        self.enterContext(patch.object(hair.meshedit, 'finish_mesh', return_value=dict(uasset=self.base+'.uasset')))
        self.enterContext(patch('atelier.handlers.meshvisibility.apply_to_staged', return_value=[]))
        _, identity, info, _ = hair.rebuild(TARGET, DONOR, str(self.root), selected=parts)
        info['material_previews'] = [dict(slot=name) for name in identity['bindings']]
        record = dict(identity, validation=info, reviewed_hidden=[], state='hair-swap')
        self._saved_preview(record, hair.mesh.material_fnames(cooked.materials))
        return target, donor, verify, cooked, hair.saved(TARGET)

    def test_layer_mismatch_rejects_one_shared_material_even_across_roles_and_case(self):
        target, donor, verify, _, record = self._layer_rebuild()
        verify.reset_mock()
        for overlap in (target.roles[3][1], target.roles[3][1].swapcase()):
            donor.strands = (1, overlap)
            donor.evidence['cooked'][1]['mi'] = donor.evidence['bindings'][1]['game_rel'] = overlap
            with self.subTest(fit=overlap), self.assertRaises(ValueError):
                hair._fit_receiver(target, donor)
            changed = deepcopy(record)
            changed['hair_layers'][1][1] = changed['bindings'][record['validation']['layer_slots'][1][1]] = overlap
            validation = changed['validation']
            validation['layer_stamp'] = hair._layer_stamp(changed, validation['layer_slots'])
            with self.subTest(preview=overlap), self.assertRaises(ValueError):
                hair.preview(TARGET, changed)
        verify.assert_not_called()

    def test_layer_mismatch_replays_sorted_json_by_reviewed_part_order(self):
        target, _, _, _, record = self._layer_rebuild()
        Path(self.base+'.mesh.json').write_text(json.dumps(record, sort_keys=True))
        saved = hair.saved(TARGET)
        self.assertNotEqual(list(saved['bindings']), list(record['bindings']))
        self.assertEqual(saved['validation']['material_previews'], record['validation']['material_previews'])
        rows = deepcopy(target.evidence['bindings'])
        hair.preview_bindings(rows)
        self.assertEqual([row.get('hair_part') for row in rows], [None, 'strands', 'cut'])
        hair.stage_saved(TARGET, str(self.root), saved)

    def _layer_layout(self):
        target, _, _, _, _ = self._layer_rebuild()
        slots = target.evidence['cooked']
        # The face and strands share an import. The original GLB reorders slots.
        emitted = [dict(slot_index=i, name=os.path.basename(slots[i]['mi'])) for i in (1, 0, 2)]
        emitted.insert(2, None)
        return target.evidence['bindings'], slots, emitted

    def test_original_hair_uses_the_exact_native_slot_and_material(self):
        rows, slots, emitted = self._layer_layout()
        with patch('atelier.import_server.mesh_material_layout', return_value=(slots, emitted)) as layout:
            hair.preview_bindings(rows)
        layout.assert_called_once_with(TARGET)
        self.assertNotIn('hair_stock_identity', rows[0])
        for index, material in ((1, 0), (2, 3)):
            self.assertEqual(rows[index]['hair_stock_identity'], dict(
                mesh=TARGET, slot_index=index, slot_name=slots[index]['slot'], stock=slots[index]['mi'],
                donor=rows[index]['game_rel'], material_index=material, name=emitted[material]['name']))

    def test_original_hair_rejects_ambiguous_or_missing_evidence_without_losing_the_swap(self):
        rows, slots, emitted = self._layer_layout()
        for layout in (None, (slots, None), (slots, emitted[1:]), (slots, [*emitted, emitted[0]]),
                       (slots, [{}]), (slots, [{'slot_index': 1}]), ([*slots, dict(slots[0], index=1)], emitted),
                       (slots, [dict(emitted[0], slot_index=True)]),
                       (slots, [dict(emitted[0], name=emitted[0]['name'].lower())]),
                       (slots, [dict(emitted[0], name=slots[1]['slot'])]),
                       *[([slots[0], dict(slots[1], **change), slots[2]], emitted) for change in (
                           dict(index=True), dict(slot=slots[0]['slot']), dict(mi=slots[2]['mi']), dict(via='name'))],
                       ([dict(slots[0], slot=slots[1]['slot'].lower()), *slots[1:]], emitted),
                       OSError(), ValueError(), RuntimeError()):
            current = deepcopy(rows)
            error = layout if isinstance(layout, Exception) else None
            with self.subTest(layout=layout), patch('atelier.import_server.mesh_material_layout',
                                                    return_value=layout, side_effect=error) as read:
                hair.preview_bindings(current)
                read.assert_called_once_with(TARGET)
                self.assertTrue(current[1]['hair_swap'])
                self.assertNotIn('hair_stock_identity', current[1])

    def test_original_hair_requires_one_direct_reviewed_preview_slot(self):
        rows, slots, emitted = self._layer_layout()
        for extra in (dict(slot_index=0), dict(_different_preview_slot=True), dict(preview_hidden=True),
                      dict(_missing_stock_slot=(3, 4)), dict(slot_name=slots[0]['slot']),
                      dict(mapping_via='name'), dict(material_set_override=True), dict(preview_game_rel=slots[2]['mi']),
                      dict(shared_slots=[{}]), dict(material_warning='unknown'), dict(mapping_error='unknown')):
            current = deepcopy(rows)
            current[1].update(extra, hair_stock_identity={'stale': True})
            with self.subTest(extra=extra), patch('atelier.import_server.mesh_material_layout', return_value=(slots, emitted)):
                hair.preview_bindings(current)
                self.assertNotIn('hair_stock_identity', current[1])
        with patch('atelier.import_server.mesh_material_layout', return_value=(slots, emitted)):
            # Rejecting a stale cut removes its index. It must still count as a duplicate.
            stale = [dict(rows[2], slot_index=1), dict(rows[1])]
            hair.preview_bindings(stale)
            self.assertNotIn('hair_stock_identity', stale[1])
            hair.preview_bindings([*rows, dict(rows[0], key='other', slot_index=1)])
        self.assertNotIn('hair_stock_identity', rows[1])

    def test_legacy_hair_does_not_look_up_original_materials(self):
        target, _, _, _, _ = self._layer_rebuild(direct=True)
        with patch('atelier.import_server.mesh_material_layout') as layout:
            rows = target.evidence['bindings']
            hair.preview_bindings(rows)
        layout.assert_not_called()
        self.assertTrue(rows[1]['hair_swap'])
        self.assertFalse(any('hair_stock_identity' in row for row in rows))

    def test_layer_mismatch_preserves_legacy_direct_roles_without_a_material_check(self):
        target, donor, verify, _, record = self._layer_rebuild(direct=True)
        self.assertEqual(record['strand_fit'], 2)
        self.assertNotIn('hair_layers', record)
        self.assertNotIn('layer_slots', record['validation'])
        self.assertEqual(record['parts'], ['hair-1', 'hair-3'])
        names = hair.mesh.material_fnames(target.model.materials)
        self.assertEqual(record['bindings'], {names[i]: donor.roles[key][1] for key, (i, _) in target.roles.items()})
        recipe = Path(self.base+'.mesh.json')
        proof = SimpleNamespace(game_rel=TARGET, changes=[{}, dict(source=recipe)], preview=self.base+'.mesh.glb',
                                validation=record['validation'])
        with (patch.object(hair.meshedit, '_resolve_base', return_value=self.base),
              patch.object(hair, '_check_layers') as check):
            hair.check_proof(proof)
            check.assert_not_called()
        for legacy in (record, {k: v for k, v in record.items() if k != 'parts'}):
            hair.preview(TARGET, legacy)
            hair.stage_saved(TARGET, str(self.root), legacy)
        with self.assertRaises(ValueError):
            hair.stage_saved(TARGET, str(self.root), dict(record, strand_fit=3))
        verify.assert_not_called()

    def test_layer_mismatch_rebuild_rechecks_both_pairs_and_preserves_the_face_alias(self):
        target, donor, verify, cooked, record = self._layer_rebuild()
        self.assertEqual(record['hair_layers'], [
            [target.roles[3][1], target.roles[1][1], 'a'*64],
            [donor.roles[1][1], donor.strands[1], 'a'*64]])
        self.assertEqual(record['strand_fit'], 3)
        names = hair.mesh.material_fnames(cooked.materials)
        self.assertEqual(record['bindings'], {names[2]: donor.roles[1][1], names[1]: donor.strands[1]})
        self.assertIsNone(record['strand_slot'])
        hair.stage_saved(TARGET, str(self.root), record)
        self.assertEqual(verify.call_count, 4)
        verify.return_value = 'b'*64
        with self.assertRaisesRegex(ValueError, 'changed'):
            hair.stage_saved(TARGET, str(self.root), record)
        verify.return_value = 'a'*64
        for mutate in (lambda r: r.pop('hair_layers'), lambda r: r.pop('parts'),
                       lambda r: r['hair_layers'].reverse(), lambda r: r.update(strand_fit=2),
                       lambda r: r['bindings'].update({names[0]: r['bindings'].pop(names[1])})):
            altered = deepcopy(record)
            mutate(altered)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                hair.stage_saved(TARGET, str(self.root), altered)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                hair.preview(TARGET, altered)
        rows = deepcopy(target.evidence['bindings'])
        hair.preview_bindings(rows)
        self.assertEqual([row.get('hair_part') for row in rows], [None, 'strands', 'cut'])
        self.assertEqual(rows[0], target.evidence['bindings'][0])
        self.assertEqual(rows[1]['hair_stock_game_rel'], rows[0]['game_rel'])
        for changed in (dict(slot_index=0), dict(game_rel=target.roles[3][1])):
            rows = deepcopy(target.evidence['bindings'])
            rows[1].update(changed)
            hair.preview_bindings(rows)
            self.assertNotIn('hair_swap', rows[1])
        # Even an internally consistent saved stamp cannot turn a face alias into the selected hair.
        for mutate in (lambda r: r['bindings'].update({names[0]: r['bindings'].pop(names[1])}),
                       lambda r: r['validation']['layer_slots'].reverse(),
                       lambda r: r['validation']['material_previews'].reverse(),
                       lambda r: r['validation']['parts'][1].update(selected=False),
                       lambda r: r.update(parts=['strands'])):
            altered = deepcopy(record)
            mutate(altered)
            review = altered['validation']
            review['layer_stamp'] = hair._layer_stamp(altered, review['layer_slots'])
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                hair.preview(TARGET, altered)

    def test_layer_mismatch_acceptance_cannot_drop_the_reviewed_material_check(self):
        target, donor, _, cooked, saved = self._layer_rebuild(parts=['hair-1'])
        self.assertTrue(any('removes' in w for w in saved['validation']['warnings']))
        self.assertEqual(set(saved['bindings'].values()), {donor.roles[1][1]})
        recipe = Path(self.base + '.mesh.json')
        proof = SimpleNamespace(game_rel=TARGET, changes=[{}, dict(source=recipe)], preview=self.base+'.mesh.glb',
                                validation=deepcopy(saved['validation']))
        with (patch.object(hair.meshedit, '_resolve_base', return_value=self.base),
              patch.object(hair, '_check_layers') as check):
            hair.check_proof(proof)
            check.assert_called_once_with(saved['hair_layers'])
            check.side_effect = ValueError('stale material')
            with self.assertRaisesRegex(ValueError, 'stale material'):
                hair.check_proof(proof)
            check.reset_mock(side_effect=True)
            for change in (lambda r: r['hair_layers'][0].reverse(),
                           lambda r: r.pop('hair_layers'),
                           lambda r: (r.pop('hair_layers'), r.update(strand_fit=2, validation={}))):
                row = deepcopy(saved)
                change(row)
                recipe.write_text(json.dumps(row))
                with self.assertRaises(ValueError):
                    hair.check_proof(proof)
            check.assert_not_called()

    def test_layer_mismatch_native_comparison_checks_transferred_weights_and_original_slots(self):
        from native_hair_swap import compare_geometry
        target, donor, _, cooked, record = self._layer_rebuild()
        args = (target, donor, cooked, set(record['parts']), record, {'validation': record['validation']})
        compare_geometry(*args)
        with patch.dict(cooked.parts[1][1], global_idx=np.array([[1], [0], [1]])), self.assertRaises(AssertionError):
            compare_geometry(*args)
        with patch.dict(cooked.parts[1][1], mat=0), self.assertRaises(AssertionError):
            compare_geometry(*args)
        with patch.dict(record['bindings'], clear=True), self.assertRaises(AssertionError):
            compare_geometry(*args)
        cooked.materials = deepcopy(cooked.materials)
        cooked.materials[0]['pkg_idx'] = -500
        with self.assertRaises(AssertionError):
            compare_geometry(*args)

    def test_exact_hero_rig_form_and_paths(self):
        hair._pair(TARGET, DONOR)
        hair._pair(TARGET+'_Lobby', DONOR+'_Lobby')
        for path in (TARGET, DONOR+'_Lobby', DONOR.replace('1015', '1031'), DONOR.replace('SK_1015_', '10152/SK_10152_'),
                     DONOR.replace('Meshes/', 'Weapons/'), DONOR+'/../file', None):
            with self.subTest(path=path), self.assertRaises(ValueError):
                hair._pair(TARGET, path)

    def test_selector_uses_installed_assets_in_the_exact_form(self):
        with patch('atelier.web.browse.char_skin_ids', return_value=['1015502','1015800','1015001']), \
                patch('atelier.index.index_lookup', return_value={DONOR.lower()+'.uasset':(DONOR+'.uasset',)}):
            self.assertEqual([r['game_rel'] for r in hair._installed_choices(TARGET)['candidates']], [DONOR])
            self.assertFalse(hair._installed_choices(TARGET+'_Lobby')['candidates'])

    def test_picker_checks_every_level_per_form_and_skips_an_unsupported_donor(self):
        blocked = DONOR.replace('1015800', '1015001')
        models = {TARGET:body(), DONOR:body(offset=100), TARGET+'_Lobby':body(), DONOR+'_Lobby':body()}
        def load(path, *, donor=False):
            if path.startswith(blocked):
                raise ValueError('Cloth')
            return models[path]
        lookup = {p.lower()+'.uasset':(p+'.uasset',) for p in [*models, blocked, blocked+'_Lobby']}
        with patch('atelier.web.browse.char_skin_ids', return_value=['1015001','1015800']), \
                patch('atelier.index.index_lookup', return_value=lookup), \
                patch('atelier.handlers.texture.prefetch_exact'), patch.object(hair, '_load', side_effect=load), \
                patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            self.assertFalse(hair.choices(TARGET)['candidates'])
            self.assertEqual([r['game_rel'] for r in hair.choices(TARGET+'_Lobby')['candidates']], [DONOR+'_Lobby'])
            self.assertIsNone(hair._matching_form(TARGET+'_Lobby', DONOR+'_Lobby', None))
            self.assertEqual(hair._matching_form(TARGET, DONOR, None)['donor'], DONOR+'_Lobby')
            with patch('atelier.handlers.meshvisibility.hidden_sections', return_value=[dict(slot_index=0)]):
                self.assertFalse(hair.choices(TARGET+'_Lobby')['candidates'])
                self.assertIsNone(hair._matching_form(TARGET, DONOR, None))

    def test_picker_offers_a_verified_main_cut_when_only_strands_fail(self):
        models = {TARGET:body(strands=True), DONOR:body(offset=100, strands=True)}
        with patch('atelier.web.browse.char_skin_ids', return_value=['1015800']), \
                patch('atelier.index.index_lookup', return_value={DONOR.lower()+'.uasset':(DONOR+'.uasset',)}), \
                patch('atelier.handlers.texture.prefetch_exact'), patch.object(hair, '_load', side_effect=lambda p, **kw: models[p]), \
                patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            candidate, = hair.choices(TARGET)['candidates']
            self.assertEqual(candidate['parts'], ['hair-1'])
            models[DONOR].model.parts[1][0] = models[DONOR].model.parts[1][1]
            self.assertFalse(hair.choices(TARGET)['candidates'])

    def test_picker_keeps_the_other_detail_when_only_one_layer_fails(self):
        base = body(strands=True)
        for strands, outline, expected in (
                (0, 0, None),
                (0, 100, ['hair-1', 'strands']),
                (100, 0, ['hair-1', 'outline']),
                (100, 100, ['hair-1'])):
            donor = layered_donor(strand_offset=strands, outline_offset=outline)
            installed = {'candidates': [{'game_rel': DONOR, 'label': 'Layered style'}]}
            with (self.subTest(strands=strands, outline=outline),
                  patch.object(hair, '_installed_choices', return_value=installed),
                  patch('atelier.handlers.texture.prefetch_exact'),
                  patch.object(hair, '_load', side_effect=[base, donor]),
                  patch.object(hair, '_sections', lambda model, level: list(model.parts[level]))):
                candidate, = hair.choices(TARGET)['candidates']
                self.assertEqual(candidate['parts'], expected)
                self.assertEqual(candidate['layers'], expected or ['hair-1', 'strands', 'outline'])
                self.assertEqual(candidate['removes_strands'], 'strands' not in candidate['layers'])

    def test_picker_does_not_recommend_distant_strands_after_outline_failure(self):
        base = body(strands=True)
        with patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            for offset in (6, 20):
                donor = layered_donor(outline_offset=100)
                detail = donor.model.parts[1][1]
                detail['positions'] = detail['positions'].copy()
                if offset == 20:
                    detail['positions'][2, 0] += offset
                else:
                    detail['positions'] += offset
                with self.subTest(offset=offset):
                    self.assertEqual(hair._fitted_choice(base, donor, [], None),
                                     (['hair-1'], ['hair-1'], True))

    def test_picker_describes_cut_only_styles_and_strand_only_recovery(self):
        base = body(strands=True)
        with patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            parts, layers, removed = hair._fitted_choice(base, body(), [], None)
            self.assertEqual((parts, layers, removed), (None, ['hair-1'], True))
            self.assertEqual(hair._fitted_choice(body(), body(), [], None), (None, ['hair-1'], False))
            with self.assertRaisesRegex(hair.PartMismatch, 'Fine strands.*LOD 1.*main hair'):
                hair._fitted_choice(base, layered_donor(strand_offset=100), [], ['strands'])

    def test_picker_preserves_explicit_parts_and_rechecks_the_cut_after_a_detail_fails(self):
        base, donor = body(strands=True), layered_donor(outline_offset=100)
        with patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            selected = ['hair-1', 'strands', 'outline']
            with self.assertRaisesRegex(hair.PartMismatch, 'Hair outline.*LOD 0'):
                hair._suggest_parts(base, donor, [], selected)
            self.assertEqual(selected, ['hair-1', 'strands', 'outline'])
            cut = donor.model.parts[1][0]
            donor.model.parts[1][0] = dict(cut, positions=cut['positions'] + 100)
            with self.assertRaisesRegex(hair.PartMismatch, 'Main hair.*LOD 1'):
                hair._suggest_parts(base, donor, [])

    def test_second_form_screens_just_the_requested_layers_before_prefetching_alternatives(self):
        other = DONOR.replace('1015800', '1015001')
        rows = [{'game_rel': path, 'label': path} for path in (other, DONOR)]
        base, style = body(), body()
        def installed(path):
            return {'candidates': list(rows)}

        with (patch.object(hair, '_installed_choices', side_effect=installed),
              patch('atelier.handlers.texture.prefetch_exact') as prefetch,
              patch.object(hair, '_load', side_effect=lambda p, **kw: base if p == TARGET else style) as load,
              patch.object(hair, '_fitted_choice', return_value=(['hair-1'], ['hair-1'], False)) as fit):
            result = hair.choices(TARGET, preferred=DONOR, selected=['hair-1'], match_first=True)
            self.assertEqual(result['checked'], 1)
            self.assertTrue(result['more_styles'])
            self.assertEqual([r['game_rel'] for r in result['candidates']], [DONOR])
            prefetch.assert_called_once_with([DONOR])
            self.assertEqual([call.args[0] for call in load.call_args_list], [TARGET, DONOR])
            fit.assert_called_once_with(base, style, [], ['hair-1'])

            # A refused or absent style cannot silently substitute another donor.
            fit.side_effect = [ValueError('Missing fine strands at LOD 1.'), (None, ['hair-1'], False)]
            prefetch.reset_mock()
            refused = hair.choices(TARGET, preferred=DONOR, selected=['hair-1', 'strands'], match_first=True)
            self.assertEqual(refused['checked'], 2)
            self.assertFalse(refused.get('more_styles'))
            self.assertEqual(refused['reason'], 'Missing fine strands at LOD 1.')
            self.assertEqual([r['game_rel'] for r in refused['candidates']], [other])
            self.assertEqual([call.args[0] for call in prefetch.call_args_list], [[DONOR], [other]])
            load.reset_mock()
            fit.side_effect = None
            fit.reset_mock()
            absent = DONOR.replace('1015800', '1015999')
            result = hair.choices(TARGET, preferred=absent, selected=['strands'], match_first=True)
            self.assertEqual(result['checked'], 2)
            self.assertFalse(result.get('more_styles'))
            self.assertTrue(all(call.args[0] != absent for call in load.call_args_list))
            self.assertTrue(all(call.args[3] is None for call in fit.call_args_list))

    def test_picker_and_preview_preserve_the_failed_donor_layer_and_first_bad_lod(self):
        blocked, good = DONOR.replace('1015800', '1015001'), DONOR.replace('1015800', '1015002')
        models = {TARGET: body(), DONOR: body(offset=100), good: body()}
        models[TARGET].model.lods[0]['hi_prec_tangent'] = False
        models[TARGET].model.rebuild_lod = lambda *args, **kwargs: {}

        def load(path, *, donor=False):
            if path == blocked:
                raise ValueError('This body uses cloth simulation.')
            return models[path]

        lookup = {p.lower()+'.uasset': (p+'.uasset',) for p in [*models, blocked]}
        with (patch('atelier.web.browse.char_skin_ids', return_value=['1015001', '1015800', '1015002']),
              patch('atelier.index.index_lookup', return_value=lookup),
              patch('atelier.handlers.texture.prefetch_exact'), patch.object(hair, '_load', side_effect=load),
              patch.object(hair, '_sections', lambda model, level: list(model.parts[level]))):
            result = hair.choices(TARGET, preferred=DONOR)
            self.assertEqual([row['game_rel'] for row in result['candidates']], [good])
            self.assertRegex(result.get('reason', ''), 'Main hair.*LOD 1.*too far')
            self.assertIn('cloth', result['blocked'][0]['reason'])
            self.assertEqual(result['blocked'][1]['game_rel'], DONOR)
            with self.assertRaisesRegex(ValueError, 'Main hair.*LOD 1.*too far'):
                hair.preview_selection(TARGET, DONOR)
            self.assertFalse(hair.saved(TARGET))

    def test_find_fit_reports_the_first_failed_preview_and_no_token(self):
        rows = [dict(game_rel=DONOR, label='First', parts=None),
                dict(game_rel=DONOR+'_Lobby', label='Next', parts=None)]
        with (patch.object(hair, 'choices', return_value=dict(candidates=rows)),
              patch.object(hair, 'prepare', side_effect=[ValueError('Invalid weights.'), ValueError('Second.')]),
              self.assertRaisesRegex(ValueError, 'First.*Invalid weights')):
            hair.find_fit(TARGET)

    def test_follow_up_can_check_just_the_requested_details_without_offering_an_unfit_cut(self):
        target, donor = TARGET+'_Lobby', DONOR+'_Lobby'
        models = {target:body(strands=True), donor:body(strands=True)}
        cut = models[donor].model.parts[0][0]
        models[donor].model.parts[0][0] = dict(cut, positions=cut['positions']+100)
        with patch('atelier.web.browse.char_skin_ids', return_value=['1015800']), \
                patch('atelier.index.index_lookup', return_value={p.lower()+'.uasset':(p+'.uasset',) for p in models}), \
                patch('atelier.handlers.texture.prefetch_exact'), patch.object(hair, '_load', side_effect=lambda p, **kw: models[p]), \
                patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            self.assertFalse(hair.choices(target)['candidates'])
            self.assertIsNotNone(hair._matching_form(TARGET, DONOR, ['strands']))
            selection = hair.choices(target, preferred=donor, selected=['strands'])
            self.assertEqual(selection['candidates'][0]['parts'], ['strands'])
            self.assertEqual(selection['candidates'][0]['layers'], ['strands'])
            self.assertFalse(selection['candidates'][0]['removes_strands'])
            self.assertFalse(hair.choices(target, preferred=DONOR, selected=['strands'])['candidates'])

    def test_unsupported_target_stops_before_donors_and_hidden_hair_explains_recovery(self):
        with patch('atelier.web.browse.char_skin_ids', return_value=['1015800']), \
                patch('atelier.index.index_lookup', return_value={DONOR.lower()+'.uasset':(DONOR+'.uasset',)}), \
                patch('atelier.handlers.texture.prefetch_exact') as prefetch, \
                patch.object(hair, '_load', side_effect=[ValueError('Cloth'), body()]):
            self.assertEqual(hair.choices(TARGET)['reason'], 'Cloth')
            with patch('atelier.handlers.meshvisibility.hidden_sections', return_value=[dict(slot_index=0)]):
                self.assertIn('Show', hair.choices(TARGET)['reason'])
            prefetch.assert_not_called()

    def test_other_form_requires_both_exact_installed_bodies(self):
        lobby = [path+'_Lobby' for path in (TARGET, DONOR)]
        lookup = {path.lower()+'.uasset':(path+'.uasset',) for path in (TARGET, DONOR, *lobby)}
        with patch('atelier.index.index_lookup', return_value=lookup):
            self.assertEqual(hair._other_form(TARGET, DONOR),
                             dict(game_rel=lobby[0], donor=lobby[1], form='Lobby'))
            self.assertEqual(hair._other_form(*lobby), dict(game_rel=TARGET, donor=DONOR, form='Gameplay'))
            lookup[lobby[1].lower()+'.uasset'] = (lobby[1].lower()+'.uasset',)
            self.assertIsNone(hair._other_form(TARGET, DONOR))
            del lookup[lobby[0].lower()+'.uasset']
            self.assertIsNone(hair._other_form(TARGET, DONOR))

    def test_lobby_precision_exception_does_not_enable_cloth_or_missing_data(self):
        report = dict(status='unsupported', unsupported=['high_precision_tangent'], lods=[dict(blob='uexp')])
        hair._check_layout(report, TARGET)
        for changes in (dict(unsupported=['cloth','high_precision_tangent']), dict(status='error'),
                        dict(lods=[dict(blob='missing')]), dict(unsupported=['bone_weight_16'])):
            with self.assertRaises(ValueError):
                hair._check_layout({**report, **changes}, TARGET)
        with self.assertRaisesRegex(ValueError, 'Lobby.*cloth'):
            hair._check_layout(dict(report, unsupported=['cloth']), TARGET+'_Lobby')

    def test_invalid_detail_or_form_identifies_the_failed_check(self):
        with self.assertRaisesRegex(ValueError, 'Gameplay.*Lobby'):
            hair._pair(TARGET, DONOR+'_Lobby')
        with self.assertRaisesRegex(ValueError, 'LOD 1'):
            hair._check_layout(dict(status='ok', lods=[dict(blob='uexp'), dict(blob='missing')]), DONOR)
        with self.assertRaisesRegex(ValueError, '16-bit'):
            hair._check_layout(dict(status='unsupported', unsupported=['bone_weight_16']), DONOR)
        with self.assertRaisesRegex(ValueError, 'LOD 1'):
            hair._check_layout(dict(status='ok', lod_count=2, lods=[dict(blob='uexp')]), DONOR)

    def test_load_rejects_missing_remaps_and_unindexed_hair_before_fitting(self):
        layer = 'Characters/1015/1015800/Materials/MI_1015800_Hair_01'
        lookup = {DONOR.lower()+'.uasset': (DONOR+'.uasset', 'hero.utoc', 'Marvel/Content/Marvel/')}
        fixture = body()
        for lod in fixture.model.lods:
            lod['sections'][0]['mat'] = 0
        report = dict(status='ok', lod_count=2, lods=[dict(blob='uexp'), dict(blob='uexp')])
        with (patch('atelier.index.index_lookup', return_value=lookup),
              patch.object(hair.meshedit, '_resolve_base', return_value=self.base),
              patch.object(hair.meshsurvey, 'probe', return_value=report),
              patch.object(hair.mesh, 'Mesh', return_value=fixture.model),
              patch.object(hair.mesh_lods, 'load_material_maps', return_value=[[], [4]]) as maps,
              patch.object(hair, '_roles', return_value=({1: (0, layer)}, None, False, [], None, False))):
            with self.assertRaisesRegex(ValueError, 'LOD 1.*material'):
                hair._load(DONOR, donor=True)
            maps.return_value = [[]]
            with self.assertRaisesRegex(ValueError, 'material map'):
                hair._load(DONOR, donor=True)
            maps.return_value = [[], []]
            with self.assertRaisesRegex(ValueError, 'MI_1015800_Hair_01'):
                hair._load(DONOR, donor=True)
            lookup[layer.lower()+'.uasset'] = (layer+'.uasset', 'hero.utoc', 'Marvel/Content/Marvel/')
            self.assertEqual(hair._load(DONOR, donor=True).levels, [[0], [0]])

    def test_part_selection_cannot_target_other_slots_or_save_a_failed_fit(self):
        model = SimpleNamespace(materials=[dict(slot_name=name, slot_name_number=0)
                                          for name in ('Hair', 'Brows', 'Rim')])
        target = hair.Body(model, [[0,1,2]], {1:(0,'cut')}, [], (1,'face'), rim=(2,'body'))
        donor = hair.Body(model, [[0,1,2]], {1:(0,'cut2')}, [], (1,'ink'), rim=(2,'edge'))
        options, roles, slots, touched, layers, extras = hair._layer_plan(target, donor, None)
        self.assertTrue(all(option['selected'] for option in options))
        self.assertEqual(slots, {0:'cut2', 3:'ink', 4:'edge'})
        self.assertEqual(len(extras), 2)
        _, roles, slots, touched, layers, extras = hair._layer_plan(target, donor, ['hair-1'])
        self.assertEqual((roles, slots, touched, extras), ([1], {0:'cut2'}, {0,1,2}, []))
        self.assertEqual([layer[2] for layer in layers], [None,None])
        _, roles, slots, touched, layers, extras = hair._layer_plan(target, donor, ['outline'])
        self.assertEqual((roles, slots, touched), ([], {3:'edge'}, {2,3}))
        for invalid in ([], 'strands', ['strands']*2, ['face'], [1], [None], [['outline']]):
            with self.subTest(parts=invalid), self.assertRaises(ValueError):
                hair._layer_plan(target, donor, invalid)
        with patch.object(hair, 'prepare', side_effect=hair.PartMismatch('Too far.', options, 'hair-1')):
            result = hair.preview_selection(TARGET, DONOR)
            self.assertFalse(result['ok'])
            self.assertNotIn('fit_token', result)
            self.assertEqual(result['retry_parts'], options)

    def test_missing_layer_on_other_form_explains_how_to_preview_its_parts(self):
        lobby = SimpleNamespace(roles={1: (0, 'cut')}, strands=None, rim=(2, 'edge'), cut_only=False)
        with self.assertRaisesRegex(ValueError, 'unavailable.*Preview hair'):
            hair.part_choices(lobby, ['hair-1', 'strands'])
        self.assertEqual([row['id'] for row in hair.part_choices(lobby)], ['hair-1', 'outline'])

    def test_graft_preserves_complex_exports_and_only_changes_the_material_address(self):
        import base64
        from subprocess import CompletedProcess
        from atelier.handlers import mesh, meshgraft
        header = Path(self.base + '.uasset')
        asset = header.with_suffix('.uexp')
        header.write_bytes(b'header')
        raw = b'morph..!' + struct.pack('<i', -2) + b'mesh' + b'\xc1\x83\x2a\x9e'
        asset.write_bytes(raw)
        doc = {'ObjectVersionUE5':'DATA_RESOURCES', 'NameMap':['None'],
               'Exports':[dict(SerialOffset=6, SerialSize=8, Data=None, CreateBeforeSerializationDependencies=[-2]),
                          dict(SerialOffset=14, SerialSize=8, Extras='invalid typed data',
                               CreateBeforeSerializationDependencies=[-2])],
               'DependsMap':[[-2], [-2]],
               'Imports':[dict(ObjectName='/Game/Marvel/A', OuterIndex=0), dict(ObjectName='A', OuterIndex=-1)]}
        output = None
        def tool(args):
            if args[0] == 'to_json':
                Path(args[3], header.stem+'.json').write_text(json.dumps(doc))
            else:
                loaded = json.loads(Path(args[1]).read_text())
                self.assertEqual(len(loaded['Imports']),4)
                self.assertEqual(loaded['Exports'][0]['CreateBeforeSerializationDependencies'], [-2])
                self.assertEqual(loaded['Exports'][1]['CreateBeforeSerializationDependencies'], [-2, -4])
                self.assertEqual(loaded['DependsMap'], [[-2], [-2, -4]])
                self.assertEqual(b''.join(base64.b64decode(e['Data']) for e in loaded['Exports']),raw[:-4])
                target = Path(args[2])
                target.write_bytes(b'new header')
                if output is not None:
                    target.with_suffix('.uexp').write_bytes(output)
            return CompletedProcess(args, 0)
        with patch.object(meshgraft, 'uat', side_effect=tool), patch.object(meshgraft, '_verify_donor'), \
                patch.object(mesh, 'find_name_table',return_value=(0,[])), \
                patch.object(mesh, 'find_extras',return_value={'materials':[]}), \
                patch.object(mesh, 'resolve_materials',return_value=[dict(slot_name='Hair',pkg_idx=-2,pkg_off=8)]):
            for output in (None, raw[:-1]+b'!'):
                with self.assertRaisesRegex(RuntimeError,'preserve'):
                    meshgraft.repoint(self.base,{'Hair':'Characters/B'},verbose=False)
                self.assertEqual(asset.read_bytes(),raw)
                self.assertEqual(header.read_bytes(),b'header')
            output = raw
            meshgraft.repoint(self.base,{'Hair':'Characters/B'},verbose=False)
            self.assertEqual(asset.read_bytes(),raw[:8]+struct.pack('<i',-4)+raw[12:])

    def test_cut_and_strands_using_one_material_share_a_single_load_dependency(self):
        from subprocess import CompletedProcess
        from atelier.handlers import mesh, meshgraft
        header = Path(self.base+'.uasset')
        header.write_bytes(b'header')
        asset = header.with_suffix('.uexp')
        raw = struct.pack('<ii', -2, -4) + b'\xc1\x83\x2a\x9e'
        asset.write_bytes(raw)
        doc = {'ObjectVersionUE5':'DATA_RESOURCES', 'NameMap':['None'],
               'Exports':[dict(SerialOffset=6, SerialSize=8, CreateBeforeSerializationDependencies=[-2, -4])],
               'DependsMap':[[-2,-4]],
               'Imports':[dict(ObjectName='/Game/Marvel/A', OuterIndex=0), dict(ObjectName='A', OuterIndex=-1),
                          dict(ObjectName='/Game/Marvel/B', OuterIndex=0), dict(ObjectName='B', OuterIndex=-3)]}
        written = {}
        def tool(args):
            if args[0] == 'to_json':
                Path(args[3], header.stem+'.json').write_text(json.dumps(doc))
            else:
                written.update(json.loads(Path(args[1]).read_text()))
                Path(args[2]).write_bytes(b'output')
                Path(args[2]).with_suffix('.uexp').write_bytes(raw)
            return CompletedProcess(args, 0)
        materials = [dict(slot_name='Cut', pkg_idx=-2, pkg_off=0), dict(slot_name='Lines', pkg_idx=-4, pkg_off=4)]
        with patch.object(meshgraft, 'uat', side_effect=tool), patch.object(meshgraft, '_verify_donor'), \
                patch.object(mesh, 'find_name_table', return_value=(0,[])), \
                patch.object(mesh, 'find_extras', return_value={'materials':[]}), \
                patch.object(mesh, 'resolve_materials', return_value=materials):
            meshgraft.repoint(self.base, {'Cut':'Characters/Shared', 'Lines':'Characters/Shared'},
                              verbose=False, unique_names=True)
        self.assertEqual(struct.unpack_from('<ii', asset.read_bytes()), (-6, -6))
        self.assertEqual(len(written['Imports']), 6)
        self.assertEqual(written['Exports'][0]['CreateBeforeSerializationDependencies'], [-2, -4, -6])
        self.assertEqual(written['DependsMap'], [[-2, -4, -6]])

    def test_readback_rejects_donor_linked_only_to_an_unrelated_export(self):
        from subprocess import CompletedProcess
        from atelier.handlers import mesh, meshgraft
        header = Path(self.base + '.uasset')
        header.write_bytes(b'header')
        header.with_suffix('.uexp').write_bytes(b'morph..!' + struct.pack('<i', -2) + b'mesh')
        doc = {'Exports':[dict(SerialOffset=6, SerialSize=8, CreateBeforeSerializationDependencies=[-2]),
                          dict(SerialOffset=14, SerialSize=8, CreateBeforeSerializationDependencies=[])],
               'Imports':[dict(ObjectName='/Game/Marvel/Characters/B', OuterIndex=0),
                          dict(ObjectName='B', OuterIndex=-1)]}
        def tool(args):
            Path(args[3], header.stem+'.json').write_text(json.dumps(doc))
            return CompletedProcess(args, 0)
        with patch.object(meshgraft, 'uat', side_effect=tool), \
                patch.object(mesh, 'skeletal_name_table', return_value=(0, [])), \
                patch.object(mesh, 'find_extras', return_value={'materials':[]}), \
                patch.object(mesh, 'resolve_materials',return_value=[dict(slot_name='Hair',pkg_idx=-2,pkg_off=8)]):
            with self.assertRaisesRegex(RuntimeError, 'dependenc'):
                meshgraft.verify_repoints(header, {'Hair':'Characters/B'})
            doc['Exports'][1]['CreateBeforeSerializationDependencies'].append(-2)
            meshgraft.verify_repoints(header, {'Hair':'Characters/B'})

    def test_bad_trailing_export_never_partially_rewrites_the_document(self):
        from atelier.unreal_exports import preserve_export_bytes
        header = Path(self.base + '.uasset')
        header.write_bytes(b'header')
        header.with_suffix('.uexp').write_bytes(b'abcdefgh\xc1\x83\x2a\x9e')
        doc = {'ObjectVersionUE5':'DATA_RESOURCES','Exports':[dict(SerialOffset=6,SerialSize=4),
                                                            dict(SerialOffset=10,SerialSize=5)]}
        original = json.dumps(doc)
        with self.assertRaises(RuntimeError):
            preserve_export_bytes(doc, header)
        self.assertEqual(json.dumps(doc),original)

    def test_find_a_fit_only_returns_the_first_valid_preview_and_respects_cancellation(self):
        rows = [dict(game_rel=str(i), label=str(i), parts=['hair-1'] if i == 1 else None) for i in range(3)]
        with patch.object(hair, 'choices', return_value=dict(candidates=rows)), \
                patch.object(hair, 'prepare', side_effect=[ValueError('mixed'), {'fit_token':'checked'}]) as trial:
            self.assertEqual(hair.find_fit(TARGET), {'fit_token':'checked'})
            self.assertEqual(trial.call_count, 2)
            trial.assert_called_with(TARGET, '1', ['hair-1'])
            trial.side_effect = hair.jobs.Cancelled()
            with self.assertRaises(hair.jobs.Cancelled):
                hair.find_fit(TARGET)
            self.assertEqual(trial.call_count, 3)
            self.assertFalse(hair.saved(TARGET))

    def test_separates_loose_strands_without_taking_brows_or_touching_face_uvs(self):
        part, bones = islands()
        mask = hair_strands.strand_mask(part, bones)
        np.testing.assert_array_equal(mask, [True]*3+[False]*3)
        face = hair_strands.portion(part, ~mask)
        np.testing.assert_array_equal(face['triangles'], [[0, 1, 2]])
        np.testing.assert_array_equal(face['skin_source'], [48, 49, 50])
        np.testing.assert_array_equal(face['uv'], part['uv'][3:])
        pairs = np.array([[1, 0], [1, 1], [0, 2]], '<u4')
        self.assertEqual(face['seams'], struct.pack('<4I', 2, 1, 0, 3)+pairs.tobytes())
        self.assertEqual(len(part['positions']), 6)

    def test_facial_influence_outside_preview_limit_and_joined_islands_block_exchange(self):
        part, bones = islands()
        part['global_idx'] = np.repeat(part['global_idx'], 12, axis=1)
        part['weight'] = np.repeat(part['weight'], 12, axis=1)
        part['global_idx'][0, 11] = 2
        with self.assertRaisesRegex(ValueError, 'share geometry'):
            hair_strands.strand_mask(part, bones)
        part['weight'][0, 11] = 0
        self.assertEqual(hair_strands.strand_mask(part, bones).sum(), 3)
        part['triangles'][0, 1] = 3
        with self.assertRaisesRegex(ValueError, 'share geometry'):
            hair_strands.strand_mask(part, bones)

    def test_lobby_shared_hair_root_keeps_the_entire_facial_island(self):
        part, bones = islands()
        bones[1]['name'] = 'Hair_800_Root'
        bones[2]['name'] = 'FACIAL_L_EyelashesUpperA1'
        np.testing.assert_array_equal(hair_strands.strand_mask(part, bones), [True]*3+[False]*3)
        part['triangles'][0, 1] = 3
        with self.assertRaisesRegex(ValueError, 'share geometry'):
            hair_strands.strand_mask(part, bones)

    def test_head_only_ink_needs_a_full_island_near_hair_and_away_from_brows(self):
        part, bones = islands()
        main = {'positions':part['positions'][:3].copy()}
        reference = hair_strands.references(main, part, bones)
        part['global_idx'][:] = 1
        # Brow triangles can lose their original bone assignment at low detail.
        self.assertFalse(hair_strands.strand_mask(part, bones).any())
        np.testing.assert_array_equal(hair_strands.strand_mask(part, bones, reference), [True]*3+[False]*3)
        part['positions'][0] = part['positions'][-1]
        self.assertFalse(hair_strands.strand_mask(part, bones, reference).any())

    def test_neck_support_and_numbered_slots_do_not_match_facial_hair(self):
        for name in ('MI_1031313_Hair_02_1', 'MI_Hair02_3', 'MI_Hair_Line'):
            self.assertIsNotNone(hair._HAIR.search(name))
        self.assertFalse(hair._HAIR.search('MI_FacialHair_01'))
        self.assertFalse(hair._scalp_bones(['head', 'FacialHair_1011300_M01']))
        self.assertFalse(hair._scalp_bones(['head', 'Hair_301_B02', 'FACIAL_L_EyelashesUpper']))
        self.assertTrue(hair._scalp_bones(['head', 'HairA3_l', 'neck_02']))
        self.assertTrue(hair._scalp_bones(['head', 'L_HairD1_800_Jnt', 'R_HairH5_800_Jnt']))
        self.assertFalse(hair._scalp_bones(['head', 'L_HairDecoration_800_Jnt']))
        part, bones = islands()
        bones[1]['name'] = 'neck_02'
        np.testing.assert_array_equal(hair_strands.strand_mask(part, bones), [True]*3+[False]*3)

    def test_numbered_locks_are_recognised_in_both_scalp_and_mixed_layers(self):
        part, bones = islands()
        for name in ('longhair_316_f', 'BackHair_501_L2', 'backhair_500_c_03', 'HairMain8'):
            with self.subTest(name=name):
                self.assertTrue(hair._scalp_bones(['head', name]))
                bones[0]['name'] = name
                np.testing.assert_array_equal(hair_strands.strand_mask(part, bones), [True]*3+[False]*3)
                self.assertFalse(hair._scalp_bones(['head', name, 'L_brow_01']))
        for name in ('BackHair_501_Ribbon', 'LongHair_316_face', 'FacialHairMain1', 'HairMain8_ctrl'):
            self.assertFalse(hair._scalp_bones(['head', name]))

    def test_imported_rim_and_detail_aliases_still_require_verified_bindings(self):
        path = 'Characters/1029/1029500/Meshes/10290/SK_10290_1029500_Lobby'
        material = 'MI_1029500_MK_Rim_HeroDetails'
        slots = [dict(index=i, slot=label, mi=mi, via='imports') for i, (label, mi) in enumerate([
            ('MI_1029500_Hair_01', 'MI_1029500_Hair_01'),
            ('MI_1029500_HairCup', 'MI_1029500_Hair_02'),
            ('MI_Rim', material)])]
        bindings = [dict(slot_index=s['index'], mapping_via='imports', game_rel=s['mi']) for s in slots]
        model = SimpleNamespace(materials=[dict(slot_name=s['slot']) for s in slots],
                                lods=[dict(sections=[dict(num_tris=n) for n in (6000, 200, 100)])],
                                section_bonemap=lambda _: [0], bones=[dict(name='Hair_05_L')])
        with patch.object(hair.meshstudio, 'cooked_slots', return_value=slots), \
                patch.object(hair.meshstudio, 'material_bindings', return_value=bindings):
            roles, detail, standalone, _, rim, shared = hair._roles(model, path, [[0, 1, 2]])
            self.assertFalse(shared)
            self.assertEqual(roles, {1:(0, 'MI_1029500_Hair_01')})
            self.assertEqual(detail, (1, 'MI_1029500_Hair_02'))
            self.assertTrue(standalone)
            self.assertEqual(rim, (2, material))
            for index in (1, 2):
                with self.subTest(index=index), patch.dict(bindings[index], material_set_override=True):
                    with self.assertRaises(ValueError):
                        hair._roles(model, path, [[0, 1, 2]])
            slots[2]['mi'] = bindings[2]['game_rel'] = 'MI_1029500_Equipment_Rim_HeroDetails'
            with self.assertRaisesRegex(ValueError, 'uncertain'):
                hair._roles(model, path, [[0, 1, 2]])

    def test_a_graft_record_is_an_existing_edit_even_without_a_blend(self):
        Path(self.base+'.graft.json').write_text('{"slots":{}}')
        with self.assertRaisesRegex(ValueError, 'own model edit'):
            hair._check_project(TARGET)

    def test_original_strands_are_removed_once_at_their_actual_levels(self):
        part, bones = islands()
        body = hair.Body(None, [[2], [1], [2]], {}, [], (2, 'MI_Lines'))
        body.masks = (hair_strands.strand_mask(part, bones), None, np.ones(6, dtype=bool))
        parts = [part]
        self.assertIsNone(hair._lines(body, 1, parts))
        taken = hair._lines(body, 0, parts)
        hair._remove_lines(body, 0, parts)
        np.testing.assert_array_equal(taken['positions'], part['positions'][:3])
        np.testing.assert_array_equal(parts[0]['positions'], part['positions'][3:])
        parts = [part]
        hair._remove_lines(body, 2, parts)
        self.assertFalse(parts[0]['triangles'].any())
        self.assertTrue(part['triangles'].any())

    def test_shared_scalp_requires_complete_islands_including_seams_and_all_influences(self):
        part, bones = islands()
        np.testing.assert_array_equal(hair_strands.scalp_mask(part, bones), [True]*3+[False]*3)
        # The duplicate table connects the first lock to a brow across a UV seam.
        bridge = bytearray(part['seams'])
        struct.pack_into('<I', bridge, 4, 3)
        for compromised in (
                dict(seams=bytes(bridge)),
                dict(triangles=np.array([[0,1,2], [2,3,4], [3,4,5]])),
                dict(global_idx=np.array([[1],[1],[1],[2],[1],[2]])),
                dict(global_idx=np.array([[0],[0],[1],[1],[1],[1]])),
                dict(global_idx=np.column_stack((part['global_idx'], [2,1,1,1,1,1])),
                     weight=np.tile([.99,.01], (6,1)))):
            with self.subTest(fields=tuple(compromised)), self.assertRaises(ValueError):
                hair_strands.scalp_mask(dict(part, **compromised), bones)

    def test_only_tiny_head_bound_pieces_entirely_against_the_cut_can_follow_it(self):
        part, bones = islands()
        # One detached detail among 100 triangles, next to the proven locks.
        part.update(triangles=np.array([[0,1,2]]*98+[[3,4,5], [6,7,8]]),
                    global_idx=np.vstack((part['global_idx'], [[1],[1],[1]])),
                    weight=np.ones((9,1)), seams=struct.pack('<II', 0, 0))
        part['positions'] = np.vstack((part['positions'], part['positions'][:3]+.05))
        expected = [True]*3+[False]*3+[True]*3
        np.testing.assert_array_equal(hair_strands.scalp_mask(part,bones), expected)
        # A broad face triangle can cross the detail even when all three
        # protected vertices are far away.
        crossing = part['positions'].copy()
        crossing[3:6] = crossing[7]+[[-5,-5,0], [5,-5,0], [0,5,0]]
        with self.assertRaises(ValueError):
            hair_strands.scalp_mask(dict(part, positions=crossing),bones)
        # A loose vertex alone cannot prove that a piece belongs to the cut.
        loose = part['triangles'].copy()
        loose[-1] = [6,7,7]
        with self.assertRaises(ValueError):
            hair_strands.scalp_mask(dict(part, triangles=loose),bones)
        for destination in (part['positions'][5], part['positions'][2]+.3):
            moved = part['positions'].copy()
            moved[-1] = destination
            with self.assertRaises(ValueError):
                hair_strands.scalp_mask(dict(part, positions=moved),bones)
        for name in ('neck_01','Hair_001_Root'):
            with self.assertRaises(ValueError):
                hair_strands.scalp_mask(part,[bones[0],dict(name=name),bones[2]])
        with self.assertRaises(ValueError):
            hair_strands.scalp_mask(dict(part,triangles=part['triangles'][1:]),bones)
        part['positions'][3:6] = part['positions'][:3]+.1
        with self.assertRaises(ValueError):
            hair_strands.scalp_mask(part,bones)

    def test_hari_locks_need_whole_joint_names_and_never_override_ear_weights(self):
        part,bones = islands()
        for name in ('hari_001_J3', 'Hari_003_A1'):
            bones[0]['name'] = name
            np.testing.assert_array_equal(hair_strands.scalp_mask(part,bones), [True]*3+[False]*3)
        for name in ('Hari', 'Ear_hari_001_A3', 'hari_001_Ear1', 'hari_003_A1_fx'):
            self.assertIsNone(hair._HAIR_BONE.search(name))
        bones[2]['name'] = 'Ear_001_A2'
        part['global_idx'][2] = 2
        with self.assertRaises(ValueError):
            hair_strands.scalp_mask(part,bones)

    def test_nape_support_requires_a_neck_chain_and_only_trace_spine_weight(self):
        names = ['spine_05','neck_01','neck_02','head','hari_001_K1','jaw']
        bones = [dict(name=n, parent=i-1) for i,n in enumerate(names)]
        part = dict(global_idx=np.array([[4,3],[1,0],[2,3]]),
                    weight=np.array([[1,0],[.99,.01],[.9,.1]]))
        self.assertTrue(hair_strands.nape_support(part,bones))
        for joints,weights in (([1,0],[.8,.2]),([3,0],[.99,.01]),([1,5],[.99,.01])):
            changed = dict(global_idx=part['global_idx'].copy(),weight=part['weight'].copy())
            changed['global_idx'][1] = joints
            changed['weight'][1] = weights
            self.assertFalse(hair_strands.nape_support(changed,bones))
        bones[2]['parent'] = 0
        self.assertFalse(hair_strands.nape_support(part,bones))

    def test_joined_details_can_only_donate_an_explicit_independent_main_cut(self):
        target, donor = body(strands=True), body(strands=True)
        donor.cut_only = True
        with patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            self.assertEqual(hair._suggest_parts(target,donor,[]), ['hair-1'])
            self.assertEqual([r['id'] for r in hair.part_choices(donor,['hair-1'])], ['hair-1'])
            for bad in (None, ['strands'], ['hair-1','strands'], ['outline']):
                with self.assertRaises(ValueError):
                    hair._check_fit(target,donor,bad,[])
            with self.assertRaises(ValueError):
                hair._check_fit(donor,target,['hair-1'],[])
            with self.assertRaises(ValueError):
                hair._suggest_parts(target,donor,[dict(slot_index=0)])
            donor.model.parts[1][0] = dict(donor.model.parts[1][0],
                                            positions=donor.model.parts[1][0]['positions']+100)
            with self.assertRaises(ValueError):
                hair._suggest_parts(target,donor,[])

    def test_only_joined_details_allow_a_donor_fallback_and_all_cut_levels_must_pass(self):
        donor = body(strands=True)
        donor.standalone = False
        part,bones = islands()
        donor.model.bones = bones
        mixed = dict(part, triangles=np.array([[0,1,3],[3,4,5]]))
        for level in donor.model.parts:
            level[1] = mixed
        with patch.object(hair, '_sections', lambda model, i: list(model.parts[i])):
            with self.assertRaisesRegex(ValueError,'share geometry'):
                hair._prepare_details(donor,donor=False)
            hair._prepare_details(donor,donor=True)
            self.assertTrue(donor.cut_only)
            donor.model.parts[1][0] = mixed
            with self.assertRaises(ValueError):
                hair._prepare_details(donor,donor=True)
            with patch.object(hair,'_strand_masks',side_effect=ValueError('Bad seams')), \
                    self.assertRaisesRegex(ValueError,'Bad seams'):
                hair._prepare_details(donor,donor=True)

    def test_joined_face_seams_preclude_mixed_detail_on_both_sides(self):
        for outline in (False, True):
            donor = layered_donor(outline_offset=100)
            part, donor.model.bones = islands()
            for bone in donor.model.bones:
                bone.update(translation=[0]*3, rotation=[0,0,0,1], scale=[1]*3, parent=-1)
            donor.standalone = outline
            slot = 2 if outline else 1
            seam = bytearray(part['seams'])
            struct.pack_into('<I', seam, 4, 3)
            donor.model.parts[0][slot] = part
            donor.model.parts[1][slot] = dict(part, seams=bytes(seam))
            with self.subTest(outline=outline), patch.object(hair, '_sections', lambda m, i: list(m.parts[i])):
                with self.assertRaisesRegex(hair_strands.JoinedGeometry, 'seam.*LOD 1'):
                    hair._prepare_details(donor, donor=False)
                hair._prepare_details(donor, donor=True)
                self.assertTrue(donor.cut_only)
                self.assertEqual(hair._suggest_parts(body(strands=True), donor, []), ['hair-1'])

    def test_shared_strand_size_is_checked_after_excluding_face_triangles(self):
        base = shared_body()
        base.strands = (1,'ink')
        part,bones = islands()
        base.model.bones = bones
        main = dict(part,triangles=np.array([[0,1,2]]*6+[[3,4,5]]))
        detail = dict(part,triangles=np.array([[0,1,2]]+[[3,4,5]]*5))
        base.levels = [[0,1],[0,1]]
        with patch.object(hair, '_sections', return_value=[main,detail]):
            masks = hair._strand_masks(base)
            np.testing.assert_array_equal(masks[0], [True]*3+[False]*3)
            detail['triangles'][1] = [0,1,2]
            with self.assertRaises(ValueError):
                hair._strand_masks(base)

    def test_shared_cut_requires_matching_numbered_imports_and_no_face_tag(self):
        labels = ['MI_1015502_Hair_02', 'MI_1015502_Hair_01']
        slots = [dict(index=i, slot=name, mi='Materials/'+name, via='imports') for i,name in enumerate(labels)]
        bindings = [dict(slot_index=s['index'], mapping_via='imports', game_rel=s['mi']) for s in slots]
        model = SimpleNamespace(materials=[dict(slot_name=label) for label in labels],
                                lods=[dict(sections=[dict(num_tris=n) for n in (100, 800)])],
                                section_bonemap=lambda _: [0, 1], bones=[dict(name='Hair_05_L'), dict(name='l_brow')])
        with patch.object(hair.meshstudio, 'cooked_slots', return_value=slots), \
                patch.object(hair.meshstudio, 'material_bindings', return_value=bindings):
            roles, detail, _, _, _, shared = hair._roles(model, TARGET, [[0, 1]])
            self.assertTrue(shared)
            self.assertEqual(roles[1][0], 1)
            self.assertEqual(detail[0], 0)
            with patch.dict(slots[1], gameplay_tags=['MaterialTag.眉毛']), self.assertRaises(ValueError):
                hair._roles(model, TARGET, [[0, 1]])
            with patch.dict(bindings[1], material_set_override=True), self.assertRaises(ValueError):
                hair._roles(model, TARGET, [[0, 1]])
            with patch.dict(slots[1], mi='Materials/MI_Other_Hair_01'), \
                    patch.dict(bindings[1], game_rel='Materials/MI_Other_Hair_01'), self.assertRaises(ValueError):
                hair._roles(model, TARGET, [[0, 1]])

    def test_seam_can_prove_a_head_only_island_belongs_to_the_cut(self):
        part, bones = islands()
        part['triangles'] = np.array([[0,1,2], [3,4,5], [6,7,8]])
        part['positions'] = np.zeros((9,3))
        part['global_idx'] = np.vstack((part['global_idx'], [[1],[1],[1]]))
        part['weight'] = np.ones((9,1))
        part['seams'] = struct.pack('<II', 0, 0)
        with self.assertRaises(ValueError):
            hair_strands.scalp_mask(part, bones)
        table = [(1,0)] + [(0,1)]*5 + [(1,1),(0,2),(0,2)]
        part['seams'] = struct.pack('<4I', 2, 6, 0, 9)+np.asarray(table,'<u4').tobytes()
        np.testing.assert_array_equal(hair_strands.scalp_mask(part, bones), [True]*3+[False]*3+[True]*3)

    def test_saved_shared_cut_only_binds_the_appended_hair_slot(self):
        base, donor = shared_body(), body()
        material = 'Characters/1015/1015800/Materials/MI_1015800_Hair_01'
        donor.roles[1] = (0, material)
        _, _, slots, _, _, extras = hair._fit_plan(base, donor, None, [])
        names = hair.mesh.material_fnames([*base.model.materials, *extras])
        cut = names[len(base.model.materials)]
        record = dict(game_rel=TARGET, donor=DONOR, cut_slot=cut,
                      bindings={names[i]: path for i, path in slots.items()})
        record['bindings']['Unrelated'] = material
        self._saved_preview(record, names)
        cooked = [dict(index=i, slot=label, mi='original', via='imports') for i, label in enumerate(names[:-1])]
        with patch('atelier.import_server.mesh_material_layout', return_value=(cooked, None)):
            face, hair_slot, unknown = hair.meshstudio.preview_bindings(
                TARGET, [dict(key=name, name=name) for name in (names[0], cut, 'Unrelated')])
        self.assertIn('mapping_error', hair_slot)
        hair.preview_bindings([face, hair_slot, unknown])
        self.assertEqual(face['game_rel'], 'original')
        self.assertEqual(hair_slot.get('game_rel'), material)
        self.assertTrue(hair_slot['hair_swap'])
        self.assertNotIn('mapping_error', hair_slot)
        self.assertNotIn('slot_index', hair_slot)
        self.assertNotIn('hair_strands', hair_slot)
        self.assertEqual(hair_slot.get('hair_part'), 'cut')
        self.assertNotIn('game_rel', unknown)
        self.assertIn('mapping_error', unknown)

    def _saved_preview(self, record, names, used=None):
        """Write only the header and material table used by a reviewed GLB preview."""
        target = config.project_base(record['game_rel'])
        header = json.dumps(dict(
            asset={'extras': {'atelierPreviewVersion': hair.mesh.PREVIEW_VERSION}},
            materials=[{'name': name} for name in names],
            meshes=[{'primitives': [{'material': i} for i in (range(len(names)) if used is None else used)]}],
        )).encode()
        header += b' ' * (-len(header) % 4)
        path = Path(target + '.mesh.glb')
        path.write_bytes(struct.pack('<4sIII4s', b'glTF', 2, 20 + len(header), len(header), b'JSON') + header)
        Path(target + '.mesh.json').write_text(json.dumps(dict(
            record, state='hair-swap', preview_sha256=meshreplace.digest(path))), encoding='utf-8')

    def _strand_fixture(self, lobby=False):
        target = TARGET + ('_Lobby' if lobby else '')
        donor = DONOR + ('_Lobby' if lobby else '')
        prefix = 'Characters/1015/1015502/Materials/' + ('Lobby/' if lobby else '')
        cut, face = 'MI_1015502_Hair_01', 'MI_1015502_Hair_02'
        names = ['MI_Part_' + str(i) for i in range(13 if lobby else 11)]
        names[5 if lobby else 10] = cut
        names[6 if lobby else 7] = face
        slots = [dict(index=i, slot=name, mi=prefix+name, via='imports') for i, name in enumerate(names)]
        names.append(face+'_0')
        links = {key:(prefix+src).replace('1015502', '1015800') for key, src in ((cut, cut), (names[-1], face))}
        record = dict(game_rel=target, donor=donor, bindings=links, strand_slot=names[-1])
        self._saved_preview(record, names)
        return record, names, slots

    def test_saved_strands_keep_target_and_donor_identity_per_form(self):
        for lobby in (False, True):
            record, names, slots = self._strand_fixture(lobby)
            target = record['game_rel']
            cut, face, strands = (5, 6, 13) if lobby else (10, 7, 11)
            request = [dict(key=f'{target}::{i}', name=names[i], material_index=i) for i in (strands, face, cut)]
            with self.subTest(lobby=lobby), patch('atelier.import_server.mesh_material_layout', return_value=(slots, None)):
                rows = hair.meshstudio.preview_bindings(target, request)
                hair.preview_bindings(rows)
                added, kept, replaced = rows
                self.assertEqual(kept['game_rel'], slots[face]['mi'])
                self.assertNotIn('hair_swap', kept)
                self.assertNotIn('hair_part', kept)
                self.assertEqual(replaced['game_rel'], record['bindings'][names[cut]])
                self.assertEqual(replaced.get('hair_stock_game_rel'), slots[cut]['mi'])
                self.assertEqual(replaced.get('hair_part'), 'cut')
                self.assertNotIn('hair_added', replaced)
                self.assertEqual(replaced['slot_index'], cut)
                self.assertEqual(added.get('game_rel'), record['bindings'][names[strands]])
                self.assertTrue(added.get('hair_added') and added.get('hair_strands'))
                self.assertEqual(added.get('hair_part'), 'strands')
                self.assertNotIn('slot_index', added)
                self.assertNotIn('hair_stock_game_rel', added)
                self.assertNotIn('mapping_error', added)
                hair.preview_bindings(rows)
                self.assertEqual(replaced['hair_stock_game_rel'], slots[cut]['mi'])

    def test_reader_failure_and_stale_stock_table_cannot_claim_strands(self):
        record, names, slots = self._strand_fixture()
        request = [dict(key='strands', name=names[-1], material_index=11)]
        with (patch('atelier.import_server.available', return_value=True),
              patch('atelier.import_server.mesh_material_layout', side_effect=ValueError('reader unavailable')),
              patch('atelier.paths.skin_entries', return_value=[]),
              patch('atelier.handlers.costume_components.installed_components', return_value=[])):
            rows = list(hair.meshstudio.material_bindings('1015502', [dict(game_rel=TARGET, slots=request)]))
        self.assertIn('reader unavailable', rows[0]['mapping_error'])
        hair.preview_bindings(rows)
        self.assertIn('reader unavailable', rows[0]['mapping_error'])
        self.assertNotIn('hair_swap', rows[0])
        for table in (slots[:-1], slots + [dict(index=11, slot=names[-1], mi=slots[7]['mi'], via='imports')]):
            with self.subTest(length=len(table)), patch('atelier.import_server.mesh_material_layout', return_value=(table, None)):
                rows = hair.meshstudio.preview_bindings(TARGET, request)
                hair.preview_bindings(rows)
                self.assertIn('mapping_error', rows[0])
                self.assertNotIn('hair_stock_game_rel', rows[0])
                self.assertNotIn('hair_added', rows[0])

    def test_added_layers_cannot_use_request_order_or_cross_project_boundaries(self):
        record, names, slots = self._strand_fixture()
        record['cut_slot'] = 'MI_1015502_Hair_01_0'
        record['rim_slot'] = 'MI_Rim_0'
        record['bindings'][record['cut_slot']] = record['bindings'].pop(names[10])
        record['bindings'][record['rim_slot']] = 'Characters/1015/1015800/Materials/MI_1015800_Rim_HeroDetails'
        names.insert(11, record['cut_slot'])
        names.append(record['rim_slot'])
        self._saved_preview(record, names)
        requested = [dict(key=str(i), name=names[i], material_index=i) for i in (13, 12, 11)]
        with patch('atelier.import_server.mesh_material_layout', return_value=(slots, None)):
            rows = hair.meshstudio.preview_bindings(TARGET, requested)
            elsewhere = hair.meshstudio.preview_bindings(TARGET, requested)
        with tempfile.TemporaryDirectory() as project, config.project_context(project):
            self.assertFalse(hair.preview_bindings(elsewhere))
            self.assertTrue(all('mapping_error' in row and 'hair_swap' not in row for row in elsewhere))
        layers = hair.preview_bindings(rows)
        self.assertEqual(set(layers), {'main cut', 'loose strands', 'outline'})
        self.assertEqual([row.get('hair_part') for row in rows], ['outline', 'strands', 'cut'])
        for row in rows:
            self.assertEqual(row.get('game_rel'), record['bindings'][row['slot_name']])
            self.assertTrue(row.get('hair_added'))
            self.assertNotIn('hair_stock_game_rel', row)
            self.assertNotIn('slot_index', row)
            self.assertNotIn('_missing_stock_slot', row)

    def test_reused_strands_need_the_reviewed_part_and_exact_binding(self):
        record, names, slots = self._strand_fixture()
        added = names.pop()
        # Only this reviewed standalone example uses the existing second hair slot.
        record['strand_slot'] = None
        record['bindings'][names[7]] = record['bindings'].pop(added)
        record['parts'] = ['hair-1', 'strands']
        record['validation'] = dict(
            parts=[dict(id=key, selected=True) for key in record['parts']],
            material_previews=[dict(slot=names[10]), dict(slot=names[7])], strand_triangles=[12])

        def resolve():
            self._saved_preview(record, names)
            with patch('atelier.import_server.mesh_material_layout', return_value=(slots, None)):
                rows = hair.meshstudio.preview_bindings(
                    TARGET, [dict(key=str(i), name=names[i], material_index=i) for i in (7, 10)])
            hair.preview_bindings(rows)
            self.assertTrue(all('hair_added' not in row for row in rows))
            self.assertEqual([row['hair_stock_game_rel'] for row in rows], [slots[7]['mi'], slots[10]['mi']])
            return [row.get('hair_part') for row in rows]

        self.assertEqual(resolve(), ['strands', 'cut'])
        record['validation']['material_previews'][0]['slot'] = names[7]
        self.assertEqual(resolve(), ['hair', 'hair'])
        record['validation']['material_previews'][0]['slot'] = names[10]
        record['validation']['parts'][1]['selected'] = False
        self.assertEqual(resolve(), ['hair', 'hair'])

    def test_saved_strands_cannot_override_failed_or_duplicate_identity(self):
        record, names, slots = self._strand_fixture()
        strand = dict(key='strands', name=names[-1], material_index=11)
        for requested in ([dict(strand, cooked_slot_index=7)], [dict(strand, material_index=7)],
                          [dict(strand, material_index=None)], [strand, dict(strand, key='copy')],
                          [strand, dict(strand, name=names[7], material_index=7)],
                          [strand, dict(strand, name=names[7], key='face')]):
            with self.subTest(requested=requested), patch('atelier.import_server.mesh_material_layout', return_value=(slots, None)):
                rows = hair.meshstudio.preview_bindings(TARGET, requested)
                self.assertIn('mapping_error', rows[0])
                hair.preview_bindings(rows)
                self.assertIn('mapping_error', rows[0])
                self.assertNotIn('game_rel', rows[0])
                self.assertNotIn('hair_added', rows[0])

    def test_saved_strands_require_a_unique_used_glb_name(self):
        record, names, slots = self._strand_fixture()
        for header, used in ((names + [names[-1]], None), (names, range(11)), (names[:-1] + ['Stale'], None)):
            self._saved_preview(record, header, used)
            with self.subTest(header=header, used=used), patch('atelier.import_server.mesh_material_layout', return_value=(slots, None)):
                rows = hair.meshstudio.preview_bindings(TARGET, [dict(key='strand', name=names[-1])])
                hair.preview_bindings(rows)
                self.assertIn('mapping_error', rows[0])
                self.assertNotIn('hair_swap', rows[0])

    def test_saved_cut_refuses_a_stale_preview_identity_or_duplicate_row(self):
        _, names, slots = self._strand_fixture()
        cut = dict(key='cut', name=names[10], material_index=10)
        face = dict(key='face', name=names[7], material_index=7)
        for request in ([dict(cut, material_index=7)], [cut, dict(cut, key='copy')], [cut, dict(face, key='cut')]):
            with self.subTest(request=request), patch('atelier.import_server.mesh_material_layout', return_value=(slots, None)):
                rows = hair.meshstudio.preview_bindings(TARGET, request)
                hair.preview_bindings(rows)
                for row in rows:
                    self.assertIn('mapping_error', row)
                    self.assertNotIn('hair_stock_game_rel', row)
                    self.assertNotIn('game_rel', row)
                    self.assertNotIn('slot_index', row)
        # Other preview exporters can reorder materials. Do not apply this check to them.
        with tempfile.TemporaryDirectory() as project, config.project_context(project), \
                patch('atelier.import_server.mesh_material_layout', return_value=(slots, None)):
            rows = hair.meshstudio.preview_bindings(TARGET, [dict(cut, material_index=7)])
            hair.preview_bindings(rows)
            self.assertEqual(rows[0]['game_rel'], slots[10]['mi'])
            self.assertNotIn('mapping_error', rows[0])

    def test_saved_hair_does_not_upgrade_incomplete_or_overridden_links(self):
        record, names, slots = self._strand_fixture()
        for extra in (dict(preview_game_rel='Other/MI_Face'), dict(material_set_override=True),
                      dict(shared_slots=[{}]), dict(mapping_via='ambiguous'), dict(mapping_via='name'),
                      dict(mapping_via='empty'), dict(slot_index=True), dict(slot_index=-1),
                      dict(material_warning='Unknown variant')):
            binding = dict(mesh_game_rel=TARGET, slot_name=names[10], key='cut', slot_index=10,
                           game_rel=slots[10]['mi'], mapping_via='imports')
            binding.update(extra)
            with self.subTest(extra=extra):
                hair.preview_bindings([binding])
                self.assertEqual(binding['game_rel'], slots[10]['mi'])
                self.assertNotIn('hair_swap', binding)
                self.assertNotIn('hair_stock_game_rel', binding)
        failed = dict(mesh_game_rel=TARGET, slot_name=names[-1], key='added', mapping_error='Reader failed')
        hair.preview_bindings([failed])
        self.assertEqual(failed.get('mapping_error'), 'Reader failed')
        self.assertNotIn('game_rel', failed)

    def test_shared_cut_keeps_the_face_slot_and_never_borrows_its_weights(self):
        base, donor = shared_body(), body(strands=True)
        options, roles, slots, touched, layers, extras = hair._fit_plan(base, donor, None, [])
        self.assertEqual(slots, {2:'cut', 3:'ink'})
        self.assertEqual(len(extras), 2)
        self.assertIn(0, touched)
        with patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            parts, palettes, *_ = hair._fit_level(base, donor, 0, options, roles, layers)
            self.assertEqual(palettes, [0,0])
            self.assertEqual([p['mat'] for p in parts], [0,2,3])
            np.testing.assert_array_equal(parts[0]['skin_source'], [3,4,5])
            np.testing.assert_array_equal(parts[0]['positions'], base.model.parts[0][0]['positions'][3:])
            for section in parts[1:]:
                np.testing.assert_array_equal(section['skin_source'], [0,1,2])
            # Reversing the swap must also exclude the donor's face.
            options, roles, _, _, layers, _ = hair._fit_plan(donor, base, None, [])
            reverse, _, *_ = hair._fit_level(donor, base, 0, options, roles, layers)
            np.testing.assert_array_equal(reverse[0]['positions'], base.model.parts[0][0]['positions'][:3])
            with self.assertRaisesRegex(ValueError, 'Show'):
                hair._check_fit(base, donor, None, [dict(slot_index=0)])
            base.slot_reserved = True
            with self.assertRaisesRegex(ValueError, 'reserves'):
                hair._check_fit(base, donor, ['hair-1'], [])

    def test_four_channel_target_accepts_three_without_dropping_donor_uvs(self):
        part, _ = islands()
        donor = dict(part, uv=np.arange(36, dtype='f4').reshape(6,3,2))
        target = dict(part, uv=np.full((6,4,2),.5,dtype='f4'))
        fitted, _ = hair._swap_part(target, donor)
        self.assertEqual(fitted['uv'].shape, target['uv'].shape)
        np.testing.assert_array_equal(fitted['uv'][:,:3], donor['uv'])
        self.assertFalse(fitted['uv'][:,3].any())
        self.assertTrue((target['uv']==.5).all())
        with self.assertRaises(ValueError):
            hair._swap_part(donor, target)
        with self.assertRaises(ValueError):
            hair._swap_part(target, dict(donor, color=np.ones((6,4))))

    def test_single_level_target_needs_only_the_full_resolution_donor(self):
        single, multi = body(), body(offset=100)
        single.levels = single.levels[:1]
        single.model.lods = single.model.lods[:1]
        with patch.object(hair, '_sections', lambda model, level: list(model.parts[level])):
            hair._check_fit(single, multi, None, [])
            with self.assertRaisesRegex(ValueError, 'detail levels'):
                hair._check_fit(multi, single, None, [])
            with self.assertRaisesRegex(ValueError, 'too far'):
                hair._check_fit(body(), multi, None, [])

    def test_weight_transfer_keeps_target_source_indices_and_rejects_implausible_fits(self):
        part, bones = islands()
        surface = hair_strands.portion(part, hair_strands.strand_mask(part, bones))
        swapped, distance = hair._swap_part(surface, dict(surface, positions=surface['positions']+.02))
        self.assertLess(distance, .05)
        np.testing.assert_array_equal(swapped['skin_source'], [45, 46, 47])
        for changes in (dict(positions=surface['positions']+100), dict(uv=np.ones((3,1,2))),
                        dict(triangles=np.array([[1,2,4]])), dict(color=np.zeros((3,4)))):
            with self.assertRaises(ValueError):
                hair._swap_part(surface, dict(surface, **changes))
        with self.assertRaisesRegex(ValueError, 'loose strands'):
            hair._swap_part(surface, dict(surface, positions=surface['positions']+50), strands=True)

    def test_unverified_mesh_and_changed_blender_file_cannot_be_overwritten(self):
        for ext in ('.blend','.asset.json','.blend.graft.json'):
            path = Path(self.base+ext)
            path.write_bytes(b'other')
            with self.assertRaisesRegex(ValueError, 'model edit'):
                hair.prepare(TARGET, DONOR)
            self.assertEqual(path.read_bytes(), b'other')
            path.unlink()

    def test_ordinary_restore_never_claims_an_unrelated_preview(self):
        preview = Path(self.base+'.mesh.glb')
        preview.write_bytes(b'unrelated')
        meshreplace.revert(TARGET)
        self.assertEqual(preview.read_bytes(), b'unrelated')
        Path(self.base+'.mesh.json').write_text(json.dumps(dict(state='hair-swap', preview_sha256='old')))
        with self.assertRaisesRegex(ValueError, 'preview has changed'):
            meshreplace.revert(TARGET)
        self.assertEqual(preview.read_bytes(), b'unrelated')

    def test_restoring_gameplay_does_not_touch_a_separate_lobby_swap(self):
        for suffix in ('', '_Lobby'):
            base = config.project_base(TARGET + suffix)
            preview = Path(base+'.mesh.glb')
            preview.write_bytes(('fixture'+suffix).encode())
            Path(base+'.mesh.json').write_text(json.dumps(dict(
                game_rel=TARGET+suffix, donor=DONOR+suffix, state='hair-swap',
                preview_sha256=meshreplace.digest(preview))))
        lobby = [Path(self.base+'_Lobby'+ext) for ext in ('.mesh.json', '.mesh.glb')]
        before = [file.read_bytes() for file in lobby]
        meshreplace.revert(TARGET)
        self.assertFalse(hair.saved(TARGET))
        self.assertFalse(Path(self.base+'.mesh.glb').exists())
        self.assertEqual([file.read_bytes() for file in lobby], before)
        self.assertEqual(hair.saved(TARGET+'_Lobby')['donor'], DONOR+'_Lobby')

    def test_hair_proof_is_private_and_expires_on_edit(self):
        with tempfile.TemporaryDirectory() as scratch:
            preview, recipe = Path(scratch,'p.glb'), Path(scratch,'r.json')
            preview.write_bytes(b'preview')
            recipe.write_text(json.dumps(dict(state='hair-swap', game_rel=TARGET, donor=DONOR, reviewed_hidden=[],
                                              preview_sha256=meshreplace.digest(preview),target_files=['old'])))
            changes = [dict(path=TARGET+ext, source=str(path), before=None)
                       for ext, path in (('.mesh.glb',preview),('.mesh.json',recipe))]
            token = meshfit_preview.remember(str(self.root), TARGET, str(preview), None, changes, {'hair_swap':True})
        self.addCleanup(meshfit_preview._remove, token)
        with self.assertRaises(ValueError):
            meshfit_preview.blender_copy(token)
        with tempfile.TemporaryDirectory() as other, config.project_context(other), self.assertRaises(ValueError):
            meshfit_preview.accept(token)
        with patch.object(hair.meshedit, '_resolve_base', return_value=self.base), self.assertRaisesRegex(ValueError, 'changed'):
            meshfit_preview.accept(token)
        with patch.object(hair,'check_proof'):
            Path(self.base+'.blend').write_bytes(b'new edit')
            with self.assertRaisesRegex(ValueError, 'model edit'):
                meshfit_preview.accept(token)
        meshfit_preview.discard(token)
        self.assertFalse(hair.saved(TARGET))
        self.assertFalse(Path(self.base+'.mesh.glb').exists())
        self.assertEqual(Path(self.base+'.blend').read_bytes(), b'new edit')


if __name__ == '__main__':
    unittest.main()
