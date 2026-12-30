"""A site never sees which AI works for it. An AI may say its own name, so names are taken out of what it says.

`names.json` is a short list of makers and their models. Fullshift's Office has a copy of it.
"""

import json
import re
from pathlib import Path

NAMES = json.loads(Path(__file__).with_name("names.json").read_text(encoding="utf-8"))
REST = r"(?:[-.:/]?\d\w*|[-:/]\w+)*(?!\w)"  # of a name such as GPT-4o or claude-3.5-large


def hider(own, job=""):
    """A function that puts "the robot" where a name stands, in a text or in whatever holds texts.

    `own` are the name and the model of the AI at work. What the job itself speaks of stays: a llama can be a toy.
    """
    parts = set(own)
    for name in own:  # a model is often written as maker/model:version, or with a longer way to it
        path = name.partition(":")[0].split("/")
        parts.update(path if len(path) == 2 else path[-1:])
    words = sorted({part for part in parts if len(part) > 2} | {name for name in NAMES if name.lower() not in job.lower()}, key=len, reverse=True)
    one = f"(?:{'|'.join(map(re.escape, words))}){REST}"
    found = re.compile(rf"(?<!\w){one}(?: +(?:{one}|\d+(?:\.\d+)*(?!\w)))*", re.IGNORECASE)

    def hide(thing):
        if isinstance(thing, str):
            return found.sub("the robot", thing)
        if isinstance(thing, dict):
            return {key: hide(value) for key, value in thing.items()}
        return [hide(value) for value in thing] if isinstance(thing, list) else thing
    return hide
