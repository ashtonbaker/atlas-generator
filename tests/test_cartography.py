"""Regression checks for atlas symbol and physical-label policies."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
from atlas_pipeline import CITY_CLASSES, city_class, study_land_region


class CartographyTests(unittest.TestCase):
    def test_city_symbols_are_distinct(self):
        self.assertEqual(len({(c[1], c[3]) for c in CITY_CLASSES}), len(CITY_CLASSES))
        for population, label in [(0, '<100K'), (99999, '<100K'), (100000, '100K–1M'),
                                  (999999, '100K–1M'), (1000000, '1–5M'),
                                  (4999999, '1–5M'), (5000000, '5M+'), (10000000, '5M+')]:
            self.assertEqual(city_class(population)[-1], label)

    def test_land_region_policy(self):
        for kind, name in [('Plain', 'Atlantic coastal plain'), ('Pen/cape', 'Mainland Southeast Asia'),
                           ('Geoarea', 'Balochistan')]:
            self.assertFalse(study_land_region(kind, name))
        for kind, name in [('Plain', 'Great Plains'), ('Plain', 'Indo-Gangetic Plain'),
                           ('Range/mtn', 'Rocky Mountains'), ('Desert', 'Gobi'),
                           ('Pen/cape', 'Malay Peninsula'), ('Delta', 'Nile Delta')]:
            self.assertTrue(study_land_region(kind, name))
