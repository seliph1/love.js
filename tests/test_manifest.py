"""Valida engines/manifest.json contra o conteúdo real do repositório."""

import hashlib
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, "engines", "manifest.json")


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(MANIFEST, encoding="utf-8") as f:
            cls.manifest = json.load(f)
        cls.engines = cls.manifest["engines"]

    def test_ids_are_unique(self):
        ids = [e["id"] for e in self.engines]
        self.assertEqual(len(ids), len(set(ids)), "engine ids must be unique")

    def test_required_fields(self):
        for engine in self.engines:
            with self.subTest(engine=engine["id"]):
                self.assertTrue(engine.get("label"))
                self.assertIn(engine.get("runtime"), ("love11", "love12"))
                self.assertIn(engine.get("status"), ("production", "dev"))
                self.assertTrue(engine.get("dir", "").startswith("engines/"))

    def test_default_engine_exists(self):
        self.assertIn(self.manifest["default"], {e["id"] for e in self.engines})

    def test_shipped_engines_exist_on_disk(self):
        for engine in self.engines:
            if engine.get("localOnly"):
                continue
            with self.subTest(engine=engine["id"]):
                self.assertTrue(os.path.isdir(os.path.join(ROOT, engine["dir"])))

    def test_local_only_engines_do_not_claim_hashes(self):
        for engine in self.engines:
            if engine.get("localOnly"):
                with self.subTest(engine=engine["id"]):
                    self.assertFalse(engine.get("sha256"))

    def test_production_hashes_match_disk(self):
        for engine in self.engines:
            if engine.get("localOnly"):
                continue
            self.assertTrue(engine.get("sha256"), engine["id"])
            for name, expected in engine["sha256"].items():
                with self.subTest(engine=engine["id"], file=name):
                    path = os.path.join(ROOT, engine["dir"], name)
                    with open(path, "rb") as f:
                        actual = hashlib.sha256(f.read()).hexdigest()
                    self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
