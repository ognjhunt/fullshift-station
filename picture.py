"""Read a camera picture as a small grey image, with nothing installed.

Station has to work on whatever computer stands next to the robot, so this uses only what Python brings. It reads JPEG,
PNG, BMP and PGM/PPM, and shrinks while it reads: a JPEG is stored as 8x8 blocks, so a picture an eighth, a quarter or half
the size comes straight out of the file without decoding every pixel. That is enough to see whether a camera has moved.
Other kinds go through ffmpeg when the computer has it.
"""
import math
import os
import re
import shutil
import struct
import subprocess
import zlib
from array import array

WIDE = 160          # aim for a picture about this wide: 1280 and 640 pixel cameras both come out at 160
LARGEST = 64_000_000    # pixels in a JPEG, of which only a small part has to be worked out
WHOLE = 20_000_000      # pixels in the other kinds, where every one has to be read: about ten seconds


class Unreadable(ValueError):
    """The file is there but it is not a whole picture this can read."""


class Grey:
    """Rows of brightness, 0 to 255, and how many of the camera's own pixels one of them stands for."""

    def __init__(self, width, height, data, full):
        self.width, self.height, self.data, self.full = width, height, data, full
        self.scale = full[0] / width

    def row(self, y, left=0, right=None):
        start = y * self.width
        return self.data[start + left:start + (self.width if right is None else right)]


def shrink(width, height, data, by):
    """Average by x by squares."""
    if by <= 1:
        return width, height, data
    w, h = width // by, height // by
    out, area = array("f", bytes(4 * w * h)), by * by
    for y in range(h):
        total = [0.0] * w
        for line in range(y * by, y * by + by):
            row = data[line * width:line * width + w * by]
            for step in range(by):
                total = [a + b for a, b in zip(total, row[step::by])]
        out[y * w:(y + 1) * w] = array("f", [value / area for value in total])
    return w, h, out


def sized(width, height, data, full):
    width, height, data = shrink(width, height, data, max(1, width // WIDE))
    if width < 32 or height < 24:
        raise Unreadable("The picture is too small to compare.")
    return Grey(width, height, data, full)


# ------------------------------------------------------------------------------------------------- JPEG

ZIGZAG = (0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
          35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63)
# Many USB cameras leave the tables out of each picture and expect these, from the JPEG standard (ITU-T T.81, annex K.3).
USUAL = {
    (0, 0): (bytes((0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0)), bytes(range(12))),
    (0, 1): (bytes((0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0)), bytes(range(12))),
    (1, 0): (bytes((0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 125)), bytes.fromhex(
        "01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445"
        "464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6"
        "b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9fa")),
    (1, 1): (bytes((0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 119)), bytes.fromhex(
        "0001020311040521310612415107617113223281081442 91a1b1c109233352f0156272d10a162434e125f11718191a262728292a35363738393a4344"
        "45464748494a535455565758595a636465666768696a737475767778797a82838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4"
        "b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9eaf2f3f4f5f6f7f8f9fa".replace(" ", ""))),
}


def codes(counts, symbols):
    """One entry for every 16-bit run: how many bits the code takes, and its symbol. 0 means no such code."""
    table, at = [], 0
    for length, count in enumerate(counts, 1):
        for symbol in symbols[at:at + count]:
            table.extend([length << 8 | symbol] * (1 << 16 - length))
        at += count
    if len(table) > 65536:
        raise Unreadable("Damaged JPEG table.")
    return table + [0] * (65536 - len(table))


def jpeg(data):
    tables, quant, usual = {}, {}, True
    size = parts = None
    restart, at, progressive = 0, 2, False
    planes = None
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            at += 1
            continue
        marker = data[at + 1]
        if marker == 0xFF or marker == 0 or 0xD0 <= marker <= 0xD8 or marker == 1:
            at += 1 if marker == 0xFF else 2
            continue
        if marker == 0xD9:
            break
        length = struct.unpack(">H", data[at + 2:at + 4])[0]
        body = data[at + 4:at + 2 + length]
        if len(body) != length - 2:
            raise Unreadable("The picture is cut short.")
        at += 2 + length
        if marker == 0xDB:
            while body:
                wide, name = body[0] >> 4, body[0] & 15
                step = 128 if wide else 64
                quant[name] = struct.unpack(">64H" if wide else ">64B", body[1:1 + step])
                body = body[1 + step:]
        elif marker == 0xC4:
            while body:
                count = sum(body[1:17])
                tables[body[0] >> 4, body[0] & 15] = codes(body[1:17], body[17:17 + count])
                body, usual = body[17 + count:], False
        elif marker == 0xDD:
            restart = struct.unpack(">H", body[:2])[0]
        elif marker in (0xC0, 0xC1, 0xC2):
            progressive = marker == 0xC2
            deep, high, wide, number = struct.unpack(">BHHB", body[:6])
            if deep != 8 or not high or not wide or high * wide > LARGEST or number not in (1, 3):
                raise Unreadable("This kind of JPEG is not one a camera writes.")
            size = wide, high
            if progressive and wide < 4 * WIDE:              # only the averages are read from this kind, which leaves too little
                return converted(data)
            parts = {body[6 + 3 * i]: (body[7 + 3 * i] >> 4, body[7 + 3 * i] & 15, body[8 + 3 * i]) for i in range(number)}
            if any(not 1 <= h <= 4 or not 1 <= v <= 4 for h, v, _ in parts.values()):
                raise Unreadable("Damaged JPEG header.")
        elif 0xC3 <= marker <= 0xCF and marker != 0xCC and marker != 0xC8:
            raise Unreadable("This kind of JPEG is not one a camera writes.")
        elif marker == 0xDA:
            if not parts:
                raise Unreadable("Damaged JPEG header.")
            if usual:
                tables.update({key: codes(*value) for key, value in USUAL.items()})
            scan = [(body[1 + 2 * i], body[2 + 2 * i] >> 4, body[2 + 2 * i] & 15) for i in range(body[0])]
            first, _, fine = body[1 + 2 * body[0]:4 + 2 * body[0]]
            if progressive and (first or fine >> 4):
                break                                        # the first pass already holds every block's average
            stop = at
            while True:                                      # the end of the picture data: a marker that is not a restart
                stop = data.find(b"\xff", stop)
                if stop < 0 or stop + 1 >= len(data):
                    stop = len(data)
                    break
                if data[stop + 1] and not 0xD0 <= data[stop + 1] <= 0xD7:
                    break
                stop += 2
            luma = next(iter(parts))
            if luma in [name for name, _, _ in scan]:
                planes = blocks(data[at:stop], size, parts, scan, tables, quant, restart, luma, progressive, fine & 15)
                break
            at = stop
    if planes is None:
        raise Unreadable("There is no picture in this file.")
    return sized(*planes, size)


def blocks(data, size, parts, scan, tables, quant, restart, luma, progressive, fine):
    """Walk the coded blocks. Keep the first few terms of each brightness block, step over everything else."""
    tallest, widest = max(v for _, v, _ in parts.values()), max(h for h, _, _ in parts.values())
    across, down, name = parts[luma]
    if name not in quant:
        raise Unreadable("Damaged JPEG: no scale for the brightness.")
    if len(scan) == 1:                                       # alone, a part is stored in its own plain order of blocks
        columns = math.ceil(math.ceil(size[0] * across / widest) / 8)
        lines = math.ceil(math.ceil(size[1] * down / tallest) / 8)
        layout = [(luma, 1, 1)]
    else:
        columns, lines = math.ceil(size[0] / (8 * widest)), math.ceil(size[1] / (8 * tallest))
        layout = [(part, parts[part][0], parts[part][1]) for part, _, _ in scan]
    keep = 1
    while not progressive and keep < 4 and size[0] * across / widest * keep / 8 < WIDE:
        keep *= 2
    scale = quant[name]
    wanted = {i: (z // 8, z % 8, scale[i]) for i, z in enumerate(ZIGZAG) if z // 8 < keep and z % 8 < keep}
    last = max(wanted)
    try:
        dc = {part: tables[0, d] for part, d, _ in scan}
        ac = {} if progressive else {part: tables[1, a] for part, _, a in scan}
    except KeyError:
        raise Unreadable("Damaged JPEG: a table is missing.") from None
    order = [(part == luma, dc[part], ac.get(part), part, dx, dy)
             for part, h, v in layout for dy in range(v) for dx in range(h)]
    h, v = (1, 1) if len(scan) == 1 else (across, down)
    wide, high = columns * h * keep, lines * v * keep
    out = array("f", bytes(4 * wide * high))
    # The basis for a block keep x keep in size, from the same number of terms.
    wave = [[(math.sqrt(1 / keep) if u == 0 else math.sqrt(2 / keep) * math.cos((2 * x + 1) * u * math.pi / (2 * keep)))
             for x in range(keep)] for u in range(keep)]
    segments, start, find = [], 0, re.compile(b"\xff[\xd0-\xd7]")
    for mark in find.finditer(data):
        segments.append(data[start:mark.start()])
        start = mark.end()
    segments.append(data[start:])
    total, done, broken = columns * lines, 0, 0
    for segment in segments:
        if done >= total:
            break
        segment = segment.replace(b"\xff\x00", b"\xff")
        ends = min(total, done + restart) if restart else total
        previous = dict.fromkeys(parts, 0)
        bits = held = at = 0
        limit = len(segment) + 8
        while done < ends:
            for bright, dc_codes, ac_codes, part, dx, dy in order:
                while held < 32:
                    piece = segment[at:at + 4]
                    bits = (bits & (1 << held) - 1) << 32 | int.from_bytes(piece + b"\xff\xff\xff\xff"[len(piece):], "big")
                    held += 32
                    at += 4
                code = dc_codes[bits >> held - 16 & 65535]
                held -= code >> 8
                count = code & 255
                if not code or count > 15 or at > limit:
                    broken = 1
                    break
                if count:
                    held -= count
                    value = bits >> held & (1 << count) - 1
                    previous[part] += value if value >> count - 1 else value - (1 << count) + 1
                terms = [(0, 0, previous[part] * scale[0] * (1 << fine if progressive else 1))] if bright else None
                if ac_codes:
                    place = 1
                    while place < 64:
                        while held < 32:
                            piece = segment[at:at + 4]
                            bits = (bits & (1 << held) - 1) << 32 | int.from_bytes(piece + b"\xff\xff\xff\xff"[len(piece):], "big")
                            held += 32
                            at += 4
                        code = ac_codes[bits >> held - 16 & 65535]
                        held -= code >> 8
                        count = code & 15
                        if count:
                            place += code >> 4 & 15
                            held -= count
                            if bright and place <= last and place in wanted:
                                value = bits >> held & (1 << count) - 1
                                row, column, step = wanted[place]
                                terms.append((row, column, step * (value if value >> count - 1 else value - (1 << count) + 1)))
                            place += 1
                        elif code & 255 == 0xF0:
                            place += 16
                        elif code:
                            break
                        else:
                            broken = 1
                            break
                    if broken:
                        break
                if bright:
                    line, column = divmod(done, columns)
                    corner = (line * v + dy) * keep * wide + (column * h + dx) * keep
                    if len(terms) == 1:
                        level = terms[0][2] / 8 + 128
                        for y in range(keep):
                            for x in range(keep):
                                out[corner + y * wide + x] = level
                    else:
                        for y in range(keep):
                            for x in range(keep):
                                out[corner + y * wide + x] = 128 + keep / 8 * sum(
                                    value * wave[row][y] * wave[column][x] for row, column, value in terms)
            if broken:
                break
            done += 1
        if broken:
            break
    if done < total:
        raise Unreadable("The picture is cut short.")
    # Leave out the padding that fills up the last blocks.
    true_wide = min(wide, max(1, size[0] * across * keep // (widest * 8)))
    true_high = min(high, max(1, size[1] * down * keep // (tallest * 8)))
    if true_wide != wide:
        out = array("f", [value for y in range(true_high) for value in out[y * wide:y * wide + true_wide]])
    return true_wide, true_high, out[:true_wide * true_high]


# --------------------------------------------------------------------------------------- the simpler kinds

def not_too_large(width, height):
    if width * height > WHOLE:
        raise Unreadable("The picture is too large to read in time. Save it as JPEG, or smaller.")


def png(data):
    at, parts, head, palette = 8, [], None, None
    while at + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + length]
        if len(body) != length:
            raise Unreadable("The picture is cut short.")
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"IDAT":
            parts.append(body)
        elif kind == b"IEND":
            break
        at += 12 + length
    if not head or head[2] not in (8, 16) or head[6] or not head[0] or not head[1]:
        raise Unreadable("Save the picture as an ordinary PNG or JPEG.")
    not_too_large(*head[:2])
    width, height, depth, colour = head[:4]
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if not channels or (colour == 3 and not palette):
        raise Unreadable("Damaged PNG header.")
    step = channels * depth // 8
    stride = width * step
    try:
        raw = zlib.decompressobj().decompress(b"".join(parts), (stride + 1) * height)
    except zlib.error:
        raise Unreadable("The picture is damaged.") from None
    if len(raw) < (stride + 1) * height:
        raise Unreadable("The picture is cut short.")
    before, out = bytearray(stride), array("f")
    for y in range(height):
        how, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if how == 1:
            for i in range(step, stride):
                line[i] = line[i] + line[i - step] & 255
        elif how == 2:
            line = bytearray([a + b & 255 for a, b in zip(line, before)])
        elif how == 3:
            for i in range(stride):
                line[i] = line[i] + ((line[i - step] if i >= step else 0) + before[i] >> 1) & 255
        elif how == 4:
            for i in range(stride):
                a, b, c = (line[i - step], before[i], before[i - step]) if i >= step else (0, before[i], 0)
                p, q, r = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = line[i] + (a if p <= q and p <= r else b if q <= r else c) & 255
        elif how:
            raise Unreadable("The picture is damaged.")
        before = line
        shown = line[::2] if depth == 16 else line
        if colour == 3:
            try:
                out.extend([0.299 * palette[3 * i] + 0.587 * palette[3 * i + 1] + 0.114 * palette[3 * i + 2] for i in shown])
            except IndexError:
                raise Unreadable("The picture is damaged.") from None
        elif channels < 3:
            out.extend(shown[::channels])
        else:
            out.extend([0.299 * r + 0.587 * g + 0.114 * b for r, g, b in
                        zip(shown[::channels], shown[1::channels], shown[2::channels])])
    return sized(width, height, out, (width, height))


def netpbm(data):
    head = re.match(rb"P([56])(?:\s+|#[^\n]*\n)+(\d+)(?:\s+|#[^\n]*\n)+(\d+)(?:\s+|#[^\n]*\n)+(\d+)\s", data)
    if not head or int(head[4]) != 255:
        raise Unreadable("Save the picture as an ordinary PNG or JPEG.")
    width, height, step = int(head[2]), int(head[3]), 3 if head[1] == b"6" else 1
    not_too_large(width, height)
    body = data[head.end():head.end() + width * height * step]
    if not width or not height or len(body) < width * height * step:
        raise Unreadable("The picture is cut short.")
    if step == 3:
        body = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in zip(body[::3], body[1::3], body[2::3])]
    return sized(width, height, array("f", list(body)), (width, height))


def bitmap(data):
    if len(data) < 54:
        raise Unreadable("The picture is cut short.")
    start, _, width, height, _, bits, squeezed = struct.unpack("<IIiiHHI", data[10:34])
    if bits not in (24, 32) or squeezed not in (0, 3) or width <= 0 or not height:
        raise Unreadable("Save the picture as an ordinary PNG or JPEG.")
    not_too_large(width, abs(height))
    step, stride = bits // 8, (width * bits // 8 + 3) // 4 * 4
    out, lines = array("f"), range(abs(height))
    for y in reversed(lines) if height > 0 else lines:
        line = data[start + y * stride:start + y * stride + width * step]
        if len(line) < width * step:
            raise Unreadable("The picture is cut short.")
        out.extend([0.114 * b + 0.587 * g + 0.299 * r for b, g, r in zip(line[::step], line[1::step], line[2::step])])
    return sized(width, abs(height), out, (width, abs(height)))


def ffmpeg():
    """Where this computer's own ffmpeg is, or None. Windows also looks in the current folder, which holds data and not tools."""
    tool = shutil.which("ffmpeg")
    return tool if tool and os.path.isabs(tool) else None


def converted(data):
    tool = ffmpeg()
    if not tool:
        raise Unreadable("Save the picture as JPEG or PNG. Other kinds need ffmpeg on this computer.")
    # Only the bytes already read go in, and only from standard input: a file can never make ffmpeg open something else.
    done = subprocess.run([tool, "-v", "error", "-protocol_whitelist", "pipe", "-i", "pipe:0", "-frames:v", "1", "-f", "image2pipe",
                           "-c:v", "pgm", "-pix_fmt", "gray", "pipe:1"], input=data, capture_output=True, timeout=30)
    if done.returncode or not done.stdout.startswith(b"P5"):
        raise Unreadable("This is not a picture this computer can read.")
    return netpbm(done.stdout)


def read(source):
    """A Grey picture from a path or from bytes. Raises Unreadable, never anything else, for a bad file."""
    data = source if isinstance(source, (bytes, bytearray)) else source.read_bytes()
    try:
        if data[:2] == b"\xff\xd8":
            return jpeg(data)
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return png(data)
        if data[:2] in (b"P5", b"P6"):
            return netpbm(data)
        if data[:2] == b"BM":
            return bitmap(data)
        if not data:
            raise Unreadable("The file is empty.")
        return converted(data)
    except Unreadable:
        raise
    except (IndexError, struct.error, ValueError, OverflowError, MemoryError, OSError, subprocess.SubprocessError) as problem:
        raise Unreadable(f"The picture is damaged ({type(problem).__name__}).") from None


def write_png(path, width, height, rows, colour=False):
    """Save rows of bytes (one per pixel, or three when colour) as a PNG. Used by the replay and the tests."""
    raw = b"".join(b"\0" + bytes(row) for row in rows)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2 if colour else 0, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
