"""Is everything in order at this station? One pass over the settings, the cameras, the robot, the people, the agent and this computer.

    run(root, now)     [{"what", "answer": passed | failed | could not check, "says", "do"}]
    says(found)        the same in words, what is wrong first

It looks and changes nothing. It is for the first day, for the morning after, and for whoever is called and has never seen
this station. What it cannot tell on this computer it says it could not check.
"""
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import cameras
import common
import oncall
import people
import rounds
import sources
from common import clock, since, spoken, words

PASSED, FAILED, UNCHECKED = rounds.PASSED, rounds.FAILED, rounds.UNCHECKED
SHARED_FOLDERS = ("onedrive", "dropbox", "google drive", "googledrive", "icloud", "mobile documents", "creative cloud files")


def run(root, now, ask=subprocess.run, system=None):
    """Everything at once, and never longer than about twenty-five seconds: a slow camera must not hide the rest."""
    root = Path(root)
    jobs = [lambda: _computer(root, system or platform.system(), ask), lambda: _watch(root, now), lambda: _site(root, now), lambda: _cameras(root, now),
            lambda: _robot(root, now), lambda: _people(root, now), lambda: _agent(root, now), lambda: _website(root),
            lambda: _records(root)]
    names = ("this computer", "the watch", "shift hours", "cameras", "the robot", "somebody to call", "the agent", "the website",
             "the records")
    results = [None] * len(jobs)

    def go(place, job):
        try:
            results[place] = job()
        except Exception as problem:                         # a damaged settings file is a finding, not the end of the list
            results[place] = [one(names[place], FAILED, words(problem, 300) or type(problem).__name__, "Put that right, then run this again.")]
    threads = [threading.Thread(target=go, args=(place, job), daemon=True) for place, job in enumerate(jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(23)
    return [item for place, found in enumerate(results)
            for item in (found if found is not None else [one(names[place], UNCHECKED, "It took too long to answer.", "Run this again.")])]


def one(what, answer, says_, do=None):
    return {"what": what, "answer": answer, "says": words(says_, 400), "do": do if answer != PASSED else None}


def says(found):
    order = (FAILED, UNCHECKED, PASSED)
    head = ", ".join(f"{sum(each['answer'] == answer for each in found)} {answer}" for answer in order if any(each["answer"] == answer for each in found))
    lines = [f"{each['answer'].upper() if each['answer'] == FAILED else each['answer']}: {each['what']}. {each['says']}" + (f"\n    {each['do']}" if each["do"] else "")
             for answer in order for each in found if each["answer"] == answer]
    return "\n".join([head[0].upper() + head[1:] + ".", *lines])


# ------------------------------------------------------------------------------------------------ this computer

def _computer(root, system, ask):
    out = []
    if sys.version_info < (3, 9):
        out.append(one("Python", FAILED, f"This is Python {platform.python_version()}. Station needs 3.9 or later.", "Install a newer Python the usual way for this system."))
    space = shutil.disk_usage(root)
    low = space.free < 5 * 10**9
    out.append(one("disk", FAILED if low else PASSED, f"{space.free // 10**9} GB free.", "Make room on this disk before the night: a full disk stops the records."))
    try:
        probe = root / "watch" / ".probe"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
    except OSError as problem:
        out.append(one("data folder", FAILED, f"Station cannot write here ({problem.strerror}).", "Move the folder to a place this user may write to, such as the home folder."))
    if any(name in str(root.resolve()).lower() for name in SHARED_FOLDERS):
        out.append(one("data folder", FAILED, "It lies in a folder that is copied to the internet by another program. That locks files while they are written, and sends pictures out.",
                       "Move the Station folder out of it."))
    out.append(_sleep(system, ask))
    if any(each.get("picture", {}).get("from") in ("device", "stream") for each in _quietly(lambda: cameras.load(root), [])) and not shutil.which("ffmpeg"):
        out.append(one("ffmpeg", FAILED, "A camera here is read as a live stream or straight from the computer, and that needs ffmpeg.", "Install ffmpeg, or let the robot's software save a picture to a file."))
    return out


def _quietly(do, instead):
    try:
        return do()
    except (OSError, ValueError):
        return instead


def _sleep(system, ask):
    """Does this computer go to sleep by itself while it is plugged in? Each system is asked with one fixed question."""
    do = "Set this computer never to sleep while it is plugged in. The screen may switch off."
    question = {"Darwin": ["pmset", "-g"], "Windows": ["powercfg", "/query", "SCHEME_CURRENT", "SUB_SLEEP", "STANDBYIDLE"],
                "Linux": ["gsettings", "get", "org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type"]}.get(system)
    try:
        said = ask(question, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8).stdout if question else ""
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        said = ""
    if system == "Darwin":
        found = re.search(r"(?m)^\s*sleep\s+(\d+)", said)
        sleeps = int(found[1]) > 0 if found else None
    elif system == "Windows":                                # the words are in the computer's language: the first index is for mains, the second for battery
        found = re.findall(r":\s*0x([0-9a-fA-F]{8})\s*$", said, re.M)
        sleeps = int(found[-2], 16) > 0 if len(found) >= 2 else None
    else:
        sleeps = "nothing" not in said if said.strip() else None
    if sleeps is None:
        return one("sleep", UNCHECKED, "Whether this computer goes to sleep by itself could not be read.", do)
    return one("sleep", FAILED if sleeps else PASSED, "It goes to sleep by itself, and then nothing is watched." if sleeps else "It stays awake while it is plugged in.", do)


# ------------------------------------------------------------------------------------------------ the station

def _watch(root, now):
    seen = common.read(root / "watch" / "now.json")
    age = since((seen or {}).get("at"), now)
    if age is None or age > 180:
        return [one("the watch", FAILED, "It has never run here." if age is None else f"It stopped {spoken(age)} ago.", "Start it: ./fullshift watch. To keep it running by itself: ./fullshift keep-watch")]
    return [one("the watch", PASSED, f"Its last look was {spoken(max(0, age))} ago.")] + [
        one("inside the watch", FAILED, problem, "Put that right. The rest of the watch goes on meanwhile.") for problem in (seen.get("problems") or [])[:5]]


def _site(root, now):
    site = common.read(root / "watch" / "site.json", {}) or {}
    if not site.get("hours"):
        return [one("shift hours", UNCHECKED, "Nobody has said when shifts are, so Station takes every hour as a shift.", 'Save them: save site \'{"hours": "mon-fri 22:00-06:00"}\'')]
    slips = [says for says in (rounds.wrong(key, value) for key, value in site.items()) if says]
    if slips:
        return [one("the site's settings", FAILED, " ".join(slips), "Put them right in watch/site.json, or save them again: save site")]
    start = rounds.next_shift(site, now)
    return [one("shift hours", PASSED, f"{site['hours']}." + (f" The next shift begins {start.astimezone():%A} {clock(start)}." if start else ""))]


def _cameras(root, now):
    listed, out = cameras.load(root), {}
    if not listed:
        return [one("cameras", UNCHECKED, "No camera is set up. That is allowed: each unit is then settled in another way.", "See which cameras this job wants: layout")]

    def look(camera):
        name = f"camera {camera['id']}"
        try:
            old = cameras.outdated(camera, cameras.take(camera, root, now), now)
        except Exception as problem:
            out[camera["id"]] = one(name, FAILED, words(problem, 300) or type(problem).__name__, "Look at its cable and power first, then at its settings: settings camera")
            return
        if old:
            out[camera["id"]] = one(name, UNCHECKED, old, "While the robot works its software should save one each minute. Try again then.")
            return
        held, why = cameras.approved(root, camera)
        blind = next((each["cannot"] for each in cameras.watchable([camera]) if not camera.get("marks")), None)
        out[camera["id"]] = (one(name, UNCHECKED, f"It gives a picture. {why}, so Station cannot tell whether it moves.", f"Look at it together with a person, then: approve-view {camera['id']} THEIR-NAME") if not held
                             else one(name, UNCHECKED, f"It gives a picture. {blind}", "See settings camera.") if blind else one(name, PASSED, f"It gives a picture, and its view was approved by {held['by']}."))
    threads = [threading.Thread(target=look, args=(camera,), daemon=True) for camera in listed]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(21)
    return [out.get(camera["id"]) or one(f"camera {camera['id']}", FAILED, "It took too long to give a picture.", "Look at its cable and network.") for camera in listed]


def _robot(root, now):
    listed, out = sources.load(root), []
    for source in listed:
        tried = sources.test(source, now, root)
        out.append(one(f"source {source['id']}", PASSED if tried["ok"] else FAILED, tried["says"], "See what it needs: settings source"))
    lines = [path for path in (root / "outbox").glob("*.jsonl")] if (root / "outbox").is_dir() else []
    if lines:
        newest = max(path.stat().st_mtime for path in lines)
        age = now.timestamp() - newest
        out.append(one("the outbox", PASSED if age < 900 else UNCHECKED, f"The robot's software last wrote {spoken(max(0, age))} ago.", "When the robot is working, it should write at least once a minute."))
    if not out and not (root / "controller.csv").is_file():
        out.append(one("the robot", UNCHECKED, "Nothing here reads the robot, so its time and its stops are not known unless a person says so.",
                       "Connect its controller (settings source), or paste one line into its own program (robot-line)."))
    return out


def _people(root, now):
    wrong = people.check(root)
    if wrong:
        return [one("somebody to call", FAILED, each, "See settings person.") for each in wrong[:6]]
    book = people.load(root)
    if not book["people"]:
        return [one("somebody to call", FAILED, "Nobody is on the list, so nobody is told when something goes wrong.", "Add the operator first: settings person")]
    found = people.reachable(book, now)
    late = any(each["why"] for each in found["people"])      # one who has never answered cannot be counted on, whoever else can
    return [one("somebody to call", FAILED if not found["ok"] else UNCHECKED if late else PASSED, found["say"] or "Somebody who has answered a test alert can be reached for the next 12 hours.",
                "; ".join(f"{each['name']} {each['why']}" for each in found["people"] if each["why"]) + ". Then: test-call WHO" if any(each["why"] for each in found["people"]) else "Add somebody for those hours.")]


def _agent(root, now):
    chosen = oncall.settings(root)
    if not chosen:
        return [one("the agent on call", UNCHECKED, "None is chosen. The fixed rules watch and call people without it, but nobody reads the pictures at night.", "Choose one: settings agent")]
    kept = (common.read(root / "watch" / "state.json", {}) or {}).get("agent") or {}
    if not kept.get("tried"):
        return [one("the agent on call", UNCHECKED, f"{chosen['agent']} has not been tried yet.", "The watch tries it within a few seconds of starting.")]
    well = kept.get("well") == kept["tried"]
    return [one("the agent on call", PASSED if well else FAILED, f"{chosen['agent']}: {kept.get('says') or 'no reason given'} ({clock(kept['tried'])})", "Is it signed in on this computer, for this user, and is its plan or key used up?")]


def _website(root):
    pairing = common.read(root / ".fleet.json")
    if not pairing:
        return [one("the website", UNCHECKED, "This folder is not connected to Fullshift. The desktop app keeps its own connection.", "Get a code from Fleet on the website, then: ./fullshift connect")]
    return [one("the website", PASSED, f"Connected for {words(pairing.get('job') or 'a job', 60)} since {words(pairing.get('since') or '', 20)}"
                + (", trouble included." if pairing.get("watch") else ". Trouble is not shared, so the website cannot call anybody about it."))]


def _records(root):
    import watch
    old = watch.older(root)
    old.everything(), old.all_stations()
    return [one("the records", FAILED, old.left_out(), "Until then the count and the reports are not whole.")] if old.UNREADABLE else []


if __name__ == "__main__":
    found = run(sys.argv[1] if len(sys.argv) > 1 else os.getcwd(), common.utcnow())
    print(says(found))
