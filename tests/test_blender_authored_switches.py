import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atelier.handlers import custom_texture, material, meshmat


def properties(**fields):
    return [{'Name': key, 'Value': value} for key, value in fields.items()]


def switch(name, value, *, override=True, association='GlobalParameter'):
    return {'Value': properties(Value=value, bOverride=override,
                                ParameterInfo=properties(Name=name, Association=association))}


class AuthoredMaterialSwitchesTest(unittest.TestCase):
    def test_child_false_override_and_inherited_runtime_switches(self):
        child, parent = 'Materials/MI_Child', 'Materials/MI_Parent'
        child_document = {
            'Exports': [{'Data': properties(Parent=-1, StaticParametersRuntime=properties(StaticSwitchParameters=[
                switch('Use Dyeing', False),
                switch('Local Only', True, association='LayerParameter'),
                switch('Use 2 Layers', False, override=False),
            ]))}],
            'Imports': [{'ObjectName': 'MI_Parent', 'ClassName': 'MaterialInstanceConstant', 'OuterIndex': 0}],
        }
        parent_document = {'Exports': [{'Data': properties(StaticParameters=properties(StaticSwitchParameters=[
            switch('UseDyeing', True), switch('Use 2 Layers', True),
        ]))}], 'Imports': []}

        with TemporaryDirectory() as directory:
            paths = {child: Path(directory) / 'child.json', parent: Path(directory) / 'parent.json'}
            for key, document in ((child, child_document), (parent, parent_document)):
                paths[key].write_text(json.dumps(document), encoding='utf-8')
            with (patch.object(material, 'mat_json', side_effect=lambda key, **_: paths[key]),
                  patch.object(meshmat, '_mi_from_imports', return_value=parent),
                  patch.object(custom_texture, 'assignments', return_value={})):
                snapshot = meshmat.material_snapshot(child)

        self.assertEqual(snapshot['switches'], {'Use Dyeing': False, 'Use 2 Layers': True})


if __name__ == '__main__':
    unittest.main()
