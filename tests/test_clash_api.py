import http.server
import os
import socket
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from signalloft import clash_api


class Controller(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Authorization")))
        self.send_response(self.server.status)
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *args):
        pass


class ControllerTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.current = str(root / "current.sock")
        self.legacy = str(root / "legacy.sock")
        self.custom = str(root / "custom.sock")
        self.enterContext(patch.object(clash_api, "DEFAULT_UNIX_SOCKET", self.current))
        self.enterContext(patch.object(clash_api, "LEGACY_UNIX_SOCKET", self.legacy))
        self.tcp = self.serve(("127.0.0.1", 0))
        self.clash = {"unix_socket": self.current, "secret": "test",
                      "api": f"http://127.0.0.1:{self.tcp.server_address[1]}"}
        self.cfg = {"clash": self.clash}

    def serve(self, address, status=200):
        cls = socketserver.UnixStreamServer if isinstance(address, str) else http.server.HTTPServer
        server = self.enterContext(cls(address, Controller))
        server.requests = []
        server.status = status
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def test_existing_config_finds_legacy_and_switches_back_without_restart(self):
        legacy = self.serve(self.legacy)
        self.assertEqual(clash_api.request(self.cfg, "/version"), {"ok": True})
        self.assertEqual(legacy.requests, [("/version", None)])
        current = self.serve(self.current)
        self.assertEqual(clash_api.request(self.cfg, "/version"), {"ok": True})
        self.assertEqual(current.requests, [("/version", "Bearer test")])
        self.assertEqual(self.tcp.requests, [])

    def test_missing_custom_path_prefers_current_over_legacy(self):
        self.clash["unix_socket"] = self.custom
        current = self.serve(self.current)
        legacy = self.serve(self.legacy)
        self.assertEqual(clash_api.request(self.cfg, "/version"), {"ok": True})
        self.assertEqual(current.requests, [("/version", None)])
        self.assertEqual(legacy.requests, [])
        self.assertEqual(self.tcp.requests, [])

    def test_stale_socket_falls_back_and_usage_tracks_the_connected_socket(self):
        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(self.current)
        self.serve(self.legacy)
        data, session = clash_api.request_with_session(self.cfg, "/connections")
        info = os.stat(self.legacy)
        self.assertEqual(data, {"ok": True})
        self.assertEqual(session, (info.st_dev, info.st_ino))
        self.assertEqual(self.tcp.requests, [])

    def test_custom_socket_wins_and_http_errors_are_not_replayed(self):
        self.clash["unix_socket"] = self.custom
        custom = self.serve(self.custom, 401)
        current = self.serve(self.current)
        self.assertIsNone(clash_api.request(self.cfg, "/version"))
        self.assertEqual(custom.requests, [("/version", "Bearer test")])
        self.assertEqual(current.requests, [])
        self.assertEqual(self.tcp.requests, [])

    def test_tcp_fallback_and_explicit_tcp_only(self):
        self.assertEqual(clash_api.request(self.cfg, "/version"), {"ok": True})
        self.clash["unix_socket"] = ""
        current = self.serve(self.current)
        self.assertEqual(clash_api.request(self.cfg, "/version"), {"ok": True})
        self.assertEqual(current.requests, [])
        self.assertEqual(self.tcp.requests, [("/version", "Bearer test")] * 2)

    def test_discovery_skips_symlinks(self):
        target = self.serve(self.custom)
        os.symlink(self.custom, self.legacy)
        self.assertEqual(clash_api.request(self.cfg, "/version"), {"ok": True})
        self.assertEqual(target.requests, [])
        self.assertEqual(len(self.tcp.requests), 1)
