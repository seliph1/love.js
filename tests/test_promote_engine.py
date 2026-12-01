"""Testes de tools/promote_engine.py em raízes temporárias isoladas."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMOTE = os.path.join(ROOT, "tools", "promote_engine.py")


class PromoteEngineTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="promote_test_")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(self._path("tools"))
        shutil.copy2(PROMOTE, self._path("tools", "promote_engine.py"))
        for sub in ("dev", "prod"):
            os.makedirs(self._path("engines", sub))
        manifest = {
            "schema": 1,
            "default": "prod",
            "engines": [
                {"id": "prod", "label": "Prod", "dir": "engines/prod", "runtime": "love12", "status": "production"},
                {"id": "dev", "label": "Dev", "dir": "engines/dev", "runtime": "love12", "status": "dev", "localOnly": True},
            ],
        }
        with open(self._path("engines", "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
            f.write("\n")

    # -- helpers ---------------------------------------------------------
    def _path(self, *parts):
        return os.path.join(self.root, *parts)

    def _write_engine(self, sub, payload, build_info=None):
        for name in ("love.js", "love.wasm"):
            with open(self._path("engines", sub, name), "wb") as f:
                f.write(payload)
        if build_info is not None:
            with open(self._path("engines", sub, "build-info.json"), "w", encoding="utf-8") as f:
                json.dump(build_info, f)

    def _sha(self, sub, name):
        with open(self._path("engines", sub, name), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def _read_manifest(self):
        with open(self._path("engines", "manifest.json"), encoding="utf-8") as f:
            return json.load(f)

    def _run(self, *extra):
        return subprocess.run(
            [sys.executable, self._path("tools", "promote_engine.py"), *extra],
            cwd=self.root,
            capture_output=True,
            text=True,
        )

    def _run_default(self, *extra):
        return self._run("--from", "engines/dev", "--to", "engines/prod", *extra)

    # -- tests -----------------------------------------------------------
    def test_identical_build_is_refused(self):
        self._write_engine("dev", b"A")
        self._write_engine("prod", b"A")
        manifest_before = open(self._path("engines", "manifest.json"), "rb").read()

        result = self._run_default()

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(open(self._path("engines", "manifest.json"), "rb").read(), manifest_before)
        self.assertFalse(os.path.exists(self._path("build_love12")))
        self.assertFalse(os.path.exists(self._path("engines", "prod", "build-info.json")))

    def test_promotes_with_backup_and_provenance(self):
        self._write_engine(
            "dev",
            b"NEW",
            {
                "commit": "abc1234",
                "loveCommit": "111aaaa",
                "megasourceCommit": "222bbbb",
                "builtAt": "2026-01-01T00:00:00Z",
            },
        )
        self._write_engine("prod", b"OLD")

        result = self._run_default()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._sha("prod", "love.js"), self._sha("dev", "love.js"))
        self.assertEqual(self._sha("prod", "love.wasm"), self._sha("dev", "love.wasm"))

        prod = next(e for e in self._read_manifest()["engines"] if e["id"] == "prod")
        self.assertTrue(prod.get("promotedAt"))
        self.assertEqual(prod["builtFrom"]["commit"], "abc1234")
        self.assertEqual(prod["builtFrom"]["loveCommit"], "111aaaa")
        self.assertEqual(prod["builtFrom"]["megasourceCommit"], "222bbbb")
        self.assertEqual(prod["sha256"]["love.js"], self._sha("dev", "love.js"))

        backups = os.listdir(self._path("build_love12", "previous"))
        self.assertEqual(len(backups), 1)
        with open(self._path("build_love12", "previous", backups[0], "love.js"), "rb") as f:
            self.assertEqual(f.read(), b"OLD")
        self.assertTrue(os.path.exists(self._path("engines", "prod", "build-info.json")))

    def test_dry_run_changes_nothing(self):
        self._write_engine("dev", b"NEW2")
        self._write_engine("prod", b"OLD2")
        before = self._sha("prod", "love.js")

        result = self._run_default("--dry-run")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._sha("prod", "love.js"), before)
        self.assertFalse(os.path.exists(self._path("build_love12")))

    def test_missing_source_points_to_build_script(self):
        shutil.rmtree(self._path("engines", "dev"))

        result = self._run_default()

        self.assertEqual(result.returncode, 1)
        self.assertIn("build_engine_windows.bat", result.stdout + result.stderr)

    def test_undeclared_directory_is_rejected(self):
        result = self._run("--from", "engines/nope", "--to", "engines/prod")
        self.assertEqual(result.returncode, 1)

    def test_cli_defaults_to_the_dev_channel(self):
        self._write_engine("dev", b"X")
        self._write_engine("prod", b"Y")

        result = self._run()  # sem --from/--to: usa os defaults do repositório

        self.assertEqual(result.returncode, 1)
        self.assertIn("engines/12.0-dev", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
