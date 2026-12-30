"""One film of all cameras for each try, side by side with what the AI said, so that a person can watch it again.

It is an ordinary MP4 (H.264) that every browser, phone and computer plays. The program `ffmpeg` writes it: from the Python
package imageio-ffmpeg, or else the one of this computer. Without it there is no film, and everything else goes on.
"""

import shutil
import subprocess
import threading
import time

RATE, WIDE, TALL, STRIP = 8, 640, 480, 76  # pictures a second, the size of each, and the height of the words below


def tool():
    """Where ffmpeg is, or None."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return shutil.which("ffmpeg")


class Film:
    """`frames()` gives {name: RGB array}, and `words()` one or two lines of text for the moment."""

    def __init__(self, path, frames, words):
        self.path, self.frames, self.words = path, frames, words
        self.names = list(frames())
        self.across = 1 if len(self.names) == 1 else 2
        self.down = (len(self.names) + 1) // self.across if self.across == 2 else 1
        self.size = self.across * WIDE, self.down * TALL + STRIP
        self.over, self.strip, self.told = threading.Event(), None, None
        self.line = subprocess.Popen(
            [tool(), "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % self.size, "-r", str(RATE), "-i", "-",
             "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.thread = threading.Thread(target=self._go, name="film", daemon=True)
        self.thread.start()

    def _go(self):
        begun, made = time.monotonic(), 0
        try:
            while not self.over.is_set():
                picture = self._picture()
                due = int((time.monotonic() - begun) * RATE) + 1
                for _ in range(min(due - made, 10 * RATE)):  # a slow computer shows a picture longer, so that the film keeps the time
                    self.line.stdin.write(picture)
                made = due
                self.over.wait(max(begun + made / RATE - time.monotonic(), 0.01))
        except (OSError, ValueError):  # a full disk, or the program ended. The try goes on without a film
            pass

    def _picture(self):
        import numpy as np
        from PIL import Image

        whole = np.zeros((self.size[1], self.size[0], 3), np.uint8)
        for n, (name, picture) in enumerate(self.frames().items()):
            if n >= len(self.names):
                break
            if picture.shape[:2] != (TALL, WIDE):
                image = Image.fromarray(picture)
                image.thumbnail((WIDE, TALL))
                picture = np.asarray(image)
            top, left = n // self.across * TALL, n % self.across * WIDE
            whole[top : top + picture.shape[0], left : left + picture.shape[1]] = picture
        whole[-STRIP:] = self._words(np)
        return whole.tobytes()

    def _words(self, np):
        lines = [" ".join(str(line).split()) for line in self.words()][:3]
        if lines != self.told:
            from PIL import Image, ImageDraw, ImageFont

            image = Image.new("RGB", (self.size[0], STRIP), (34, 36, 31))
            try:
                font = ImageFont.load_default(18)
            except TypeError:  # an older Pillow has only its small one
                font = ImageFont.load_default()
            draw = ImageDraw.Draw(image)
            for n, line in enumerate(lines):
                while line and draw.textlength(line, font=font) > self.size[0] - 24:
                    line = line[:-6].rstrip() + "..."
                draw.text((12, 5 + 23 * n), line, fill=(255, 255, 255), font=font)
            self.strip, self.told = np.asarray(image), lines
        return self.strip

    def close(self):
        """End it. Whether there is a film now."""
        self.over.set()
        self.thread.join(5)
        try:
            self.line.stdin.close()
        except OSError:
            pass
        try:
            return self.line.wait(20) == 0
        except subprocess.TimeoutExpired:
            self.line.kill()
            return False
