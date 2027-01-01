# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import unittest

from scripts.audit_gallery_roster import installed_roster, representative_families, shader_families


def member(skin, findings=()):
    return {'skin': skin, 'mesh': f'mesh-{skin}', 'findings': list(findings)}


def group(group_id, family, priority, members, findings=()):
    return {'id': group_id, 'shader': family, 'priority': priority, 'members': members,
            'slot_count': len(members), 'findings': [
                {'code': code, 'level': level, 'count': count} for code, level, count in findings
            ]}


class GalleryRosterAuditTests(unittest.TestCase):
    def test_installed_roster_detects_heroes_from_index_not_catalogue(self):
        mount = 'Marvel/Content/Marvel/'
        entries = [(name, 'pak.utoc', mount) for name in (
            'Characters/1024/1024305/Meshes/SK_1024_10240305_Lobby.uasset',
            'Characters/1011/1011001/Meshes/10112/SK_10112_1011001_Lobby.uasset',
            'Characters/1011/1011001/Meshes/SK_1011_1011001.uasset',
            'Characters/1014/1014001/Materials/MI_Body.uasset',
        )]
        roster = installed_roster(entries)
        self.assertEqual(list(roster), ['1011', '1024'])
        self.assertEqual(roster['1011'][0], ['1011001', entries[1][0][:-7]])

    def test_families_roll_up_findings_across_heroes_without_double_counting_slots(self):
        first = member('1011001', ['normal-unbound', 'specular-unbound'])
        second = member('1024305', ['normal-unbound'])
        third = member('1024306', ['rim-shell'])
        groups = [group('a', 'M_Shared', 1, [first], [('normal-unbound', 'review', 1), ('specular-unbound', 'review', 1)]),
                  group('b', 'm_shared', 1, [second, third], [('normal-unbound', 'review', 1), ('rim-shell', 'intentional', 1)])]
        family, = shader_families(groups)
        self.assertEqual(family['heroes'], ['1011', '1024'])
        self.assertEqual(family['group_ids'], ['a', 'b'])
        self.assertEqual(family['slots'], 3)
        self.assertEqual(family['flagged_slots'], 2)
        self.assertEqual(family['findings'], {'normal-unbound': 2, 'specular-unbound': 1})

    def test_representatives_cover_different_families_and_keep_requested_controls(self):
        a, b, c, control = (member('1011001', ['unbound']), member('1011002', ['unbound']),
                             member('1024305', ['review']), member('1024306'))
        groups = [group('first', 'M_Fire', 2, [a], [('unbound', 'unsupported', 1)]),
                  group('second', 'M_Fire', 2, [b], [('unbound', 'unsupported', 1)]),
                  group('third', 'M_Glass', 1, [c], [('review', 'review', 1)]),
                  group('control', 'M_Body', 0, [control])]
        self.assertEqual(representative_families(groups, 2),
                         [(a['skin'], a['mesh']), (c['skin'], c['mesh'])])
        self.assertEqual(representative_families(groups, 1, [control['skin']]),
                         [(control['skin'], control['mesh'])])


if __name__ == '__main__':
    unittest.main()
