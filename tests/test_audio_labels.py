# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Excel export, exact clip matching and offline cache behaviour for sheet labels."""
from io import BytesIO
import tempfile
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

from atelier import config
from atelier.handlers import audio_labels


def _export(tables):
    output = BytesIO()
    sheet_entries, relationships = [], []
    xmlns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    with ZipFile(output, 'w') as archive:
        for index, (name, rows) in enumerate(tables, 1):
            sheet_entries.append(f'<sheet name="{escape(name)}" r:id="r{index}"/>')
            relationships.append(f'<Relationship Id="r{index}" Target="worksheets/sheet{index}.xml"/>')
            xml = [f'<worksheet xmlns="{xmlns}"><sheetData>']
            for number, row in enumerate(rows, 1):
                xml.append('<row>')
                for column, value in zip('ABC', row):
                    cell = f'<c r="{column}{number}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'
                    xml.append(cell)
                xml.append('</row>')
            xml.append('</sheetData></worksheet>')
            archive.writestr(f'xl/worksheets/sheet{index}.xml', ''.join(xml))
        archive.writestr('xl/workbook.xml',
                         f'<workbook xmlns="{xmlns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                         f'<sheets>{"".join(sheet_entries)}</sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships>' + ''.join(relationships) + '</Relationships>')
    return output.getvalue()


class AudioLabelsTests(unittest.TestCase):
    def test_startup_loads_the_sheet_once_and_uses_the_cache_afterwards(self):
        export = _export([('UI SFX', [('bnk', 'Decimal Wem ID', 'Event'), ('bnk_ui_battle', 42, 'Team ping')])])
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, '_CACHE', tmp):
            with patch.object(audio_labels, '_download', return_value=export) as download:
                self.assertEqual(audio_labels.refresh(initial=True), {'labels': 1, 'cached': False})
                with patch.object(audio_labels, '_initial_attempts', set()):
                    self.assertEqual(audio_labels.refresh(initial=True), {'labels': 1, 'cached': True})
                download.assert_called_once_with()

    def test_offline_startup_can_retry_on_a_later_launch(self):
        export = _export([('UI SFX', [('bnk', 'Decimal Wem ID', 'Event'), ('bnk_ui_battle', 42, 'Team ping')])])
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, '_CACHE', tmp):
            with patch.object(audio_labels, '_download', side_effect=OSError('offline')) as download:
                self.assertEqual(audio_labels.refresh(initial=True)['labels'], 0)
                self.assertEqual(audio_labels.refresh(initial=True)['labels'], 0)
                download.assert_called_once_with()
            with patch.object(audio_labels, '_initial_attempts', set()):
                with patch.object(audio_labels, '_download', return_value=export):
                    self.assertEqual(audio_labels.refresh(initial=True), {'labels': 1, 'cached': False})

    def test_workbook_reads_every_matching_tab_and_selects_the_exact_event(self):
        header = ('bnk', 'Decimal Wem ID-(FullName)', 'Event')
        banks = audio_labels.parse_workbook(_export([
            ('Hero SFX', [header, ('BNK_SFX_1048301.bnk (Costume)', '42-sfx_hero_ult', 'Ultimate activation'),
                          ('', '42-sfx_hero_other', 'Other ability'), ('', '43', '???')]),
            ('UI SFX', [header, ('bnk_ui_battle', '42', 'Team ping')]),
            ('!! MEDIA SFX !!', [header, ('No bnk', '55', 'Title music')]),
            ('!! KEY AUDIOS ID LIST (S9) !!', [
                ('# Example-bnk_sfx_1048301: 01',),
                ('Historical label-bnk_sfx_1048301: 42',),
                ('Charge attack-bnk_sfx_1048301 [for ally]: 66',),
            ]),
        ]))
        self.assertEqual(audio_labels.label_for(banks, 'bnk_sfx_1048301', 42, ['SFX_HERO_ULT']), 'Ultimate activation')
        self.assertEqual(audio_labels.label_for(banks, 'bnk_sfx_1048301', 42, ['sfx_hero_old']), '')
        self.assertEqual(audio_labels.label_for(banks, 'bnk_sfx_1048301', 42), '')
        self.assertEqual(audio_labels.label_for(banks, 'bnk_sfx_1048301', 43), '')
        self.assertEqual(audio_labels.label_for(banks, 'bnk_sfx_1048301', 66), 'Charge attack')
        self.assertEqual(audio_labels.label_for(banks, 'bnk_sfx_1048301', 1), '')
        self.assertEqual(audio_labels.label_for(banks, 'bnk_ui_battle', 42), 'Team ping')
        self.assertEqual(audio_labels.labels_for_streams(banks, [{'media_id': '55'}]), {'55': 'Title music'})
        self.assertEqual(audio_labels.labels_for_streams(banks, [{'media_id': '55'}] * 2), {})

    def test_unreachable_or_invalid_spreadsheet_keeps_the_last_successful_import(self):
        export = _export([('UI SFX', [('bnk', 'Decimal Wem ID', 'Event'), ('bnk_ui_battle', 42, 'Team ping')])])
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, '_CACHE', tmp):
            with patch.object(audio_labels, '_download', return_value=export):
                self.assertEqual(audio_labels.refresh(), {'labels': 1, 'cached': False})
            with patch.object(audio_labels, '_download', side_effect=OSError('offline')):
                self.assertEqual(audio_labels.refresh(), {'labels': 1, 'cached': True})
            with patch.object(audio_labels, '_download', return_value=b'invalid export'):
                self.assertEqual(audio_labels.refresh(), {'labels': 1, 'cached': True})
            self.assertEqual(audio_labels.label_for(audio_labels.load(), 'bnk_ui_battle', 42), 'Team ping')


if __name__ == '__main__':
    unittest.main()
