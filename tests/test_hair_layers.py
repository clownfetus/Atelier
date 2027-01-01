# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic material and package evidence for a differently numbered hair pair."""
import atexit
from copy import deepcopy
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
import os
import tempfile
import unittest
from unittest.mock import patch

_scratch = tempfile.TemporaryDirectory(prefix='atelier-layer-test-')
atexit.register(_scratch.cleanup)
os.environ['ATELIER_DATA_DIR'] = _scratch.name

from atelier import asset_evidence, index, jobs, material_owners
from atelier.asset_records import Asset
from atelier.handlers import costume_components, hair_layers as layers, material

ROOT = 'Characters/1000/1000001/'
MAIN, LOOSE = (ROOT+'Materials/MI_Test_'+n for n in ('A','B'))
SOLID, FINE = ('Characters/Common/M_'+n for n in ('Paint','Detail'))
PARENT = 'Characters/Common/MI_Source'
BASE, MASK, DETAIL = (ROOT+'Texture/T_'+n for n in ('Diffuse','Mask','Extra'))
MOUNT = 'Marvel/Content/Marvel/'


def field(name, value):
    return {'Name':name, 'Value':value}


def package(path, kind):
    return dict(FolderName='/Game/Marvel/'+path, Exports=[dict(ObjectName=path.rsplit('/',1)[1],
                OuterIndex=0, ClassIndex=-1, Data=[])],
                Imports=[dict(ClassName='Class', ObjectName=kind, OuterIndex=-2),
                         dict(ClassName='Package', ObjectName='/Script/Engine', OuterIndex=0)])


def instance(path, parent, masked, named=False):
    doc = package(path,'MaterialInstanceConstant')
    def link(target, kind, placeholder=False):
        entries = doc['Imports']
        entries.append(dict(ClassName='Package', ObjectName='/Game/Marvel/'+target, OuterIndex=0))
        record = dict(ClassPackage='/Script/Engine', ClassName=kind, ObjectName=target.rsplit('/',1)[1],
                      OuterIndex=-len(entries))
        if placeholder:
            record.update(ClassPackage='/Script/CoreUObject', ClassName='Object', ObjectName='Export_0')
        entries.append(record)
        return -len(entries)

    blend = 'BLEND_Masked' if masked else 'BLEND_TranslucentGreyTransmittance'
    props = doc['Exports'][0]['Data']
    props.extend([field('Parent', link(parent,'MaterialInstanceConstant' if parent == PARENT else 'Material',not named)),
                  field('BasePropertyOverrides',[field('BlendMode','EBlendMode::'+blend)])])
    slots = []
    maps = {'BaseColor':BASE,'OpacityMask':MASK, 'Normal':DETAIL}
    for name, relative in maps.items():
        identity = [field('Name',name),field('Association','GlobalParameter'),field('Index',-1)]
        value = link(relative,'Texture2D',name=='Normal')
        slots.append(field('TextureParameterValues',[field('ParameterInfo',identity),field('ParameterValue',value)]))
    props.append(field('TextureParameterValues',slots))
    native = dict(textures=maps, texture_classes={k:'Texture2D' for k in maps},
                  surface=dict(parent_path=parent,parent=parent.rsplit('/',1)[1],blend_mode=blend))
    return doc, native


class Store:
    directory_complete = True
    def __init__(self, packages):
        self.lookup = {}
        self.ids = {p:i+1 for i,p in enumerate(packages)}
        self.headers = {'stock.utoc':self}
        self.targets = set(self.ids.values())

    def package(self, path):
        return self.ids[path],0,'stock.utoc',MOUNT

    def imports(self, _pid): return self.targets
    def map_conflict(self, _path): return False
    def redirected(self, _pid): return False
    def unchanged(self): return True


class Evidence(unittest.TestCase):
    def setUp(self):
        self.docs = {k:package(k,'Material') for k in [SOLID,FINE]}
        self.docs.update({k:package(k,'Texture2D') for k in [BASE,MASK,DETAIL]})
        self.native = {}
        self.docs[MAIN],self.native[MAIN] = instance(MAIN,PARENT,True,True)
        self.docs[PARENT],self.native[PARENT] = instance(PARENT,SOLID,True)
        self.docs[LOOSE],self.native[LOOSE] = instance(LOOSE,FINE,False)
        self.store = Store(self.docs)
        self.rev = (1, 'a'*64, 'b'*64)
        self.reads = []
        self.versions = {k:'f'*64 for k in self.docs}
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        layers.invalidate()
        self.addCleanup(layers.invalidate)
        patches = (
            (asset_evidence,'reader_revision',lambda:self.rev),
            (material_owners,'installation',lambda:'installed'),
            (material_owners,'stock',lambda _stamp:self.store),
            (index,'index_lookup',lambda:self.store.lookup),
            (index,'index_warnings',lambda:[]),
            (material,'_import_parameters',lambda p,original:deepcopy(self.native.get(p)) if original else None),
            (asset_evidence,'_read_assets',self.assets),
            (costume_components._Stock,'batch',self.batch))
        for owner,key,value in patches:
            self.stack.enter_context(patch.object(owner,key,side_effect=value))

    def assets(self, store, paths):
        self.assertIs(store,self.store)
        return tuple(Asset(p,MOUNT,'stock.utoc',f'{store.ids[p]:016x}',self.versions[p]) for p in sorted(paths)),[]

    def batch(self, paths, code, parse):
        self.reads.extend(paths)
        return {p:parse(p,deepcopy(self.docs[p]),None) for p in paths}

    def verify(self):
        return layers.verify(MAIN,LOOSE)

    def invalid(self):
        with self.assertRaisesRegex(ValueError, 'hair|strand'):
            self.verify()

    def test_exact_links_redirects_and_confirmation(self):
        key = self.verify()
        self.assertRegex(key,'^[a-f0-9]{64}$')
        count = len(self.reads)
        self.assertIn(PARENT,self.reads)
        self.assertIn(DETAIL,self.reads)
        self.assertEqual(key,self.verify())
        self.assertEqual(len(self.reads),count)
        with self.assertRaises(ValueError):
            layers.verify(LOOSE,MAIN)
        for record in (None,True,{},[],[[MAIN,LOOSE,key]],[[MAIN,LOOSE,key]]*2,
                       [[MAIN,LOOSE,key],['/bad',LOOSE,key]], [[MAIN,LOOSE,'x'],[MAIN,LOOSE,key]]):
            with self.assertRaises(ValueError):
                layers.check(record)
        self.store.targets.remove(self.store.ids[MASK])
        self.invalid()

    def test_fitted_donor_review_reuses_only_rechecked_stock_links(self):
        from atelier.handlers import export_dependencies
        from types import SimpleNamespace
        self.verify()
        count = len(self.reads)

        def review(path):
            origin = ('stock.utoc', MOUNT, f'{self.store.ids[path]:016x}', self.versions[path])
            edited = {(MASK, 'texture')}
            current = SimpleNamespace(hair_donors={('Target',path)}, hair_materials={}, material_inputs={},
                                      stock={path:origin}, selected=set(), bundled=set(), dependencies=[],
                                      hair_edit=lambda p,k:(p,k) in edited)
            export_dependencies.Selection.hair_notices(current, self.store)
            return [(row['path'], row['kind']) for row in current.hair_edits]

        with patch.object(material, 'read_indexed_material_document', side_effect=ValueError('no extraction')) as reader:
            self.assertEqual(review(LOOSE), [(MASK, 'texture')])
            self.assertEqual(review(MAIN), [(MASK, 'texture')])
            reader.assert_not_called()
            self.assertEqual(len(self.reads), count)
            # The installed object, the source reader and the direct import must still agree.
            with patch.dict(self.versions, {DETAIL:'d'*64}):
                self.assertEqual(review(LOOSE), [(LOOSE,'unknown')])
            with patch.dict(self.native[LOOSE]['textures'], {'Normal':BASE}):
                self.assertEqual(review(LOOSE), [(LOOSE,'unknown')])
            self.store.targets.remove(self.store.ids[MASK])
            self.assertEqual(review(LOOSE), [(LOOSE,'unknown')])
            self.store.targets.add(self.store.ids[MASK])
            layers.invalidate()
            self.assertEqual(review(LOOSE), [(LOOSE,'unknown')])
            self.assertIn(LOOSE,[call.args[0] for call in reader.call_args_list])

    def test_stale_donor_review_still_names_a_separate_typed_image(self):
        from atelier.handlers import export_dependencies
        from types import SimpleNamespace
        origin = ('stock.utoc', MOUNT, f'{self.store.ids[LOOSE]:016x}', self.versions[LOOSE])
        state = SimpleNamespace(hair_donors={('Target', LOOSE)}, stock={LOOSE: origin}, selected=set(),
                                hair_materials={}, material_inputs={}, bundled=set(), dependencies=[],
                                hair_edit=lambda p, k: p in (BASE, DETAIL) and k == 'texture')
        self.verify()
        with patch.dict(self.native[LOOSE]['texture_classes'], Normal='TextureCube'), \
                patch.object(material, 'read_indexed_material_document', return_value=self.docs[LOOSE]) as reader:
            for warm in (True, False):
                if not warm:
                    layers.invalidate()
                export_dependencies.Selection.hair_notices(state, self.store)
                with self.subTest(warm=warm):
                    self.assertCountEqual([(r['path'], r['kind']) for r in state.hair_edits],
                                          [(BASE, 'texture'), (LOOSE, 'unknown')])
            self.assertEqual(reader.call_count, 2)
            reader.assert_called_with(LOOSE, *origin[:2], expected=origin[2:])

    def test_donor_notice_invalidated_mid_read_cannot_be_reused(self):
        path = LOOSE
        origin = ('stock.utoc', MOUNT, f'{self.store.ids[path]:016x}', self.versions[path])
        def changing(*args):
            result = self.batch(*args)
            layers.invalidate()
            return result
        with patch.object(costume_components._Stock, 'batch', side_effect=changing), self.assertRaises(ValueError):
            layers.advisory_links(self.store, path, self.docs[path], origin)
        self.assertIsNone(layers.fitted_inputs(self.store, path, origin))
        layers.advisory_links(self.store, path, self.docs[path], origin)
        self.assertIsNotNone(layers.fitted_inputs(self.store, path, origin))
        with patch.dict(self.native[LOOSE]['texture_classes'], Normal='TextureCube'), self.assertRaises(ValueError):
            layers.fitted_inputs(self.store, path, origin)
        self.store.targets.remove(self.store.ids[DETAIL])
        with self.assertRaises(ValueError):
            layers.fitted_inputs(self.store, path, origin)
        layers.invalidate()
        self.assertIsNone(layers.fitted_inputs(self.store, path, origin))

    def test_reopened_project_reuses_stock_donor_links_but_cannot_prime_a_fit(self):
        from atelier.handlers import export_dependencies
        from types import SimpleNamespace
        # No in-memory fit is available after an application restart.
        path = LOOSE
        origin = ('stock.utoc', MOUNT, f'{self.store.ids[path]:016x}', self.versions[path])
        edited = set()
        current = SimpleNamespace(hair_donors={('Target',path)}, hair_materials={}, material_inputs={},
                                  stock={path:origin}, selected=set(), bundled=set(), dependencies=[],
                                  hair_edit=lambda p,k:(p,k) in edited)
        def review():
            export_dependencies.Selection.hair_notices(current, self.store)
            return [(row['path'], row['kind']) for row in current.hair_edits]

        with patch.object(material, 'read_indexed_material_document',
                          side_effect=lambda p,*a,**kw: self.docs[p]) as reader:
            self.assertEqual(review(), [])
            initial = list(self.reads)
            self.assertIn(DETAIL, initial)
            edited.add((DETAIL, 'texture'))
            self.assertEqual(review(), [(DETAIL, 'texture')])
            self.assertEqual(initial, self.reads)
            reader.assert_called_once()
            # A fit needs its own evidence. It must still read the donor.
            self.verify()
            self.assertIn(path, self.reads[len(initial):])
            self.rev = (2, 'a'*64, 'b'*64)
            self.assertEqual(review(), [(DETAIL, 'texture')])
            self.assertEqual(reader.call_count, 2)
            self.versions[DETAIL] = 'e'*64
            self.assertEqual(review(), [(path, 'unknown')])

    def test_material_replacement_or_custom_slot_always_reads_the_actual_layout(self):
        from atelier.handlers import export_dependencies
        from types import SimpleNamespace
        self.verify()
        origins = {p:('stock.utoc', MOUNT, f'{self.store.ids[p]:016x}', self.versions[p]) for p in (LOOSE,MAIN)}
        state = SimpleNamespace(hair_donors={('Target',LOOSE)}, stock=origins, selected=set(), bundled=set(),
                                dependencies=[], hair_edit=lambda p,k:False)
        for source, custom in [(MAIN,{}), (LOOSE,{'BaseColor':{'name':'T_Replacement'}})]:
            state.material_inputs = {LOOSE:source}
            state.hair_materials = {LOOSE:({},custom)}
            with patch.object(material,'read_indexed_material_document',side_effect=ValueError('test')) as reader:
                export_dependencies.Selection.hair_notices(state, self.store)
                self.assertEqual(state.hair_edits[0]['kind'],'unknown')
                reader.assert_called_once()
                self.assertEqual(reader.call_args.args[0], source)

    def test_confirming_both_sides_rechecks_the_exact_hashes(self):
        left = self.verify()
        other = []
        for p,master,masked in [(MAIN,SOLID,True),(LOOSE,FINE,False)]:
            path = p.replace('1000001','1000002')
            other.append(path)
            self.docs[path],self.native[path] = instance(path,master,masked)
            self.store.ids[path]=len(self.store.ids)+1
            self.store.targets.add(self.store.ids[path])
            self.versions[path]='c'*64
        right = layers.verify(*other)
        self.assertNotEqual(left,right)
        rows = [[MAIN,LOOSE,left],[*other,right]]
        layers.check(rows)
        for bad in ([rows[0],[*other,left]], [rows[1], [MAIN,LOOSE,right]]):
            with self.assertRaisesRegex(ValueError,'changed'):
                layers.check(bad)
        self.versions[BASE]='b'*64
        with self.assertRaisesRegex(ValueError,'changed'):
            layers.check(rows)

    def test_ambiguous_or_untyped_primary_channels_are_not_a_signature(self):
        doc = self.docs[LOOSE]
        extra = doc['Exports'][0]['Data'][-1]['Value'][2]
        extra['Value'][0]['Value'][0]['Value']='DiffuseTex'
        mounted = self.native[LOOSE]
        mounted['textures']['DiffuseTex']=mounted['textures'].pop('Normal')
        mounted['texture_classes']['DiffuseTex']=mounted['texture_classes'].pop('Normal')
        self.invalid()
        self.docs[LOOSE],self.native[LOOSE] = instance(LOOSE,FINE,False)
        self.docs[LOOSE]['Imports'][5].update(ClassPackage='/Script/CoreUObject',ClassName='Object',ObjectName='Export_4')
        self.invalid()

    def test_concurrent_cold_requests_share_a_read(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.verify(),range(8)))
        self.assertEqual(len(set(results)),1)
        self.assertEqual(len(self.reads),len(set(self.reads)))

    def test_no_acceptance_from_names_flags_or_aliases(self):
        for filename in (MAIN,LOOSE):
            original = deepcopy(self.docs[filename])
            for change in ('mask','blend','outer','alias','case','absent','ambiguous','local','bad-parent','index'):
                layers.invalidate()
                doc = self.docs[filename] = deepcopy(original)
                props = doc['Exports'][0]['Data']
                slots = props[-1]['Value']
                with self.subTest(name=filename,change=change):
                    if change=='mask': slots[1]['Value'][1]['IsZero']=True
                    elif change=='blend': props[1]['Value'][0]['IsZero']=True
                    elif change=='outer': doc['Imports'][3]['OuterIndex']=-1
                    elif change=='alias': doc['Exports'].append(deepcopy(doc['Exports'][0]))
                    elif change=='case': doc['FolderName']=doc['FolderName'].lower()
                    elif change=='absent': slots.pop()
                    elif change=='ambiguous': slots.append(deepcopy(slots[0]))
                    elif change=='local': slots[0]['Value'][0]['Value'][1]['Value']='LayerParameter'
                    elif change=='bad-parent': doc['Imports'][3]['ObjectName']='Export_1'
                    elif change=='index': slots[0]['Value'][0]['Value'][2]['Value']=0
                    self.invalid()
            self.docs[filename]=original

    def test_placeholder_needs_typed_target_and_independent_mounted_reader(self):
        for change in ('unknown','collision','wrong-type','alias','placeholder','parent','native','bad-layer'):
            layers.invalidate()
            docs, native = deepcopy(self.docs), deepcopy(self.native)
            with self.subTest(change=change):
                if change=='unknown': self.native.pop(LOOSE)
                elif change=='collision': self.docs[DETAIL]['Exports'].append(dict(OuterIndex=0,ObjectName='Extra'))
                elif change=='wrong-type': self.docs[DETAIL]['Imports'][0]['ObjectName']='TextureCube'
                elif change=='alias': self.docs[FINE]['Exports'][0]['ObjectName']='Other'
                elif change=='placeholder': self.docs[MAIN]['Imports'][-1]['ClassPackage']='/Script/Other'
                elif change=='parent': self.native[MAIN]['surface']['parent']='Bad'
                elif change=='native': self.native[MAIN]['texture_classes']['Normal']='Object'
                elif change=='bad-layer': self.native[LOOSE]['textures']['BaseColor']=DETAIL
                self.invalid()
            self.docs,self.native=docs,native

    def test_agreeing_readers_still_need_a_distinct_pair_and_matching_maps(self):
        for key in ('BaseColor','OpacityMask','same_shader','same_mask'):
            layers.invalidate()
            doc, native = instance(LOOSE,FINE,False)
            if key in ('BaseColor','OpacityMask'):
                index = 4 if key=='BaseColor' else 6
                doc['Imports'][index]['ObjectName']='/Game/Marvel/'+DETAIL
                doc['Imports'][index+1]['ObjectName']=DETAIL.split('/')[-1]
                native['textures'][key]=DETAIL
            elif key=='same_shader': doc,native=instance(LOOSE,SOLID,False)
            else: doc,native=instance(LOOSE,FINE,True)
            self.docs[LOOSE],self.native[LOOSE]=doc,native
            with self.subTest(key=key): self.invalid()

    def test_no_mixed_revisions_or_partial_reuse(self):
        real = self.batch
        def changed(*args):
            result = real(*args)
            self.rev = (2, 'c'*64, 'd'*64)
            return result
        with patch.object(costume_components._Stock, 'batch',side_effect=changed):
            self.invalid()
        self.reads.clear()
        before = self.verify()
        self.assertIn(MAIN,self.reads)
        self.versions[DETAIL]='e'*64
        self.invalid()
        self.rev = (3,'d'*64,'e'*64)
        self.assertNotEqual(self.verify(),before)
        with patch.object(asset_evidence,'_read_assets',return_value=((),['absent'])):
            self.invalid()

    def test_disputed_import_or_registry_change_in_flight_cannot_publish(self):
        for name in ('redirected','map_conflict'):
            with patch.object(self.store,name,return_value=True):
                self.invalid()
        def invalidate(*args):
            layers.invalidate()
            return self.batch(*args)
        with patch.object(costume_components._Stock,'batch',side_effect=invalidate):
            self.invalid()
        self.assertFalse(layers._recent)
        self.assertTrue(self.verify())
        from atelier import config
        config.invalidate_asset_evidence()
        self.assertFalse(layers._recent)

    def test_cancelled_or_interrupted_reads_never_publish(self):
        with patch.object(costume_components._Stock,'batch',side_effect=jobs.Cancelled):
            with self.assertRaises(jobs.Cancelled):
                self.verify()
        with patch.object(costume_components._Stock,'batch',return_value={}):
            self.invalid()
        self.verify()
        self.assertIn(MAIN,self.reads)


if __name__ == '__main__':
    unittest.main()
