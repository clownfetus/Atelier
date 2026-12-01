"""Installed table labels use authored package links and the game’s localised names."""
from threading import Event
import unittest
from unittest.mock import patch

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

    def test_nonblocking_snapshot_publishes_once_and_tracks_game_changes(self):
        started, publish = Event(), Event()
        identity = ['first-game']
        first = {'ui/first': {'label': 'First', 'kind': 'spray'}}
        next_game = {'ui/second': {'label': 'Second', 'kind': 'nameplate'}}

        def build(ident, _paks, _language):
            started.set()
            publish.wait(5)
            return first if ident == 'first-game' else next_game

        with patch.multiple(asset_labels, _request=None, _snapshot_key=None, _snapshot=asset_labels._EMPTY,
                            _failed_key=None, _retry_after=0.0, _worker=None):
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
