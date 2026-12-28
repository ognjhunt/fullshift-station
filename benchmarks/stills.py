"""Synthetic, already-captured Station inputs. No camera API, device path or model."""
import hashlib
import io
import random

from run import SEED

VIEWS = ("overhead", "side", "wrist", "opposite")


def storage(attempts, views, height):
    """Estimate both saved pairs and one set of inputs. Check free space again while running."""
    envelope = (240 if height == 720 else 400)*1024
    return (attempts+1)*2*views*envelope + attempts*32768


def frame(number, phase, view, height, verdict):
    from PIL import Image, ImageDraw
    seed = SEED + 8*number + 4*(phase == "end") + VIEWS.index(view)
    rng = random.Random(seed)
    tile = Image.frombytes("L", (256, 144), bytes(rng.randrange(112, 190) for _ in range(256*144)))
    image = tile.resize((height*16//9, height), Image.Resampling.BICUBIC).convert("RGB")
    pen = ImageDraw.Draw(image)
    scale = height/720

    def box(x, y, w, h, color):
        pen.rectangle(tuple(round(value*scale) for value in (x, y, x+w, y+h)), fill=color, outline="#262525", width=2)

    stacked = 0 if phase == "start" else 5 if verdict == "not delivered" else 6
    for i, color in enumerate(["#ab1818", "#f78701", "#f2ce16", "#19802e", "#14338e", "#921dbe"]):
        if i < stacked:
            x, y = (604, 324) if view == "overhead" else (604, 616-i*74)
        else:
            x, y = 180+i*165, 460 if view == "overhead" else 616
        if view == "opposite":
            x = 1208-x
        if view == "wrist":
            x, y = x+46, y-60
        box(x, y, 72, 72, color)
    if phase == "end" and verdict == "cannot tell":
        box(394, 64, 492, 630, "#383837")
    pen.text((12, 12), f"{phase} / {view} / {number}", fill="white")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=86)
    return out.getvalue()


def evidence(root, number, verdict, views, height):
    if not views:
        return {"pictures": [], "settled_by": "machine",
                "reading": f"Synthetic machine record {number} reported {verdict}"}, {}
    shots, hashes = [], {}
    for phase in ("start", "end"):
        for view in VIEWS[:views]:
            path = root / f"{phase}-{view}.jpg"
            data = frame(number, phase, view, height, verdict)
            path.write_bytes(data)
            hashes[(phase, view)] = hashlib.sha256(data).hexdigest()
            shots.append(dict(path=str(path), when=phase, view=view))
    return {"pictures": shots}, hashes
