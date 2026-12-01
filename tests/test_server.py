"""Testes de server.py: exposição de arquivos, descoberta de jogos e framing WS."""

import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile

import server


class PublicPathTests(unittest.TestCase):
    ALLOWED = [
        "/", "", "/index.html", "/player.html", "/favicon.ico",
        "/engines/12.0/love.js", "/engines/lua/bit.lua",
        "/games/nogame.love", "/games/My Game", "/games/lovegui/",
        "/api/games", "/api/bridge_status", "/bridge", "/bridge/127.0.0.1:36963",
    ]
    DENIED = [
        "/.git/config", "/.git/HEAD", "/.gitignore", "/.htaccess",
        "/.vscode/settings.json", "/.github/workflows/tests.yml",
        "/server.py", "/start.bat", "/LICENSE", "/README.md",
        "/build_love12/love.wasm", "/docs/compile_instructions.md",
        "/tools/build-cache.cmake", "/__pycache__/server.cpython-314.pyc",
        "/games/../server.py", "/games/%2e%2e/server.py", "/%2e%2e/server.py",
        "/games/..%2fserver.py", "/./server.py",
    ]

    def test_allowed_paths(self):
        for path in self.ALLOWED:
            with self.subTest(path=path):
                self.assertTrue(server.is_public_path(path), path)

    def test_denied_paths(self):
        for path in self.DENIED:
            with self.subTest(path=path):
                self.assertFalse(server.is_public_path(path), path)

    def test_none_resolves_to_root(self):
        self.assertTrue(server.is_public_path(None))


class VersionMappingTests(unittest.TestCase):
    def test_conf_version_maps_to_available_engine(self):
        cases = {
            "": "12.0",
            "function love.conf(t) t.version = '11.5' end": "11.5",
            't.version = "11.3"': "11.5",
            "t.version = '0.10.2'": "11.5",
            "t.version = '12.0'": "12.0",
            "t.version = '12.1'": "12.0",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(server._version_from_conf(text), expected)


class DetectGamesTests(unittest.TestCase):
    @staticmethod
    def _make_love(path, conf_lua):
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("conf.lua", conf_lua)
            zf.writestr("main.lua", "-- demo")

    def test_merges_metadata_and_ignores_missing_files(self):
        original = server.GAMES_DIR
        with tempfile.TemporaryDirectory() as tmp:
            games_dir = os.path.join(tmp, "games")
            os.makedirs(games_dir)
            self._make_love(
                os.path.join(games_dir, "demo.love"),
                "function love.conf(t) t.version = '11.5' end",
            )
            project = os.path.join(games_dir, "project")
            os.makedirs(project)
            with open(os.path.join(project, "main.lua"), "w", encoding="utf-8") as f:
                f.write("-- main")
            with open(os.path.join(project, "conf.lua"), "w", encoding="utf-8") as f:
                f.write("function love.conf(t) t.version = '12.0' end")
            with open(os.path.join(games_dir, "games.json"), "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {"id": "demo", "filename": "games/demo.love", "title": "Custom Title"},
                        {"id": "ghost", "filename": "games/ghost.love", "title": "Ghost"},
                    ],
                    f,
                )
            server.GAMES_DIR = games_dir
            try:
                games = server.detect_games()
            finally:
                server.GAMES_DIR = original

        by_file = {g["filename"]: g for g in games}
        self.assertIn("games/demo.love", by_file)
        self.assertIn("games/project", by_file)
        self.assertNotIn("games/ghost.love", by_file)
        self.assertEqual(by_file["games/demo.love"]["title"], "Custom Title")
        self.assertEqual(by_file["games/demo.love"]["recommendedVersion"], "11.5")
        self.assertEqual(by_file["games/project"]["title"], "project")
        self.assertEqual(by_file["games/project"]["recommendedVersion"], "12.0")
        self.assertTrue(by_file["games/demo.love"]["size"].endswith("KB"))


class WebSocketFrameTests(unittest.TestCase):
    @staticmethod
    def _roundtrip(payload):
        sender_sock, receiver_sock = socket.socketpair()
        sender_sock.settimeout(10)
        receiver_sock.settimeout(10)

        def sender():
            try:
                server.ws_send_frame(sender_sock, payload)
            finally:
                sender_sock.close()

        thread = threading.Thread(target=sender, daemon=True)
        thread.start()
        try:
            opcode, data = server.ws_recv_frame(receiver_sock)
        finally:
            receiver_sock.close()
            thread.join(10)
        return opcode, data

    def test_binary_frames_roundtrip(self):
        for size in (0, 1, 125, 126, 1000, 65545):
            with self.subTest(size=size):
                payload = b"x" * size
                opcode, data = self._roundtrip(payload)
                self.assertEqual(opcode, 0x2)
                self.assertEqual(data, payload)


class _QuietHandler(server.LoveHTTPRequestHandler):
    def log_message(self, *args):  # mantém a saída dos testes limpa
        pass


class HTTPIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), _QuietHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(5)

    def _get(self, path):
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        try:
            with urllib.request.urlopen(url, timeout=10) as res:
                return res.status, res.headers, res.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read()

    def test_public_assets_are_served(self):
        for path in ("/index.html", "/player.html", "/engines/manifest.json", "/games/games.json"):
            with self.subTest(path=path):
                self.assertEqual(self._get(path)[0], 200, path)

    def test_engine_binaries_are_served_with_coop_coep(self):
        status, headers, _ = self._get("/engines/12.0/love.js")
        self.assertEqual(status, 200)
        self.assertIn("Cross-Origin-Opener-Policy", headers)
        self.assertIn("Cross-Origin-Embedder-Policy", headers)

    def test_private_paths_are_hidden(self):
        for path in (
            "/.git/config",
            "/server.py",
            "/docs/compile_instructions.md",
            "/tools/build-cache.cmake",
            "/build_love12/love.wasm",
        ):
            with self.subTest(path=path):
                self.assertEqual(self._get(path)[0], 404, path)

    def test_head_requests_are_filtered_too(self):
        request = urllib.request.Request(
            "http://127.0.0.1:%d/server.py" % self.port, method="HEAD"
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()

