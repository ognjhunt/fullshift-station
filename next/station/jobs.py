"""A job from a person's own words: what a finished one is, and what does not count. Every sentence can be changed."""
import re

from .api import offer
from .facts import capital
from .files import Trouble, fresh, read_json, slug, write_json

_ALL = r"(?:all(?: of)?(?: the| my| these)?|every|each|the|a|an|my|these|both(?: the)?|one|\d+|two|three|four|five|six|seven|eight|nine|ten)"
_WORD = {"cubes": "cube", "boxes": "box", "dishes": "dish", "glasses": "glass", "batteries": "battery", "pieces": "piece", "leaves": "leaf",
         "knives": "knife", "shelves": "shelf", "patties": "patty", "loaves": "loaf", "clothes": "garment", "everything": "thing",
         "stuff": "thing", "it": "thing", "them": "thing", "things": "thing", "gas": "gas", "glass": "glass", "lens": "lens", "press": "press"}


def singular(word):
    word = word.lower()
    if word in _WORD:
        return _WORD[word]
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith(("ses", "xes", "ches", "shes", "zes")):
        return word[:-2]
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")) else word


def _thing(phrase):
    """The thing a phrase is about, one of it, and whether it means all of them: "all the red cubes" → ("red cube", True)."""
    text = re.sub(r"\b(?:up|away|out|off|on|from|lying)\b.*$", "", phrase.strip().lower()).strip() or phrase.strip().lower()
    match = re.match(rf"({_ALL}\s+)?(.*)$", text)
    amount, rest = (match.group(1) or "").strip(), match.group(2).strip() or "things"
    words = rest.split()
    many = words[-1] != singular(words[-1]) or words[-1] in ("everything", "stuff", "things") or bool(re.match(r"all|every|\d|two|three|four|five|six", amount))
    return " ".join(words[:-1] + [singular(words[-1])]).strip(), many


def _a(thing):
    return ("an " if thing[:1] in "aeiou" else "a ") + thing


def _every(thing):
    return "everything" if thing == "thing" else f"every {thing}"


_ON = ("pallet", "table", "belt", "shelf", "conveyor", "plate", "rack", "mat", "bench", "surface", "cart", "floor", "stand", "peg", "hook")


def from_words(text):
    """A first definition from one sentence. It is a proposal in plain words for the person to correct, not a parser."""
    said = " ".join(str(text).split()).strip(" .!")
    if len(said) < 4:
        raise Trouble("Say in a few words what the robot should do.")
    if len(said) > 400:
        raise Trouble("Keep it to a sentence or two. You can add what does not count in the next step.")
    low = re.sub(r"^(?:please|i want (?:it|the robot|this robot|my robot) to|it should|the robot should|have (?:it|the robot)|make (?:it|the robot)|can you)\s+",
                 "", said.lower())
    low = re.sub(r"^(?:pick up|pick|grab|take)\s+(.*?)\s+and\s+(?:put|place|drop|move)\s+(?:it|them)\s+", r"put \1 ", low)
    title = capital(re.sub(r"^(?:please)\s+", "", said, flags=re.I))[:90]
    away = "and the robot has let go and moved away"
    verb = low.split()[0]
    move = re.match(r"(?:put|move|place|drop|clear|load|transfer|bring|throw|return)\s+(.+)\s+(into|in|onto|on|to|inside)\s+(.+)$", low)
    if re.search(r"\b(?:stack|pile|tower)\b", low):
        found = re.search(r"(?:stack|pile|put|place|build a tower (?:of|from|with|out of))\s+(?:up\s+)?(.+?)(?:\s+(?:into|in|on|onto|up|to)\b.*)?$", low)
        thing, _ = _thing(found.group(1) if found else "things")
        one = "tower" if "tower" in low or "cube" in low or "block" in low else "stack"
        proof = f"{capital(_every(thing))} that was there at the start is in one {one}. It stands by itself, {away}."
        reject = f"{capital(_a(thing))} is left over, there is more than one {one}, it fell, or {_a(thing)} is still in the gripper."
    elif re.search(r"\b(?:pack|fulfil+|ship)\b", low):
        one = "order" if "order" in low else "box"
        proof = f"The {'box holds exactly what the order lists' if one == 'order' else 'box holds everything it should'}, nothing else, and nothing is damaged."
        reject = "Something is missing, extra, wrong or damaged."
    elif re.search(r"\b(?:sort|separate)\b", low):
        found = re.search(r"(?:sort|separate)\s+(.+?)(?:\s+(?:into|in|by|to)\b.*)?$", low)
        thing, _ = _thing(found.group(1) if found else "things")
        one = "tray" if "tray" in low else "batch"
        proof = f"{capital(_every(thing))} is in the place for its kind, {away}."
        reject = f"{capital(_a(thing))} is in the wrong place, on the floor or left over."
    elif re.search(r"\b(?:inspect|check|photograph|scan|look at|examine)\b", low):
        found = re.search(r"(?:inspect|check|photograph|scan|look at|examine)\s+(.+?)(?:\s+(?:and|for|from|with)\b.*)?$", low)
        thing, _ = _thing(found.group(1) if found else "parts")
        one = thing.split()[-1]
        proof = f"Every side of the {thing} that matters is in a clear picture, and the {thing} has an answer."
        reject = f"A side is blurred, hidden or missing, or the {thing} has no answer."
    elif move:
        thing, many = _thing(move.group(1))
        where = re.sub(r"^(?:the|a|an|its|my|their|one|every|each)\s+", "", move.group(3).strip())
        on = move.group(2) in ("onto", "on") or (move.group(2) == "to" and where.split()[-1] in _ON)
        one = "load" if many else thing.split()[-1]
        proof = (f"{capital(_every(thing))} that was there at the start is {'on' if on else 'in'} the {where}, {away}." if many else
                 f"The {thing} is {'on' if on else 'in'} the {where}, {away}.")
        reject = (f"{capital(_a(thing)) if thing != 'thing' else 'Something'} is left behind, dropped beside the {where} or damaged, or something that does not belong is {'on' if on else 'in'} the {where}." if many else
                  f"The {thing} is anywhere else, dropped or damaged.")
    elif verb in ("fold", "wipe", "clean", "fill", "open", "close", "assemble", "insert", "screw", "plug", "press", "label", "wrap", "cut", "pour", "weld", "paint"):
        thing, _ = _thing(" ".join(low.split()[1:]) or "piece")
        one = thing.split()[-1]
        done = {"fold": "is folded flat, the way you showed it", "wipe": "is wiped all over", "clean": "is clean all over"}.get(verb, "is finished the way you showed it")
        proof = f"The {thing} {done}, {away}."
        reject = f"The {thing} is only partly done, damaged, or still held by the robot."
    else:
        one = "job"
        proof = f"All of this is done: {said[:1].lower() + said[1:]}. The robot has let go and moved away."
        reject = "Any of it is missing or damaged, or the robot is still holding something."
    return {"title": title, "proof": proof, "reject": reject}


def _path(station, name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", str(name)):
        raise Trouble("There is no job with that name here.")
    return station.home / "jobs" / f"{name}.json"


@offer("job.propose")
def propose(station, body):
    """What Station makes of a sentence, to show before anything is saved."""
    return {"job": from_words(body.get("words", ""))}


@offer("job.save")
def save(station, body):
    """Save a job from words, or change the sentences of one. Each change gets its own number; old answers keep the old words."""
    name = body.get("id")
    known = read_json(_path(station, name)) if name else None
    if name and not isinstance(known, dict):
        raise Trouble("That job is not here any more.")
    value = dict(known or from_words(body.get("words") or ""))
    for key, most in (("title", 200), ("proof", 600), ("reject", 600)):
        if body.get(key) is not None:
            text = " ".join(str(body[key]).split())[:most]
            if not text:
                raise Trouble("That sentence cannot be empty.")
            value[key] = text
    rev = known["rev"] if known and value == known else (known or {}).get("rev", 0) + 1
    path = _path(station, name) if name else fresh(station.home / "jobs" / f"{slug(value['title'], 'job')}.json")
    value.update(id=path.stem, rev=rev)
    write_json(path, value)
    choose(station, {"id": path.stem})
    return {"job": value}


@offer("job.choose")
def choose(station, body):
    """Work on this job from now on. The photos and the setups of another job stay with that job."""
    value = read_json(_path(station, body.get("id", "")))
    if not isinstance(value, dict):
        raise Trouble("That job is not here.")
    chosen = {"id": body["id"], "rev": value["rev"]}
    with station.edit() as facts:
        if facts.get("job") != chosen:
            changed = (facts.get("job") or {}).get("id") == chosen["id"]
            facts["job"] = chosen
            station.note(f"The job {'was changed' if changed else 'is now'}: {value['title']}.")
    return {"job": {**value, **chosen}}


@offer("job.list")
def all_jobs(station, body):
    found = [read_json(path) for path in sorted((station.home / "jobs").glob("*.json"))]
    return {"jobs": [one for one in found if isinstance(one, dict)]}
