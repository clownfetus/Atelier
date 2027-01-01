# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Unit tests for Showcase 2.0 positioning, material matching and WebM capture."""
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent.parent


class ShowcaseCompareTests(unittest.TestCase):
    def test_duo_offsets_and_webm_mime_selection(self):
        script = """
            import { computeDuoOffsets, pickWebmMimeType } from './gui/viewport-showcase-compare.js';
            const layout = computeDuoOffsets(1.2, 0.3);
            const fallbackLayout = computeDuoOffsets(NaN);
            const vp9 = pickWebmMimeType({ isTypeSupported: m => m === 'video/webm;codecs=vp9' });
            const vp8 = pickWebmMimeType({ isTypeSupported: m => m === 'video/webm;codecs=vp8' });
            const none = pickWebmMimeType(null);
            console.log(JSON.stringify({ layout, fallbackLayout, vp9, vp8, none }));
        """
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout.strip())
        self.assertLess(data["layout"]["originalX"], 0)
        self.assertGreater(data["layout"]["editedX"], 0)
        self.assertAlmostEqual(data["layout"]["originalX"], -data["layout"]["editedX"], places=5)
        self.assertGreater(data["fallbackLayout"]["editedX"], 0)
        self.assertEqual(data["vp9"], "video/webm;codecs=vp9")
        self.assertEqual(data["vp8"], "video/webm;codecs=vp8")
        self.assertEqual(data["none"], "")

    def test_legacy_original_matches_names_when_edited_material_order_differs(self):
        script = """
            import assert from 'node:assert/strict';
            import * as THREE from './gui/vendor/three/three.module.min.js';
            import { createShowcaseDuo } from './gui/viewport-showcase-compare.js';

            const body = 'Characters/Fixture/Body';
            const weapon = 'Characters/Fixture/Weapon';
            const materials = {
                [weapon + '::0']: { mesh_game_rel: weapon, slot_name: 'Coat', id: 'weapon' },
                [body + '::0']: { mesh_game_rel: body, slot_name: 'Boots', slot_index: 0, id: 'boots' },
                [body + '::1']: { mesh_game_rel: body, slot_name: 'Coat', slot_index: 1, id: 'coat' },
                [body + '::2']: { mesh_game_rel: body, slot_name: 'Glove', id: 'left' },
                [body + '::3']: { mesh_game_rel: body, slot_name: 'Glove', id: 'right' },
                Belt: { id: 'belt' },
            };
            const original = new THREE.Group();
            const definitions = [
                { name: 'COAT' },
                { name: 'Boots' },
                { name: 'Coat', extras: { atelier_slot_index: 0 } },
                { name: 'Glove' },
                { name: 'Belt' },
                // Lobby rim shells have no editable row. Raw vertex data is not a visible surface.
                { name: 'MI_Example_Rim_HeroDetails', extras: { atelier_slot_index: 12 } },
                { name: 'MI_RIMLIGHT' },
                { name: 'MI_Trim', extras: { atelier_slot_index: 14 } },
                { name: 'MI_Unknown', extras: { atelier_slot_index: 15 } },
            ];
            const associations = new Map();
            definitions.forEach(({name}, index) => {
                const material = new THREE.MeshStandardMaterial({name});
                associations.set(material, {materials: index});
                original.add(new THREE.Mesh(new THREE.BoxGeometry(), material));
            });
            class FixtureLoader {
                async loadAsync() {
                    return { scene: original, parser: { associations, json: { materials: definitions } } };
                }
            }

            const selected = [], repairs = [];
            const comparison = createShowcaseDuo({
                THREE, GLTFLoader: FixtureLoader, modelRoot: new THREE.Group(),
                objects: () => [], primaryMeshRel: () => body, materials: () => ({data: materials}),
                applySurface: (_, info) => selected.push(info.id),
                repairPreviewNormals: (geometry, path) => repairs.push([geometry, path]),
            });
            assert.equal(await comparison.toggle(), true);
            assert.deepEqual(selected, ['coat', 'boots', 'boots', 'belt']);
            assert.deepEqual(repairs, original.children.map(mesh => [mesh.geometry, body]));
            assert.deepEqual(original.children.map(mesh => mesh.material.visible),
                [true, true, true, true, true, false, false, true, true]);
            comparison.clear();
        """
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
