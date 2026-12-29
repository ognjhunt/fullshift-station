"""Why the arms stopped: a word for the Office, a sentence for the page, and who has to come.

`stops.json` is the one list of these words. Fullshift's Office has a copy of it. Its keys:

    say     the sentence
    known   the sentence when it is known which arm, joint or camera it was
    needs   nobody, site, fullshift, both or everybody
    level   how the Office calls somebody: note, soon, now or danger
    look    whether an AI of the Office may look at pictures of it
    do      what stands behind it on the robot's page
    also    other sentences for the same word, for the robot's page only
"""

import json
from pathlib import Path

STOPS = json.loads(Path(__file__).with_name("stops.json").read_text(encoding="utf-8"))
OTHER = {"say": "The robot stopped.", "needs": "fullshift"}
JOINTS = ("base", "shoulder", "elbow", "wrist 1", "wrist 2", "wrist 3")  # of an arm with six
CAMERAS = {"wrist": "left hand", "wrist2": "right hand"}  # as the page calls them


def sentence(code, how=None, **facts):
    """What a person at the robot reads. It never fails, because the arms are stopped after it is made."""
    row = STOPS.get(code, OTHER)
    joint, camera = facts.get("joint"), facts.get("camera")
    if joint:
        facts["joint"] = JOINTS[joint - 1] if facts.get("joints") == 6 and joint <= 6 else f"joint {joint}"
    if camera:
        facts["camera"] = CAMERAS.get(camera, camera)
    text = row.get("also", {}).get(how) or row.get("known", row["say"])
    for name, value in facts.items():
        text = text.replace("{%s}" % name, str(value))
    if "{" in text:
        text = row["say"]
    return text if how or "do" not in row else f"{text} {row['do']}"


def needs(*codes):
    """Who has to come for all of these together."""
    who = {STOPS.get(code, OTHER)["needs"] for code in codes} - {"nobody"}
    return "nobody" if not who else who.pop() if len(who) == 1 else "everybody" if "everybody" in who else "both"
