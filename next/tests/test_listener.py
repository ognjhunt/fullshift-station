"""Check the Windows startup hint without needing a particular port or a live station."""
import ctypes
import socket
import sys
import unittest
from unittest.mock import patch

from station import server


class ListenerHint(unittest.TestCase):
    def test_unoccupied_port_skips_only_the_connection_attempt(self):
        with patch.object(server.sys, "platform", "win32"), patch.object(server, "_unused_port", return_value=True), \
                patch.object(server, "HTTPConnection") as connect:
            self.assertIsNone(server._there(8760))
            connect.assert_not_called()

    def test_use_the_normal_handshake_whenever_a_listener_is_possible(self):
        for platform, available in [("win32", False), ("linux", True), ("darwin", True)]:
            with self.subTest(platform=platform), patch.object(server.sys, "platform", platform), \
                    patch.object(server, "_unused_port", return_value=available) as probe, \
                    patch.object(server, "HTTPConnection") as connect:
                client = connect.return_value
                client.getresponse.return_value.read.return_value = b'{"it":"some other service"}'
                with patch.object(server, "_key", return_value="test"):
                    self.assertIsNone(server._there(8760))
                connect.assert_called_once_with("127.0.0.1", 8760, timeout=1.5)
                client.close.assert_called_once()
                self.assertEqual(probe.called, platform == "win32")

    def test_only_a_complete_snapshot_can_skip_a_connection(self):
        def snapshot(rows, status=0, count=None, delta=0):
            def query(buf, size, ordered, family, kind, reserved):
                self.assertEqual((ordered, family, kind, reserved), (0, socket.AF_INET, 0, 0))
                data = buf._obj
                data.count = len(rows) if count is None else count
                for row, port in zip(data.rows, rows):
                    row.local_port = 0x98760000 | socket.htons(port)
                size._obj.value = 4 + 20 * len(rows) + delta
                return status
            return query
        for query, unused in [(snapshot([]), True), (snapshot([555, 8757]), False),
                              (snapshot([555, 8758]), True), (snapshot([], 122), False),
                              (snapshot([], 5), False), (snapshot([], count=50000), False),
                              (snapshot([555], delta=-1), False)]:
            with self.subTest(unused=unused), patch.object(ctypes, "WinDLL", create=True) as library:
                library.return_value.GetExtendedTcpTable = query
                self.assertIs(server._unused_port(8757), unused)
        with patch.object(ctypes, "WinDLL", create=True, side_effect=OSError("unavailable")):
            self.assertFalse(server._unused_port(8757))

    @unittest.skipUnless(sys.platform == "win32", "Windows IP Helper")
    def test_real_bound_and_listening_loopback_socket(self):
        with socket.socket() as local:
            local.bind(("127.0.0.1", 0))
            port = local.getsockname()[1]
            self.assertTrue(server._unused_port(port))
            local.listen()
            self.assertFalse(server._unused_port(port))
