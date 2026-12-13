import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
from data_paths import resolve_gdb, hydro_layer

class FileGDBTests(unittest.TestCase):
    def test_nested_and_direct(self):
        with tempfile.TemporaryDirectory() as td:
            outer = Path(td) / 'HydroLAKES.gdb'
            inner = outer / 'extracted' / 'HydroLAKES.gdb'
            inner.mkdir(parents=True)
            (inner/'a00000001.gdbtable').touch()
            self.assertEqual(resolve_gdb(outer), inner)
            self.assertEqual(resolve_gdb(inner), inner)
            with patch('data_paths.pyogrio.list_drivers', return_value={'OpenFileGDB':'rw'}), patch('data_paths.pyogrio.list_layers', return_value=[('metadata',None),('lakes','MultiPolygon')]), patch('data_paths.pyogrio.read_info', return_value={'fields':['Lake_name','Lake_area']}):
                self.assertEqual(hydro_layer(outer,['Lake_area']), (inner,'lakes'))
    def test_incomplete_and_ambiguous(self):
        with tempfile.TemporaryDirectory() as td:
            outer=Path(td)
            with self.assertRaises(ValueError): resolve_gdb(outer)
            for name in ['a.gdb','b.gdb']:
                (outer/name).mkdir(); (outer/name/'a.gdbtable').touch()
            with self.assertRaises(ValueError): resolve_gdb(outer)
