"""Check interleaving and the stream fixture without FFmpeg or a socket."""
import sys
import unittest
from unittest.mock import Mock

from pair import BENCH

sys.path.insert(0, str(BENCH))
from rtsp import fragments, handshake


class Stream(unittest.TestCase):
    def test_fragmentation_preserves_every_byte_and_marks_only_the_ends(self):
        for length in (1, 1200, 1201, 1202, 2401, 2402, 99113):
            nal = b"\x65" + bytes(i % 256 for i in range(length-1))
            chunks = list(fragments(nal))
            if length <= 1200:
                self.assertEqual(chunks, [nal])
                continue
            self.assertEqual(b"".join(c[2:] for c in chunks), nal[1:])
            for index, piece in enumerate(chunks):
                self.assertLessEqual(len(piece), 1202)
                self.assertEqual(piece[0], 0x7c)
                self.assertEqual(piece[1] & 31, 5)
                self.assertEqual(bool(piece[1] & 128), index == 0)
                self.assertEqual(bool(piece[1] & 64), index+1 == len(chunks))

    def test_split_or_combined_control_requests_stay_in_order(self):
        conn = Mock()
        conn.getsockname.return_value = ("127.0.0.1", 1000)
        conn.recv.side_effect = [
            b"OPTIONS * RTSP/1.0\r\nCS",
            b"eq: 21\r\n\r\nDESCRIBE * RTSP/1.0\r\nCSeq: 22\r\n\r\nSETUP * RTSP/1.0\r\n",
            b"CSeq: 23\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n\r\n",
            b"PLAY * RTSP/1.0\r\nCSeq: 24\r\n\r\n",
        ]
        handshake(conn, "v=0\r\n")
        replies = [args[0] for args, kw in conn.sendall.call_args_list]
        self.assertEqual(len(replies), 4)
        for i, reply in enumerate(replies):
            self.assertIn(f"CSeq: {21+i}\r\n".encode(), reply)
        self.assertIn(b"Content-Length: 5\r\n\r\nv=0\r\n", replies[1])
        self.assertIn(b"RTP/AVP/TCP;unicast;interleaved=0-1", replies[2])
        self.assertIn(b"Session: 12345678", replies[3])

    def test_a_dropped_connection_cannot_be_a_valid_handshake(self):
        stream = Mock()
        stream.recv.return_value = b""
        with self.assertRaises(EOFError):
            handshake(stream, "")
        stream.sendall.assert_not_called()
