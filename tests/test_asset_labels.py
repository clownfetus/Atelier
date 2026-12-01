"""Installed table labels use authored package links and the game’s localised names."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from atelier.handlers import asset_labels


def _fields(**rows):
    return [{'Name': name, 'Value': value} for name, value in rows.items()]


def _row(name, **rows):
    return {'Name': name, 'Value': _fields(**rows)}


def _table(*rows):
    return {'Exports': [{'Table': {'Data': list(rows)}}]}


def _soft(path):
    return {'AssetPath': {'PackageName': '/Game/Marvel/' + path}}


class InstalledAssetLabelsTest(unittest.TestCase):
    def test_mounts_and_exact_package_identity(self):
        self.assertEqual(asset_labels.asset_key("AnimSequence'/Game/Marvel/Characters/A.A'"), 'characters/a')
        self.assertEqual(asset_labels.asset_key('Marvel/Content/Marvel/Characters/A.uasset'), 'characters/a')
        self.assertNotEqual(asset_labels.asset_key('Marvel/Content/Marvel_LQ/Characters/A.uasset'), 'characters/a')
        self.assertFalse(asset_labels.asset_key('../Characters/A.uasset'))

    def test_exact_emote_and_mvp_variants_have_distinct_source_types(self):
        tables = {
            'emote': _table(_row('10010012050',
                EmoteIdentifier=_fields(HeroID='1001', SkinID='001', ShapeID='0', EmoteID='205'),
                AnimMT=_soft('Characters/A/Montage'), Anim=_soft('Characters/A/Clip'),
                HeroUniversalAnims=[_row('0', HeroID=1002, ShapeUniversalAnims=[
                    _row('0', ShapeID=1, Anim=_soft('Characters/B/Clip')),])],
            )),
            'mvp': _table(_row('1001001301',
                Identifier=_fields(HeroID='1001', SkinID='001', ShapeID='0'),
                SkinBindList=[_row('0', SkinItemID='1001004', HeroShapeID=2,
                                   LevelSequencePlayStyle=_soft('Characters/A/Sequence'))],
            )),
        }
        tables['emote']['Exports'][0]['Table']['Data'][0]['Value'].append({
            'Name': 'EmoteName', 'HistoryType': 'StringTableEntry', 'Value': 'EmoteNameKey',
            'TableId': '/Game/Marvel/Tables/123_Customize_1001_ST.123_Customize_1001_ST',
        })
        tables['mvp']['Exports'][0]['Table']['Data'][0]['Value'].append({
            'Name': 'MVPName', 'HistoryType': 'StringTableEntry', 'Value': 'OtherHeroesMVPName',
            'TableId': '/Game/Marvel/Tables/123_Customize_1001_ST.123_Customize_1001_ST',
        })
        names = {'123_Customize_1001_ST': {'EmoteNameKey': 'Art in Motion',
                                         'OtherHeroesMVPName': 'Wrong Horizon',
                                         'UIHeroMVPTable_1001001301_Name': 'Red Horizon'}}
        labels = asset_labels._collect_labels(tables, names)
        self.assertEqual(labels['characters/a/clip']['label'], 'Art in Motion')
        self.assertEqual(labels['characters/a/clip']['asset_type'], 'AnimSequence')
        self.assertEqual(labels['characters/a/montage']['asset_type'], 'AnimMontage')
        self.assertEqual(labels['characters/b/clip']['hero_id'], '1002')
        self.assertEqual(labels['characters/b/clip']['shape_id'], '1')
        self.assertEqual(labels['characters/a/sequence']['label'], 'Red Horizon')
        self.assertEqual(labels['characters/a/sequence']['asset_type'], 'LevelSequence')
        self.assertEqual(labels['characters/a/sequence']['skin_id'], '1001004')
        self.assertEqual(labels['characters/a/sequence']['shape_id'], '2')
        self.assertNotIn('characters/c/clip', labels)

    def test_cosmetics_resolve_localised_titles_before_internal_names(self):
        tables = {
            'spray': _table(_row('40000001', Name='Internal', Spray=_soft('UI/Spray/Exact'))),
            'nameplate': _table(_row('30000001', Name='Internal', SlimTexture=_soft('UI/Card/Accent'),
                                     Avatar=_soft('UI/Avatar/Preview'))),
        }
        names = {'123_Customize_ST': {'UIHeroSprayTable_40000001_Name': 'Quick Sketch',
                                     'MarvelItemTable_30000001_ItemName': 'Fresh Canvas'}}
        labels = asset_labels._collect_labels(tables, names)
        self.assertEqual(labels['ui/spray/exact']['label'], 'Quick Sketch')
        self.assertEqual(labels['ui/card/accent']['label'], 'Fresh Canvas')
        self.assertEqual(labels['ui/avatar/preview']['label'], 'Fresh Canvas')

    def test_reused_cooked_texture_with_conflicting_labels_has_no_alias(self):
        texture = _soft('UI/Avatar/Shared')
        plates = _table(_row('30000001', Name='First Plate', Avatar=texture),
                        _row('30000002', Name='Second Plate', Avatar=texture))
        self.assertNotIn('ui/avatar/shared', asset_labels._collect_labels({'nameplate': plates}, {}))

    def test_accessory_item_resolves_distinct_authored_index_and_exact_icons(self):
        row = {'item_id': 'Slot_03810140001', 'index_id': '3899990001',
               'source_name': 'Raw name', 'icons': ['/Game/Marvel/UI/Textures/Item/Pendant/item_03899990001.item_03899990001']}
        mesh = 'Characters/9999/9999001/Slots/Accessories/3899990001/Meshes/SK_Slot_389999_0001'
        unrelated = 'Characters/1014/1014001/Slots/Accessories/3810140001/Meshes/SK_Slot_381014_0001'
        icon = 'UI/Textures/Item/Pendant/item_03899990001'
        high = 'UI/Textures/Mall/PendantCard/img_mall_03810140001_pendant'
        indexed = {path.casefold()+'.uasset': (path+'.uasset','fixture','Marvel/Content/Marvel/')
                   for path in (mesh, icon, high, unrelated, 'Library/item_03899990001', 'Marvel_LQ/'+icon)}
        names = {'123_Customize_ST': {'MarvelItemTable_Slot_03810140001_ItemName': 'Kingpin Plush'}}
        result = asset_labels._collect_labels({}, names, accessories=[row], indexed=indexed)
        self.assertEqual(set(result), {mesh.casefold(), icon.casefold(), high.casefold()})
        self.assertTrue(all(row['label'] == 'Kingpin Plush' and row['kind'] == 'accessory'
                            for row in result.values()))
        self.assertEqual(result[mesh.casefold()]['asset_type'], 'SkeletalMesh')
        self.assertEqual(result[icon.casefold()]['asset_type'], 'Texture2D')

    def test_moods_require_an_exact_installed_icon_and_prefer_localisation(self):
        mood = _table(_row('pencil_01', MoodName='Cooked fallback', Icon=_soft('UI/Mood/Exact')),
                      _row('absent_01', MoodName='Absent', Icon=_soft('UI/Mood/Missing')))
        names = {'123_Customize_ST': {'MarvelMoodTable_pencil_01_MoodName': 'Sketch Friendly'}}
        paths = ('UI/Mood/Exact', 'Other/Missing', 'Marvel_LQ/UI/Mood/Exact')
        indexed = {path.casefold()+'.uasset': () for path in paths}
        labels = asset_labels._collect_labels({'mood': mood}, names, indexed=indexed)
        self.assertEqual(set(labels), {'ui/mood/exact'})
        self.assertEqual(labels['ui/mood/exact']['label'], 'Sketch Friendly')
        self.assertEqual(labels['ui/mood/exact']['kind'], 'mood')

    def test_inventory_names_only_fill_installed_hero_and_costume_identity(self):
        from atelier.catalogue import Catalogue

        heroes = _table(_row('first', HeroID='1001', ShapeID=0, HeroBasic=_fields(TName='Cooked Hero')),
                        _row('second', HeroID='1001', ShapeID=1, HeroBasic=_fields(TName='Cooked Form')),
                        _row('not-installed', HeroID='1002', ShapeID=0, HeroBasic=_fields(TName='Unused Hero')))
        skins = _table(_row('first', Identifier=_fields(HeroID='1001', SkinID='001', ShapeID=0),
                            SkinItemID='1001001', SkinName='Cooked Costume'))
        indexed = {'characters/1001/1001001/meshes/sk_art.uasset': ()}
        with TemporaryDirectory(prefix='atelier-catalogue-inventory-') as root:
            catalogue = Catalogue(root, Path(root)/'seed.json')
        artwork = 'https://rivalskins.com/wp-content/uploads/marvel-assets/items/costume/1001/img_Portrait.webp'
        catalogue.data['entries'] = {'1001': {'kind': 'hero', 'name': 'Branded Hero', 'image': artwork}}
        published = asset_labels._inventory_names({'hero':heroes, 'skin':skins}, {}, indexed)
        self.assertEqual(set(published), {'1001', '1001001'})
        self.assertEqual(published['1001']['forms']['1'], 'Cooked Form')
        with patch.object(asset_labels, 'installed_identities', return_value=published):
            self.assertEqual(catalogue.display_entries()['1001']['image'], artwork)
            self.assertEqual(catalogue.identity('Characters/1001/1001001')['char_name'], 'Branded Hero')
            costume = catalogue.describe('Characters/1001/1001001')
            self.assertEqual(costume['name'], 'Cooked Costume')
            self.assertEqual(costume['thumbnail'], '/api/catalogue/thumbnail/1001')
            self.assertTrue(costume['hero_fallback'])
            self.assertEqual(catalogue.identity_entries()['1001']['forms']['1'], 'Cooked Form')

    def test_expected_table_decode_failure_recovers_without_a_game_patch(self):
        spray = asset_labels._TABLES['spray']
        plate = asset_labels._TABLES['nameplate']
        indexed = {path.casefold(): (path, 'fixture', 'Marvel/Content/Marvel/')
                   for path in (spray, plate)}
        first = {spray: _table(_row('40001', Name='A Spray', Spray=_soft('UI/Spray/Primary')))}
        recovered = {**first, plate: _table(_row('30001', Name='A Plate', SlimTexture=_soft('UI/Plate/Primary')))}
        with TemporaryDirectory(prefix='atelier-partial-labels-') as root:
            with (patch.object(asset_labels.config, '_CACHE', root),
                  patch.object(asset_labels, '_source', return_value=('same', [])),
                  patch.object(asset_labels.index, 'index_lookup', return_value=indexed),
                  patch.object(asset_labels.index, 'index_warnings', return_value=[]),
                  patch.object(asset_labels, '_read_localisation', return_value=({}, True)),
                  patch.object(asset_labels, '_installed_documents', side_effect=[first, recovered]) as decode):
                partial = asset_labels._build('same', [], 'en')
                self.assertEqual(list(Path(root).rglob('*.json')), [])
                self.assertEqual(set(partial.labels), {'ui/spray/primary'})
                self.assertFalse(partial.complete)
                complete = asset_labels._build('same', [], 'en')
                self.assertTrue(complete.complete)
                self.assertEqual(set(complete.labels), {'ui/plate/primary', 'ui/spray/primary'})
                self.assertEqual(asset_labels._build('same', [], 'en'), complete)
                self.assertEqual(decode.call_count, 2)

    def test_readable_paks_without_a_locale_settle_while_broken_locale_is_partial(self):
        from atelier.handlers import audio_subtitles, wwise_pak

        mount = '../../../Marvel/Content/'
        locale = 'Localization/Game/en/Game.locres'
        absent = SimpleNamespace(mount=mount, names=['Audio/SoundBanksInfo.xml'], read_file=Mock())
        good = SimpleNamespace(mount=mount, names=[locale], read_file=Mock(return_value=b'localisation'))
        broken = SimpleNamespace(mount=mount, names=[locale], read_file=Mock(side_effect=OSError('busy')))
        paks = [Path('first.pak'), Path('second.pak')]
        tables = {'123_Customize_ST': {'Exact': 'Title'}}
        with (patch.object(wwise_pak, 'PakReader', return_value=absent),
              patch.object(audio_subtitles, 'parse_locres', return_value=tables) as parse):
            self.assertEqual(asset_labels._read_localisation(paks, 'en'), ({}, True))
            absent.read_file.assert_not_called()
            parse.assert_not_called()
        with (patch.object(wwise_pak, 'PakReader', side_effect=[good, broken]),
              patch.object(audio_subtitles, 'parse_locres', return_value=tables)):
            self.assertEqual(asset_labels._read_localisation(paks, 'en'), (tables, False))

    def test_partial_labels_remain_available_through_retry_and_backoff(self):
        clock = [100.]
        first = {'ui/spray': {'kind': 'spray', 'label': 'Spray'}}
        complete = {**first, 'ui/plate': {'kind': 'nameplate', 'label': 'Plate'}}
        started, finish = Event(), Event()
        self.addCleanup(finish.set)
        attempt = [0]

        def build(*_args):
            attempt[0] += 1
            if attempt[0] == 1:
                return asset_labels._BuildResult(first, False)
            if attempt[0] == 2:
                started.set()
                finish.wait(5)
                raise OSError('temporary decoding failure')
            return asset_labels._BuildResult(complete, True)

        with (patch.multiple(asset_labels, _request=None, _snapshot_key=None, _snapshot=asset_labels._EMPTY,
                             _snapshot_complete=False, _inventory=asset_labels._EMPTY, _failed_key=None, _retry_after=0.0,
                             _retry_delay=0.0, _worker=None),
              patch.object(asset_labels, '_source', return_value=('same', [])),
              patch.object(asset_labels, 'monotonic', side_effect=lambda: clock[0]),
              patch.object(asset_labels, '_build', side_effect=build)):
            self.assertIs(asset_labels.get_labels(wait=True), first)
            self.assertFalse(asset_labels.labels_pending_for(first))
            self.assertEqual(asset_labels._retry_after, 130.)
            self.assertIs(asset_labels.get_labels(), first)
            self.assertEqual(attempt[0], 1)
            clock[0] = 130.
            self.assertIs(asset_labels.get_labels(), first)
            try:
                self.assertTrue(started.wait(5))
                self.assertTrue(asset_labels.labels_pending_for(first))
            finally:
                finish.set()
            self.assertIs(asset_labels.get_labels(wait=True), first)
            self.assertFalse(asset_labels.labels_pending_for(first))
            self.assertEqual(asset_labels._retry_after, 190.)
            clock[0] = 190.
            self.assertIs(asset_labels.get_labels(wait=True), complete)
            self.assertTrue(asset_labels.labels_pending_for(first))
            self.assertFalse(asset_labels.labels_pending_for(complete))

    def test_nonblocking_snapshot_publishes_once_and_tracks_game_changes(self):
        started, publish = Event(), Event()
        identity = ['first-game']
        first = {'ui/first': {'label': 'First', 'kind': 'spray'}}
        next_game = {'ui/second': {'label': 'Second', 'kind': 'nameplate'}}

        def build(ident, _paks, _language):
            started.set()
            publish.wait(5)
            return asset_labels._BuildResult(first if ident == 'first-game' else next_game, True)

        with patch.multiple(asset_labels, _request=None, _snapshot_key=None, _snapshot=asset_labels._EMPTY,
                            _snapshot_complete=False, _inventory=asset_labels._EMPTY, _failed_key=None, _retry_after=0.0,
                            _retry_delay=0.0, _worker=None):
            with patch.object(asset_labels, '_source', side_effect=lambda _lang: (identity[0], [])), \
                    patch.object(asset_labels, '_build', side_effect=build) as mocked:
                pending = asset_labels.get_labels()
                try:
                    self.assertTrue(started.wait(5))
                    self.assertEqual(pending, {})
                    self.assertTrue(asset_labels.labels_pending_for(pending))
                    self.assertIs(pending, asset_labels.get_labels())
                finally:
                    publish.set()
                self.assertIs(asset_labels.get_labels(wait=True), first)
                self.assertIs(asset_labels.get_labels(), first)
                self.assertTrue(asset_labels.labels_pending_for(pending))
                self.assertFalse(asset_labels.labels_pending_for(first))
                self.assertEqual(mocked.call_count, 1)
                identity[0] = 'updated-game'
                self.assertIs(asset_labels.get_labels(wait=True), next_game)
                self.assertEqual(mocked.call_count, 2)


if __name__ == '__main__':
    unittest.main()
