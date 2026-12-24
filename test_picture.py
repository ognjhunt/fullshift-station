import base64
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

import picture

# A made-up picture, 64 by 48, written by OpenCV: blocks of colour, colour stored at half size, a restart mark every four blocks.
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAoHBwgHBgoICAgLCgoLDhgQDg0NDh0VFhEYIx8lJCIfIiEmKzcvJik0KSEiMEExNDk7Pj4+JS5ESUM8SDc9"
    "Pjv/2wBDAQoLCw4NDhwQEBw7KCIoOzs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozv/wAARCAAwAEADASIAAhEB"
    "AxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS"
    "0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKz"
    "tLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgEC"
    "BAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpj"
    "ZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6"
    "/90ABAAE/9oADAMBAAIRAxEAPwDymp60q6PwXp1pq3iyysb6LzbeXzN6biucRsRyCD1ArmpVPI0jM5Gp69+/4V74V/6Bf/kxL/8AFU7/AIQDwv8A9Az/"
    "AMjy/wDxVelCsl0NlXS6Hg1T17p/wgfhn/oG/wDkeT/4qvJK9KhiFO9kdVOupXsjMqetOpq9inV30OyMz//Q5utfQtU/sXWINR8nzvJ3fu923OVK9cH1"
    "p1T14FKrZ3SOKNQ6r/hZ3/UH/wDJn/7Cn/8ACyf+oT/5M/8A2NcxS3l5b2Fq91dSeXCmNzYJxk4HA9zXqwrNnVGd+h1P/Cxf+oV/5Mf/AGNcjVb/AITP"
    "w/8A9BD/AMgyf/E1L/wm3h3/AKCP/kGT/wCJr0aVRRvodEJpFypqt2N9balZx3lnJ5sEmdrbSM4JB4PPUGr1etSq+R1xmf/RvVPWjViviqdTfQ8KMzMr"
    "G8d/8ibf/wDbP/0YtdnTNS0201ewksb6LzreXG9NxXOCCOQQeoFetQq2ldo64VLO5830V7x/wrXwj/0CP/JmX/4qpf8AhWXg/wD6A/8A5Mzf/FV7CrxZ"
    "2qrFlL4d/wDIi6d/21/9GvXWVPpel2Wi6dFp+nw+TbQ52JuLYySTyST1JrSrupVPI1jM/9k=")
MEANS = [[49, 124, 106, 92], [108, 154, 136, 152], [166, 169, 87, 202]]      # its brightness, by OpenCV, in squares of 16


def without_tables(jpeg):
    """The same picture as a webcam sends it: with no Huffman tables. Also returns the tables."""
    out, tables, at = bytearray(jpeg[:2]), b"", 2
    while jpeg[at + 1] != 0xDA:
        end = at + 2 + struct.unpack(">H", jpeg[at + 2:at + 4])[0]
        if jpeg[at + 1] == 0xC4:
            tables += jpeg[at + 4:end]
        else:
            out += jpeg[at:end]
        at = end
    return bytes(out + jpeg[at:]), tables


def means(pic, across, down):
    w, h = pic.width // across, pic.height // down
    return [[sum(sum(pic.row(line, x * w, x * w + w)) for line in range(y * h, y * h + h)) / w / h for x in range(across)]
            for y in range(down)]


def bench(width=40, height=32):
    return [[(x * 5 + y * 3) % 200 + (50 if (x // 8 + y // 8) % 2 else 0) for x in range(width)] for y in range(height)]


class PictureTest(unittest.TestCase):
    def setUp(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        self.folder = Path(kept.name)

    def test_a_jpeg_has_the_brightness_another_program_reads(self):
        pic = picture.read(JPEG)
        self.assertEqual(pic.full, (64, 48))
        for mine, theirs in zip(sum(means(pic, 4, 3), []), sum(MEANS, [])):
            self.assertAlmostEqual(mine, theirs, delta=1.5)

    def test_a_webcam_jpeg_without_its_tables_reads_just_the_same(self):
        bare, tables = without_tables(JPEG)
        self.assertNotIn(b"\xff\xc4", bare)
        self.assertEqual(picture.read(bare).data, picture.read(JPEG).data)
        while tables:                                        # and the codes this small picture never uses are the standard ones too
            name, counts = (tables[0] >> 4, tables[0] & 15), tables[1:17]
            self.assertEqual(picture.USUAL[name], (counts, tables[17:17 + sum(counts)]))
            tables = tables[17 + sum(counts):]

    def test_half_a_picture_is_never_a_picture(self):
        for end in (0, 3, 30, 500, 900, len(JPEG) - 60):
            with self.assertRaises(picture.Unreadable):
                picture.read(JPEG[:end])
        picture.write_png(self.folder / "a.png", 40, 32, bench())
        whole = (self.folder / "a.png").read_bytes()
        with self.assertRaises(picture.Unreadable):
            picture.read(whole[:len(whole) // 2])

    def test_every_way_a_png_can_be_packed(self):
        rows, packed, before = bench(), b"", [0] * 40

        def paeth(a, b, c):
            p, q, r = abs(b - c), abs(a - c), abs(a + b - 2 * c)
            return a if p <= q and p <= r else b if q <= r else c
        for y, row in enumerate(rows):
            left, corner = [0] + row[:-1], [0] + before[:-1]
            how = y % 5
            guess = ([0] * 40, left, before, [(a + b) // 2 for a, b in zip(left, before)], list(map(paeth, left, before, corner)))[how]
            packed += bytes([how]) + bytes((value - g) & 255 for value, g in zip(row, guess))
            before = row
        head = struct.pack(">IIBBBBB", 40, 32, 8, 0, 0, 0, 0)
        data = b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(body)) + kind + body + b"0000" for kind, body in
                                             ((b"IHDR", head), (b"IDAT", zlib.compress(packed)), (b"IEND", b"")))
        self.assertEqual(list(picture.read(data).data), sum(rows, []))

    def test_png_bmp_and_pgm_agree(self):
        rows = bench()
        picture.write_png(self.folder / "a.png", 40, 32, rows)
        picture.write_png(self.folder / "c.png", 40, 32, [[value for value in row for _ in range(3)] for row in rows], colour=True)
        body = b"".join(bytes(value for value in row for _ in range(3)) for row in reversed(rows))
        bmp = b"BM" + struct.pack("<IIIIiiHHIIiiII", 54 + len(body), 0, 54, 40, 40, 32, 1, 24, 0, len(body), 0, 0, 0, 0) + body
        pgm = b"P5 40 32 255\n" + bytes(sum(rows, []))
        for source in (self.folder / "a.png", self.folder / "c.png", bmp, pgm):
            for mine, true in zip(picture.read(source).data, sum(rows, [])):
                self.assertAlmostEqual(mine, true, places=3)

    def test_large_pictures_are_shrunk_or_refused_before_they_cost_anything(self):
        picture.write_png(self.folder / "wide.png", 320, 64, [[y * 4] * 320 for y in range(64)])
        pic = picture.read(self.folder / "wide.png")
        self.assertEqual((pic.width, pic.height, pic.full, list(pic.row(1, 0, 2))), (160, 32, (320, 64), [10, 10]))
        huge = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0) + b"0000"
        for data in (huge, b"P5 60000 60000 255\n", b"BM" + struct.pack("<IIIIiiHHI", 0, 0, 54, 40, 60000, 60000, 1, 24, 0) + bytes(30)):
            with self.assertRaisesRegex(picture.Unreadable, "too large"):
                picture.read(data)

    def test_ffmpeg_is_never_taken_from_the_folder_station_happens_to_be_in(self):
        with mock.patch("shutil.which", return_value=".\\ffmpeg.EXE"):
            self.assertIsNone(picture.ffmpeg())
            with self.assertRaisesRegex(picture.Unreadable, "ffmpeg"):
                picture.read(b"RIFF....WEBP")


if __name__ == "__main__":
    unittest.main()
