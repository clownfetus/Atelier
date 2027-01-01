# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic pair used by direct editor checks and the disposable route tests."""
from contextlib import ExitStack
from copy import deepcopy
from unittest.mock import patch

from test_asset_contract import surface, _MASTER, _SRC, _DST, _TEXTURE


def document(path, rgba=(1, 1, 1, 0), *, master=_MASTER, texture=_TEXTURE, scalar=.70263245):
    def parameter(name, value):
        return {'Value': [{'Name': 'ParameterInfo', 'Value': [
            {'Name': 'Name', 'Value': name}, {'Name': 'Association', 'Value': 'GlobalParameter'},
            {'Name': 'Index', 'Value': -1}]}, {'Name': 'ParameterValue', 'IsZero': False, 'Value': value}]}

    def vector(name, value):
        return parameter(name, [{'Value': dict(zip('RGBA', value))}])

    def package(rel):
        return {'ClassName': 'Package', 'ObjectName': '/Game/Marvel/' + rel, 'OuterIndex': 0}

    return {'FolderName': '/Game/Marvel/' + path,
            'Imports': [{'ObjectName': 'MaterialInstanceConstant', 'ClassName': 'Class', 'OuterIndex': 0},
                        package(master), {'ObjectName': master.rsplit('/', 1)[1], 'ClassName': 'Material',
                                          'OuterIndex': -2},
                        package(texture), {'ObjectName': texture.rsplit('/', 1)[1], 'ClassName': 'Texture2D',
                                           'OuterIndex': -4}],
            'Exports': [{'ObjectName': path.rsplit('/', 1)[1], 'OuterIndex': 0, 'ClassIndex': -1,
                         '$type': 'UAssetAPI.ExportTypes.NormalExport, UAssetAPI',
                         'Data': [{'Name': 'Parent', 'Value': -3},
                                  {'Name': 'VectorParameterValues', 'Value': [
                                      vector('BaseTint', rgba), vector('Glow', (8.25, 1, 0, .43))]},
                                  {'Name': 'ScalarParameterValues', 'Value': [parameter('Speed', scalar)]},
                                  {'Name': 'TextureParameterValues', 'Value': [parameter('BaseColor', -5)]},
                                  {'Name': 'BasePropertyOverrides', 'Value': [{'Name': 'TwoSided', 'Value': True}]},
                                  {'Name': 'StaticParametersRuntime', 'Value': [{'Name': 'Switch', 'Value': True}]}]}]}


class StockPair(ExitStack):
    def __init__(self):
        super().__init__()
        from atelier.handlers import material_pairing
        material_pairing.invalidate()
        self.callback(material_pairing.invalidate)
        self.stock, _ = surface()
        self.documents = {_SRC: document(_SRC), _DST: document(_DST, (1, 1, 1, .13794598))}
        self.generation = self.enter_context(patch('atelier.asset_evidence.generation', return_value=self.stock.generation))
        self.snapshot = self.enter_context(patch('atelier.asset_evidence.snapshot', return_value=self.stock))
        self.enter_context(patch('atelier.asset_evidence.review_current',
                                 side_effect=lambda snapshot: snapshot.generation == self.generation()))
        self.revalidate = self.enter_context(patch('atelier.asset_evidence.revalidate', return_value=True))
        self.owners = self.enter_context(patch('atelier.material_owners.verify', return_value=('fixture',)))
        self.bindings = self.enter_context(patch('atelier.handlers.meshstudio.material_bindings', side_effect=self.layout))
        self.read = self.enter_context(patch('atelier.handlers.material.read_indexed_material_document',
                                             side_effect=self.original))

    def original(self, path, container, mount):
        if container != 'Test.utoc' or mount != 'Marvel/Content/Marvel/':
            raise AssertionError('Expected the exact indexed winner')
        return deepcopy(self.documents[path])

    def layout(self, skin, records, *, stock_slots):
        if skin != self.stock.skin_id or not stock_slots:
            raise AssertionError('Expected this costume and its installed slots')
        return [dict(mesh_game_rel=row.mesh, slot_index=row.slot_index, slot_name=row.slot,
                     game_rel=row.material, mapping_via='imports')
                for row in self.stock.bindings if row.mesh == records[0]['game_rel']]
