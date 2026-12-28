"""A closed, one-view H.264 test on loopback. Only this optional workload needs FFmpeg 5+ with libx264."""
import base64
import hashlib
import os
import re
import select
import socket
import struct
import subprocess
import threading
import time
from datetime import datetime, timezone

from run import stats
from stills import frame

FPS = 30


def fragments(nal):
    """One RTP payload, or a sequence of FU-A payloads for a large NAL unit."""
    if len(nal) <= 1200:
        yield nal
        return
    for pos in range(1, len(nal), 1200):
        first = 128 if pos == 1 else 0
        last = 64 if pos + 1200 >= len(nal) else 0
        yield bytes([(nal[0] & 224) | 28, (nal[0] & 31) | first | last]) + nal[pos:pos+1200]


def scene(tool, height, b_frames):
    images = [frame(i, "start" if i < 3 else "end", "side", height, "delivered") for i in range(1, 5)]
    encoded = subprocess.check_output(
        [tool, "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "pipe:0",
         "-an", "-c:v", "libx264", "-preset", "veryfast", "-threads", "1", "-pix_fmt", "yuv420p",
         "-x264-params", f"repeat-headers=1:scenecut=0:aud=1:bframes={b_frames}:keyint={FPS}", "-f", "h264", "pipe:1"],
        input=b"".join(images[i*4//FPS] for i in range(FPS)), timeout=30)
    # Decode the same key frame without RTSP to independently check every Station JPEG.
    reference = subprocess.check_output(
        [tool, "-v", "error", "-f", "h264", "-skip_frame", "nokey", "-i", "pipe:0", "-an", "-frames:v", "1",
         "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "pipe:1"], input=encoded, timeout=30)
    assert reference.startswith(b"\xff\xd8") and reference.endswith(b"\xff\xd9")
    frames = []
    for nal in re.split(b"\x00\x00\x00?\x01", encoded):
        if nal:
            if nal[0] & 31 == 9:  # Access unit delimiter
                frames.append([])
            frames[-1].append(nal)
    assert len(frames) == FPS and all(frames)
    parameters = [next(n for n in frames[0] if n[0] & 31 == kind) for kind in (7, 8)]
    sets = ",".join(base64.b64encode(n).decode() for n in parameters)
    description = "\r\n".join([
        "v=0", "o=- 1 1 IN IP4 127.0.0.1", "s=Bench", "c=IN IP4 127.0.0.1", "t=0 0", "a=control:*",
        "m=video 0 RTP/AVP 96", "a=rtpmap:96 H264/90000", f"a=fmtp:96 packetization-mode=1;sprop-parameter-sets={sets}",
        f"a=framerate:{FPS}", "a=control:trackID=0", ""])
    return [[part for nal in row for part in fragments(nal)] for row in frames], description, reference


def handshake(conn, sdp):
    """No authentication, redirects or other peers. Only FFmpeg's ordinary interleaved handshake."""
    buf = b""
    for method in ("OPTIONS", "DESCRIBE", "SETUP", "PLAY"):
        while b"\r\n\r\n" not in buf:
            block = conn.recv(4096)
            if not block:
                raise EOFError()
            buf += block
            assert len(buf) < 8192
        request, buf = buf.split(b"\r\n\r\n", 1)
        assert request.startswith(method.encode() + b" ")
        seq = int(re.search(br"CSeq: *(\d+)", request, re.I)[1])
        body = ""
        if method == "OPTIONS":
            header = "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN\r\n"
        elif method == "DESCRIBE":
            body = sdp
            header = ("Content-Type: application/sdp\r\n"
                      f"Content-Base: rtsp://127.0.0.1:{conn.getsockname()[1]}/bench/\r\nContent-Length: {len(body)}\r\n")
        elif method == "SETUP":
            assert b"RTP/AVP/TCP" in request
            header = "Session: 12345678\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n"
        else:
            header = "Session: 12345678\r\nRange: npt=0.000-\r\n"
        conn.sendall(f"RTSP/1.0 200 OK\r\nCSeq: {seq}\r\n{header}\r\n{body}".encode())


def serve(listener, frames, sdp, row):
    cpu = time.thread_time()
    try:
        conn, peer = listener.accept()
        with conn:
            assert peer[0] == "127.0.0.1"
            conn.settimeout(3)
            handshake(conn, sdp)
            seq = 101
            start = row["play"] = time.perf_counter()
            for i in range(16*FPS):
                deadline = start + i/FPS
                while True:
                    delay = deadline - time.perf_counter()
                    if delay <= 0 or not select.select([conn], [], [], delay)[0]:
                        break
                    incoming = conn.recv(1024)
                    if not incoming or b"TEARDOWN" in incoming:
                        return
                data = bytearray()
                parts = frames[(i + row["offset"]) % len(frames)]
                for j, payload in enumerate(parts):
                    marker = 128 if j + 1 == len(parts) else 0
                    data.extend(struct.pack("!BBHBBHII", 36, 0, 12+len(payload), 128, 96+marker, seq % 65536, i*3000, 42))
                    data.extend(payload)
                    seq += 1
                conn.sendall(data)
                row["frames"] += 1
                row["video_bytes"] += len(data)
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        pass  # The reader exits as soon as it has one JPEG.
    except Exception as error:
        row["stream_error"] = repr(error)
    finally:
        row["fixture_cpu_ms"] = (time.thread_time()-cpu)*1000


def receive(home, stream, row):
    import cameras
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.settimeout(5)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        url = f"rtsp://127.0.0.1:{listener.getsockname()[1]}/bench"
        camera = dict(id="loopback", picture=cameras._checked_way({"from": "stream", "address": url}))
        frames, description, expected = stream
        sender = threading.Thread(target=serve, args=(listener, frames, description, row), daemon=True)
        sender.start()
        if os.name == "posix":
            import resource
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu, start = time.thread_time(), time.perf_counter()
        try:
            shot = cameras.take(camera, home, datetime.now(timezone.utc))
        finally:
            row["elapsed_ms"] = (time.perf_counter()-start)*1000
            row["station_cpu_ms"] = (time.thread_time()-cpu)*1000
            if os.name == "posix":
                after = resource.getrusage(resource.RUSAGE_CHILDREN)
                row["decoder_cpu_ms"] = (after.ru_utime+after.ru_stime-before.ru_utime-before.ru_stime)*1000
            sender.join(timeout=6)
            assert not sender.is_alive()
        assert "stream_error" not in row and row["frames"] > 0, row
        row["play_ms"] = (row.pop("play")-start)*1000
        row["jpeg_bytes"] = len(shot["data"])
        row["sha256"] = hashlib.sha256(shot["data"]).hexdigest()
        assert shot["data"] == expected and shot["from"] == "stream" and shot["taken"] is None, row


def exercise(args, src, home, report, save):
    import cameras
    tool = cameras.picture.ffmpeg()
    if not tool:
        raise RuntimeError("This optional fixture needs FFmpeg 5+ with libx264")
    report["engine"] = subprocess.check_output([tool, "-version"], timeout=10).splitlines()[0].decode()
    started = time.perf_counter()
    stream = scene(tool, args.height, args.b_frames)
    samples = []
    result = report["measurements"]["rtsp"] = dict(fps=FPS, samples=samples, fixture_ms=(time.perf_counter()-started)*1000,
                                                   expected=hashlib.sha256(stream[2]).hexdigest())
    for i in range(args.samples):
        row = dict(offset=(i*13) % FPS, frames=0, video_bytes=0)
        samples.append(row)
        receive(home, stream, row)
        if (i+1) % 5 == 0:
            save()
    result["summary"] = stats([row["elapsed_ms"] for row in samples])
    print("rtsp", result["summary"], flush=True)
