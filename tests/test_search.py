# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Search normalization, caps, generation invalidation and the full-index query budget."""
import atexit
from contextlib import closing
import io
import json
import os
from pathlib import Path
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults
from urllib.parse import urlencode

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
data=tempfile.TemporaryDirectory(prefix='atelier-search-');atexit.register(data.cleanup)
os.environ['ATELIER_DATA_DIR']=data.name
from atelier import index as I, search as S
from atelier.catalogue import catalogue
from atelier.handlers import asset_labels
from atelier.web import routes as R
atexit.register(lambda: R.shutdown(5))


class Search(unittest.TestCase):
    def setUp(self):
        entries=[(f'Characters/1029/1029001/Textures/T_Café_{i}.uasset','fixture','mount') for i in range(75)]
        entries += [('Effects/Curve_Glow.uasset','fixture','mount')]
        self.scope=patch.object(I,'_INDEX',entries);self.scope.start();self.addCleanup(self.scope.stop)
        self.names=patch.object(catalogue,'data',{'entries':{
            '1029':{'kind':'hero','name':'Éclair'},'1029001':{'kind':'skin','name':'Café armour','hero':'1029'}}})
        self.names.start();self.addCleanup(self.names.stop)
        labels = patch.object(asset_labels, 'get_labels', return_value={})
        pending = patch.object(asset_labels, 'labels_pending_for', return_value=False)
        for provider in (labels, pending):
            provider.start()
            self.addCleanup(provider.stop)

    def test_groups_accent_case_and_context_names_agree(self):
        result=S.search('ECLAIR')
        self.assertEqual(result['heroes'][0]['id'],'1029')
        self.assertEqual(result['skins'][0]['id'],'1029001')
        self.assertEqual(result['totals']['assets'],75)
        self.assertTrue(result['folders'])
        result=S.search('CAFE')
        self.assertEqual(result['skins'][0]['id'],'1029001')
        self.assertEqual(result['assets'][0]['type'],'texture')
        self.assertEqual(result['assets'][0]['parent'],'Characters/1029/1029001/Textures')
        self.assertEqual(S.search('1029001 café_7')['totals']['assets'],6)

    def test_caps_totals_empty_and_invalid_limits(self):
        result=S.search('cafe',3)
        self.assertEqual(len(result['assets']),3);self.assertEqual(result['totals']['assets'],75)
        self.assertEqual(len(S.search('cafe',1000)['assets']),50)
        self.assertEqual(S.search('')['totals']['assets'],0)
        self.assertEqual(len(S.search('cafe','bad')['assets']),50)

    def test_names_resolve_in_flat_ui_vfx_and_plugin_paths(self):
        paths = ['UI/Textures/HeroGallery/HeroDetail/Skin/BattleCustom/1029001/T_Portrait',
                 'VFX/1029/1029001/Textures/T_Glow', 'Plugins/MarvelGAS/UI/1029001/T_Icon', 'UI/T_1029001_Card']
        with patch.object(I, '_INDEX', [(path+'.uasset', 'fixture', 'mount') for path in paths]):
            result = S.search('eclair cafe')
            self.assertEqual(result['totals']['assets'], 4)
            self.assertTrue(all(item['char_name'] == 'Éclair' and item['skin_name'] == 'Café armour'
                                for item in result['assets']))
            folder = next(item for item in result['folders'] if item['path'].endswith('/1029001'))
            self.assertEqual(folder['display_name'], 'Café armour')
            self.assertIn('1029001', folder['path'])

    def test_replaced_index_and_catalogue_invalidate_cached_table(self):
        S.search('cafe');first=S._table
        S.search('cafe');self.assertIs(first,S._table)
        with patch.object(I,'_INDEX',[('New/T_Next.uasset','fixture','mount')]):
            self.assertEqual(S.search('cafe')['totals']['assets'],0)
            self.assertEqual(S.search('next')['assets'][0]['game_rel'],'New/T_Next')
        with patch.object(catalogue,'data',{'entries':{'1029':{'kind':'hero','name':'Updated name'}}}):
            self.assertEqual(S.search('updated')['totals']['assets'],75)

    def test_generated_asset_names_are_exact_and_preserve_raw_types(self):
        from atelier.handlers import asset_labels
        from atelier.web.browse import browse_dispatch

        paths = {
            'emote': 'Characters/1029/Animations/AM_Hero_Use_001',
            'mvp': 'Cinematics/Heroes/LS_Show_001',
            'spray': 'UI/Textures/Item/Spray/img_spray_100001',
            'nameplate': 'UI/Textures/Show/NameplateFrame/img_nameplate_100001',
        }
        records = {
            asset_labels.asset_key(path): {'kind': kind, 'label': 'Mirósky ' + kind.title(),
                                           'hero_id': '1029', 'skin_id': '1029001', 'asset_id': '417'}
            for kind, path in paths.items()
        }
        indexed = [(path + '.uasset', 'fixture', 'Marvel/Content/Marvel/') for path in (
            *paths.values(), 'Other/AM_Hero_Use_001', 'Marvel_LQ/' + paths['spray'],
        )]
        indexed.append((paths['mvp'] + '.uexp', 'fixture', 'Marvel/Content/Marvel/'))
        with (patch.object(I, '_INDEX', indexed),
              patch.object(asset_labels, 'get_labels', return_value=records)):
            hits = S.search('mirosky eclair 417')['assets']
            self.assertEqual({item['asset_kind']: item['game_rel'] for item in hits}, paths)
            self.assertEqual(S.search('mirosky')['totals']['assets'], 4)
            by_kind = {item['asset_kind']: item for item in hits}
            for kind, item in by_kind.items():
                self.assertEqual(item['name'], paths[kind].rsplit('/', 1)[1])
                self.assertEqual(item['display_name'], 'Mirósky ' + kind.title())
                self.assertEqual(item['char_name'], 'Éclair')
                self.assertEqual(item['skin_name'], 'Café armour')
            self.assertEqual(by_kind['spray']['type'], 'texture')
            self.assertFalse(by_kind['spray'].get('read_only', False))
            self.assertEqual(by_kind['mvp']['type'], 'animation')
            self.assertTrue(by_kind['mvp']['read_only'])
            self.assertEqual(S.search('am_hero_use_001')['assets'][0]['game_rel'], paths['emote'])
            self.assertIsNone(S.search('marvel_lq img_spray_100001')['assets'][0].get('asset_kind'))

            mvp = browse_dispatch('Cinematics/Heroes')[0]
            self.assertEqual(mvp['display_name'], 'Mirósky Mvp')
            self.assertEqual(mvp['asset_path'], 'Marvel/Content/Marvel/' + paths['mvp'] + '.uasset')
            self.assertEqual(mvp['game_rel'], paths['mvp'])
            self.assertEqual(mvp['file_type'], 'animation')
            self.assertTrue(mvp['read_only'])
            self.assertIn('Cinematics', [folder['name'] for folder in browse_dispatch('')])
            self.assertEqual(browse_dispatch('Other'), [])

    def test_new_asset_label_snapshot_invalidates_search_and_library(self):
        from atelier.handlers import asset_labels
        from atelier.web.browse import browse_dispatch

        path = 'Cinematics/Heroes/LS_Show_001'
        indexed = [(path + '.uasset', 'fixture', 'Marvel/Content/Marvel/')]
        empty = {}
        first = {asset_labels.asset_key(path): {'kind': 'mvp', 'label': 'Opening Move'}}
        second = {asset_labels.asset_key(path): {'kind': 'mvp', 'label': 'Closing Move'}}
        with (patch.object(I, '_INDEX', indexed),
              patch.object(asset_labels, 'get_labels', return_value=empty) as labels,
              patch.object(asset_labels, 'labels_pending_for', return_value=True) as pending):
            self.assertTrue(S.search('opening')['labels_building'])
            self.assertEqual(browse_dispatch('Cinematics/Heroes'), [])
            table = S._table
            labels.return_value = first
            pending.return_value = False
            self.assertEqual(S.search('opening')['totals']['assets'], 1)
            self.assertIsNot(table, S._table)
            self.assertEqual(browse_dispatch('Cinematics/Heroes')[0]['display_name'], 'Opening Move')
            labels.return_value = second
            self.assertEqual(S.search('opening')['totals']['assets'], 0)
            self.assertEqual(S.search('closing')['totals']['assets'], 1)
            self.assertEqual(browse_dispatch('Cinematics/Heroes')[0]['display_name'], 'Closing Move')

    def test_cooked_identity_and_form_names_refresh_search_and_leave_catalogue_art(self):
        first = {'1029': {'name':'Installed Hero', 'kind':'hero', 'forms': {'1':'Chamomile Form'}},
                 '1029001': {'name':'Installed Costume', 'kind':'skin', 'hero':'1029', 'forms': {}}}
        with patch.object(asset_labels, 'installed_identities', return_value={}) as identity:
            self.assertEqual(S.search('chamomile')['totals']['assets'], 0)
            base_table = S._table
            identity.return_value = first
            result = S.search('chamomile')
            self.assertEqual(result['heroes'][0]['name'], 'Éclair')
            self.assertEqual(result['skins'][0]['name'], 'Café armour')
            self.assertEqual(result['totals']['assets'], 75)
            self.assertIsNot(base_table, S._table)
            self.assertEqual(S.search('installed hero')['totals']['heroes'], 0)

    def test_catalogue_library_route_preserves_display_cache_and_search_table(self):
        installed = {'1029': {'name': 'Installed Hero', 'kind': 'hero', 'forms': {'1': 'Chamomile Form'}}}
        with patch.object(asset_labels, 'installed_identities', return_value=installed):
            S.search('chamomile')
            first_table = S._table
            env = {}
            setup_testing_defaults(env)
            env.update(REQUEST_METHOD='GET', PATH_INFO='/api/catalogue/library', QUERY_STRING='',
                       **{'wsgi.input': io.BytesIO(b'')})
            status = []
            body = json.loads(b''.join(R.app(env, lambda code, *args: status.append(code))))
            self.assertTrue(status[0].startswith('200'))
            self.assertIn('1029', body['identities'])
            S.search('chamomile')
            self.assertIs(S._table, first_table)

    def test_table_for_does_not_install_stale_display_entries(self):
        first = {'1029': {'name': 'Hero', 'kind': 'hero', 'forms': {'1': 'Old Form'}}}
        second = {'1029': {'name': 'Hero', 'kind': 'hero', 'forms': {'1': 'New Form'}}}
        stale_display = catalogue.display_entries(catalogue.data['entries'], installed=first)
        with patch.object(asset_labels, 'installed_identities', return_value=second):
            S.search('new form')
            fresh_table = S._table
            S._table_for(I._INDEX, catalogue.data, labels={}, display_entries=stale_display)
            self.assertIs(S._table, fresh_table)

    def test_pending_builder_is_not_waited_on(self):
        with patch.object(I,'_INDEX',None),patch.object(I,'index_progress',return_value={'stage':'indexing'}),patch.object(I,'ensure_index') as ensure:
            self.assertTrue(S.search('next')['building']);ensure.assert_not_called()

    def test_http_route_preserves_group_totals_and_limit(self):
        env={};setup_testing_defaults(env)
        env.update(REQUEST_METHOD='GET',PATH_INFO='/api/search',QUERY_STRING=urlencode({'q':'café','limit':2}),**{'wsgi.input':io.BytesIO(b'')})
        status=[];result=json.loads(b''.join(R.app(env,lambda code,*args:status.append(code))))
        self.assertTrue(status[0].startswith('200'))
        self.assertEqual(result['totals']['assets'],75);self.assertEqual(len(result['assets']),2)

    def wait_for_trigrams(self):
        worker = getattr(S, '_trigram_worker', None)
        if worker is not None:
            worker.join(30)
            self.assertFalse(worker.is_alive())

    def test_trigrams_preserve_exact_substrings_order_and_totals(self):
        indexed = I._INDEX + [
            ('Effects/T_abc_bcd.uasset', 'fixture', 'mount'),
            ('Effects/T_abcd.uasset', 'fixture', 'mount'),
            ('Effects/T_a"b_Café.uasset', 'fixture', 'mount'),
        ]
        queries = ('1029001 CAFÉ_7', 'abcd', 'a"b', 'Ø不存在', 't_ éclair')
        with patch.object(I, '_INDEX', indexed), patch.object(S, '_TRIGRAM_MIN_ROWS', 0):
            with patch.object(S, '_accelerator_for', return_value=None):
                expected = {query: S.search(query, 2) for query in queries}
            S.search('café')
            self.wait_for_trigrams()
            with patch.object(S, '_matches', side_effect=AssertionError('Selective queries should use the index')):
                self.assertEqual({query: S.search(query, 2) for query in queries}, expected)
        self.assertEqual(expected['abcd']['totals']['assets'], 1)
        self.assertEqual(expected['1029001 CAFÉ_7']['totals']['assets'], 6)

    def test_superseded_index_build_yields_to_latest_generation(self):
        from atelier import search_trigrams as trigrams

        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        original_build = trigrams.TrigramIndex.build
        builds = []

        def delay_first_build(*args, **kwargs):
            builds.append(None)
            if len(builds) == 1:
                started.set()
                release.wait(10)
            return original_build(*args, **kwargs)

        with (patch.object(S, '_TRIGRAM_MIN_ROWS', 0),
              patch.object(trigrams.TrigramIndex, 'build', side_effect=delay_first_build)):
            self.assertEqual(S.search('café')['totals']['assets'], 75)
            try:
                self.assertTrue(started.wait(5))
                with patch.object(I, '_INDEX', [('Other/T_New_Name.uasset', 'fixture', 'mount')]):
                    self.assertEqual(S.search('café')['totals']['assets'], 0)
                    self.assertEqual(S.search('new name')['totals']['assets'], 1)
                    release.set()
                    self.wait_for_trigrams()
                    with patch.object(S, '_matches', side_effect=AssertionError('The newest index should be ready')):
                        self.assertEqual(S.search('new name')['totals']['assets'], 1)
            finally:
                release.set()
                self.wait_for_trigrams()
        self.assertEqual(len(builds), 2)

    def test_short_broad_and_unavailable_index_still_scan(self):
        from atelier import search_trigrams as trigrams

        with patch.object(S, '_TRIGRAM_MIN_ROWS', 0):
            S.search('café')
            self.wait_for_trigrams()
            with patch.object(trigrams, '_CANDIDATE_LIMIT', 10), patch.object(S, '_matches', wraps=S._matches) as scan:
                self.assertEqual(S.search('café')['totals']['assets'], 75)
                self.assertEqual(S.search('t_')['totals']['assets'], 75)
                self.assertTrue(scan.called)

            with (patch.object(I, '_INDEX', [('Other/T_Next.uasset', 'fixture', 'mount')]),
                  patch.object(trigrams.sqlite3, 'connect', side_effect=sqlite3.OperationalError('FTS unavailable'))):
                self.assertEqual(S.search('next')['totals']['assets'], 1)
                self.wait_for_trigrams()
                self.assertEqual(S.search('next')['totals']['assets'], 1)

    @unittest.skipUnless(hasattr(sqlite3.Connection, 'serialize'), 'SQLite serialisation is optional')
    def test_persisted_index_matches_row_content_and_recovers_after_damage(self):
        from atelier import search_trigrams as trigrams

        filename = Path(data.name) / 'test-search-restarts'
        rows = (['start', 'repeated term'], ['folder term'])
        with closing(trigrams.TrigramIndex.build(rows, filename, lambda: True)) as fts:
            self.assertEqual(fts.matches(rows, ('term',)), ([1], [0]))
        self.assertTrue(filename.is_file())
        with patch.object(trigrams, '_populate', side_effect=AssertionError('Unchanged rows should reuse the cache')):
            with closing(trigrams.TrigramIndex.build(rows, filename, lambda: True)) as restored:
                self.assertEqual(restored.matches(rows, ('term',)), ([1], [0]))

        changed_rows = (['repeated term', 'start'], ['other'])
        with closing(trigrams.TrigramIndex.build(changed_rows, filename, lambda: True)) as changed:
            self.assertEqual(changed.matches(changed_rows, ('term',)), ([0], []))
        filename.write_bytes(b'damaged cache')
        with closing(trigrams.TrigramIndex.build(rows, filename, lambda: True)) as recovered:
            self.assertEqual(recovered.matches(rows, ('term',)), ([1], [0]))

    def test_full_index_cached_query_budget(self):
        entries=[(f'Characters/{1000+i%50}/{1000000+i%700}/Textures/T_Asset_{i:06d}.uasset','fixture','mount') for i in range(550000)]
        with patch.object(I,'_INDEX',entries):
            S.search('warm')
            self.wait_for_trigrams()
            timings=[]
            for query in ('1234','9876','3456','5432','6789'):
                start=time.perf_counter();result=S.search(query);timings.append((time.perf_counter()-start)*1000)
                self.assertLessEqual(len(result['assets']),50)
            median=statistics.median(timings)
            print(f'Search 550000 assets: median {median:.1f} ms; samples '+', '.join(f'{v:.1f}' for v in timings),flush=True)
            self.assertLess(median,100,'Cached typical queries exceeded the 100 ms budget')


if __name__=='__main__':unittest.main()
