#!/usr/bin/env python3
"""Executa toda a suíte: unittest (Python) + harness Node do player.

Uso:
    python tests/run_all.py

Zero dependências externas. Retorna código != 0 se algo falhar.
"""

import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def run_python_tests():
    suite = unittest.TestLoader().discover(os.path.join(ROOT, "tests"), top_level_dir=ROOT)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return result.wasSuccessful()


def run_node_tests():
    node = shutil.which("node")
    if not node:
        print("\n[aviso] Node.js não encontrado; testes JS não executados.")
        return None
    script = os.path.join(ROOT, "tests", "test_player_engines.js")
    return subprocess.run([node, script], cwd=ROOT).returncode == 0


def main():
    ok_python = run_python_tests()
    ok_node = run_node_tests()
    ok = ok_python and ok_node is not False
    print("\nRESULTADO:", "OK" if ok else "FALHOU")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
