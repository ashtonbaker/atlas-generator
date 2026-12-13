import sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
from country_registry import WORLD, discover
from world_render import valid_receipt, dump, sha

class WorldTests(unittest.TestCase):
    def test_registry_scope_and_aliases(self):
        self.assertEqual(len(WORLD),195)
        rows=[dict(ADM0_A3='PSX' if x=='PSE' else 'SDS' if x=='SSD' else x,ISO_A3_EH=x,UN_A3='-99',ISO_N3_EH='275' if x=='PSE' else '728' if x=='SSD' else '1',POP_EST=1000000,NAME_EN=x,ADMIN=x) for x in WORLD]
        with patch('country_registry.gpd.read_file',return_value=pd.DataFrame(rows)):
            registry=discover(Path('.'))
        self.assertEqual(len(registry),195)
        self.assertEqual(next(r['code'] for r in registry if r['iso']=='PSE'),'PSX')
        self.assertEqual(next(r['unloc'] for r in registry if r['iso']=='SSD'),728)
    def test_receipt_detects_changed_output(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t); f=p/'map.png'; f.write_bytes(b'original'); receipt=p/'complete.json'
            dump(receipt,{'key':'abc','files':{f.name:sha(f)}})
            self.assertTrue(valid_receipt(receipt,'abc',[f]))
            self.assertFalse(valid_receipt(receipt,'different',[f]))
            f.write_bytes(b'changed'); self.assertFalse(valid_receipt(receipt,'abc',[f]))
            f.unlink(); self.assertFalse(valid_receipt(receipt,'abc',[f]))
