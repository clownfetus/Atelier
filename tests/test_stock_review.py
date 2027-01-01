# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic stock directory and publication checks at the paired-save boundary."""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

import test_asset_integration_safety as boundary
from test_asset_integration_safety import asset_evidence, material_pairing, stock
from atelier import index, jobs, material_owners
from atelier.handlers import costume_components


class Directory(unittest.TestCase):
    def setUp(self):
        self.case = boundary.PairedSave()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.toc = self.case.toc

    def test_unlisted_patch_export_cannot_hide_a_replacement_of_the_lobby_package(self):
        # Valid directory and header, except the patch omits the name of a
        # real export with the same ID as an indexed package in the base.
        stock._container(self.toc, 200, {stock._OTHER: (stock._MASTER,), stock._DST: (stock._MASTER,)},
                         unlisted=stock._DST)
        data = self.toc.with_suffix('.ucas')
        data.write_bytes(data.read_bytes().replace(stock._DST.encode(), b'!' * len(stock._DST)))
        store = material_owners.stock(material_owners.installation())
        with self.subTest('directory'):
            self.assertFalse(store.directory_complete)
        with self.subTest('ownership'):
            users = asset_evidence.references(stock._DST, asset_evidence.generation())
            self.assertNotEqual(users.outcome, 'complete')
        with self.subTest('editor'):
            proposal = material_pairing.review(stock._SRC, self.case.colours, {})
            self.assertEqual(proposal['action'], 'block')
            self.assertFalse(proposal.get('preselect'))

    def test_mounted_map_does_not_block_an_unrelated_verified_material(self):
        # Maps also have export chunks. The two additional stem characters
        # keep the binary directory's string length unchanged.
        stock._container(self.toc, 200, {stock._OTHER: ()})
        before = (stock._OTHER.rsplit('/', 1)[1] + '.uasset').encode()
        after = before.removesuffix(b'.uasset') + b'XX.umap'
        raw = self.toc.read_bytes()
        self.assertEqual(raw.count(before), 1)
        self.toc.write_bytes(raw.replace(before, after))
        store = material_owners.stock(material_owners.installation())
        self.assertTrue(store.directory_complete)
        self.assertTrue(store.map_conflict(stock._OTHER + 'XX'))
        self.assertTrue(store.map_conflict(stock._OTHER.lower() + 'xx'))
        self.assertFalse(store.map_conflict(stock._OTHER))
        result = self.case.save(lambda *args: None)
        self.assertEqual(result['lobby_saved'], stock._DST)

    def test_draft_review_revokes_preselection_when_another_lobby_importer_appears(self):
        source, target = stock._SRC, stock._DST
        opening = material_pairing.review(source, {}, {})
        self.assertEqual(opening['action'], 'allow')
        replacement = self.case.root / 'replacement.utoc'
        stock._container(replacement, 200, {stock._OTHER: (target,)})
        payload = self.toc.with_suffix('.ucas')
        prior = payload.stat()
        updated = replacement.with_suffix('.ucas').read_bytes()
        self.assertEqual(len(updated), prior.st_size)
        payload.write_bytes(updated)
        os.utime(payload, ns=(prior.st_atime_ns, prior.st_mtime_ns))
        users = asset_evidence.references(target, asset_evidence.generation())
        self.assertIn(stock._OTHER, users.importers)
        with self.assertRaises(ValueError):
            material_pairing.review(source, self.case.colours, {}, previous=opening['review_id'])
        self.assertEqual(material_pairing.review(source, self.case.colours, {})['action'], 'block')


class Publication(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(stock.stock())
        asset_evidence.invalidate()
        self.addCleanup(asset_evidence.invalidate)
        self.generation = asset_evidence.generation()
        self.target = asset_evidence._scope(self.generation, stock._SKIN, stock._FORMS)

    def snapshot(self):
        return asset_evidence.snapshot(stock._SKIN, stock._FORMS, generation=self.generation)

    def during_publication(self, change):
        replace = os.replace

        def interrupt(source, destination):
            if Path(destination) == self.target:
                change()
            replace(source, destination)

        return patch.object(os, 'replace', interrupt)

    def test_cancelling_the_final_snapshot_rename_cannot_supply_the_retry(self):
        cancelled = threading.Event()
        with (jobs.cancellation_scope(cancelled), self.during_publication(cancelled.set),
              self.assertRaises(jobs.Cancelled)):
            self.snapshot()
        with self.subTest('published file'):
            self.assertFalse(self.target.exists())
        with patch.object(costume_components, 'stock_evidence', wraps=costume_components.stock_evidence) as build:
            self.assertEqual(self.snapshot().outcome, 'complete')
            self.assertEqual(build.call_count, 1)

    def test_new_importer_during_final_rename_cannot_publish_a_complete_snapshot(self):
        def change():
            stock._container(self.root / 'Paks' / 'patch_P.utoc', 200, {stock._OTHER: (stock._DST,)})

        with self.during_publication(change):
            self.assertEqual(self.snapshot().outcome, 'stale')
        self.assertFalse(self.target.exists())

    def test_missing_change_counter_needs_current_export_bytes_before_reuse(self):
        def coarse_stamp(path, info):
            return info.st_size, info.st_mtime_ns, None

        with patch.object(index, 'file_stamp', coarse_stamp):
            before = self.snapshot()
            self.assertTrue(asset_evidence.revalidate(before))
            # Only the Lobby export changes. Directory and reverse header
            # remain byte-identical and there is no usable change counter.
            payload = self.root / 'Paks' / 'pakchunkBase.ucas'
            original = payload.stat()
            data = payload.read_bytes()
            name = stock._DST.encode()
            self.assertEqual(data.count(name), 1)
            changed = b'?' * len(name)
            payload.write_bytes(data.replace(name, changed))
            os.utime(payload, ns=(original.st_atime_ns, original.st_mtime_ns))
            self.assertEqual(self.generation, asset_evidence.generation())
            current = self.snapshot()
            if current.outcome == 'complete':
                [asset] = [a for a in current.assets if a.path == stock._DST]
                self.assertEqual(asset.digest, sha256(changed).hexdigest())
            self.assertFalse(asset_evidence.revalidate(before))

    def test_missing_change_counter_cannot_join_old_lobby_facts_to_new_actor_bytes(self):
        payload = self.root / 'Paks' / 'pakchunkBase.ucas'
        lobby = next(b for b in stock._STOCK.bindings if b.form == 'lobby')
        name = lobby.actor.encode()
        self.assertEqual(payload.read_bytes().count(name), 1)
        read, stamp = costume_components.stock_evidence, index.file_stamp

        def coarse_stamp(path, info):
            if Path(path) == payload:
                return info.st_size, info.st_mtime_ns, None
            return stamp(path, info)

        def change_actor_after_decode(*args):
            # Simulate an actor in build A but absent in build B. The first
            # decode finishes just as that export changes in the same UCAS.
            data = payload.read_bytes()
            facts = read(*args)
            if name not in data:
                return replace(facts, bindings=tuple(row for row in facts.bindings if row.form != 'lobby'))
            prior = payload.stat()
            payload.write_bytes(data.replace(name, b'?' * len(name)))
            os.utime(payload, ns=(prior.st_atime_ns, prior.st_mtime_ns))
            return facts

        with (patch.object(index, 'file_stamp', coarse_stamp),
              patch.object(costume_components, 'stock_evidence', change_actor_after_decode)):
            mixed = self.snapshot()
            self.assertNotEqual(mixed.outcome, 'complete')
            self.assertFalse(asset_evidence.revalidate(mixed))


if __name__ == '__main__':
    unittest.main()
