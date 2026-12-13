"""Offline Anki export integration: tiny synthetic plates, real .apkg package."""
import json
import re
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from anki_export import export_deck, sha, validate_pair, load_registry, DECK_ID, MODEL_ID


class AnkiExportTests(unittest.TestCase):
    def fixture(self, root, color="white"):
        row = {"code": "PSX", "iso": "PSE", "name": "Palestine"}
        registry = root / "registry.json"
        registry.write_text(json.dumps([row]))
        maps = root / "maps"
        folder = maps / "PSX"
        folder.mkdir(parents=True, exist_ok=True)
        files = {}
        for side, fill in (("front", color), ("back", "blue")):
            p = folder / f"PSX_dense_{side}.png"
            Image.new("RGB", (50, 40), fill).save(p)
            files[p.name] = sha(p)
        (folder / "complete.json").write_text(json.dumps({
            "result": {"country": "PSX", "iso": "PSE", "status": "ok"},
            "files": files
        }))
        return row, registry, maps

    def inspect(self, path, root):
        with zipfile.ZipFile(path) as z:
            self.assertIsNone(z.testzip())
            media = json.loads(z.read("media"))
            self.assertEqual(len(media), 2)
            for n in media:
                self.assertIn(n, z.namelist())
            db = root / "check.anki2"
            db.write_bytes(z.read("collection.anki2"))
        with sqlite3.connect(db) as conn:
            guid, mid, fields = conn.execute("select guid, mid, flds from notes").fetchone()
            self.assertEqual(mid, MODEL_ID)
            self.assertEqual(conn.execute("select count(*) from notes").fetchone()[0], 1)
            self.assertEqual(conn.execute("select did from cards").fetchone()[0], DECK_ID)
        refs = set(re.findall(r'<img src="([^"]+)"', fields))
        self.assertEqual(refs, set(media.values()))
        self.assertIn("Palestine", fields)
        return guid, refs

    def test_export_and_update_stable_guid_new_media(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            row, registry, maps = self.fixture(root)
            out = root / "world.apkg"
            self.assertEqual(export_deck(registry, maps, out)["countries"], 1)
            guid, refs = self.inspect(out, root)
            self.fixture(root, color="red")
            export_deck(registry, maps, out)
            new_guid, new_refs = self.inspect(out, root)
            self.assertEqual(guid, new_guid)
            self.assertEqual(len(refs.intersection(new_refs)), 1)
            self.assertNotEqual(refs, new_refs)

    def test_invalid_receipt_preserves_previous_deck(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            row, registry, maps = self.fixture(root)
            out = root / "world.apkg"
            out.write_bytes(b"previous")
            p = maps / "PSX" / "PSX_dense_front.png"
            p.write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "checksum"):
                validate_pair(row, maps)
            with self.assertRaisesRegex(ValueError, "countries invalid"):
                export_deck(registry, maps, out)
            self.assertEqual(out.read_bytes(), b"previous")

    def test_registry_and_jpeg_option(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _, registry, maps = self.fixture(root)
            self.assertEqual(load_registry(registry, ["PSE"])[0]["code"], "PSX")
            with self.assertRaisesRegex(ValueError, "Unknown country"):
                load_registry(registry, ["CHE"])
            out = root / "world.apkg"
            export_deck(registry, maps, out, only=["PSX"], jpeg_quality=94)
            _, refs = self.inspect(out, root)
            self.assertTrue(all(p.endswith(".jpg") for p in refs))
