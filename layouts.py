"""Which cameras a job is best watched with, and what a different set cannot tell you, said before anybody travels.

    advise(work, cameras, ...)    what is recommended, what is missing, what that costs and what can stand in for it

A recommendation, never a condition: any robot, any camera set and no camera at all are accepted. What changes is how much can
be proved. The cameras that the robot's own model was trained with come first, and where they are now is where they stay: a
model that sees from a new place often stops working. What is recommended here is added beside them.
"""
import re

import common

OVERHEAD, SIDE, WRIST = "overhead", "side", "wrist"
BENCH = "The whole work area from above: what comes in, where the work is done and where it goes out."

# For each kind of work: how a job says it, the views that settle it, what hides from every camera, and what proves it without one.
# "needs" are the views without which an attempt often ends in "cannot tell"; the others make the answer quicker or surer.
WORK = {
    "pack orders": {
        "title": "Pack orders into bags, mailers or boxes", "like": ("pack", "mailer", "order", "ship", "bag", "envelope", "box up"),
        "needs": {OVERHEAD: "The whole bench from above: the goods, the open package and where it goes out."},
        "better": {SIDE: "The package's edge from the side: is it closed, and has the gripper let go?", WRIST: "What the gripper holds, and small labels."},
        "hides": "Once a package is closed no camera shows what is in it. Take the end picture before it closes, or weigh it.",
        "proof": "The site's own scan of each finished order, or a scale where the packages go out."},
    "fill trays": {
        "title": "Put the right things in trays, kits or cartons", "like": ("fill", "tray", "kits", "kitting", "a kit", "carton", "portion", "blister"),
        "needs": {OVERHEAD: "The tray from straight above, large enough to count what is in it."},
        "better": {WRIST: "What the gripper holds.", SIDE: "Things that lie on top of each other."},
        "hides": "Things under other things. Count in layers, or weigh.", "proof": "A scale with the right weight for one tray, or a person counting ten of them."},
    "sort": {
        "title": "Sort or move single things from one place to others", "like": ("sort", "parcel", "bin", "singulat", "induct", "pick and place", "transfer"),
        "needs": {OVERHEAD: "The place things come from and the mouths of the places they go to."},
        "better": {WRIST: "The label or barcode as it is picked."},
        "hides": "What lies deep in a bin. Watch the mouth of the bin and count what goes in.", "proof": "The site's scan at each destination, or a count by a person when a bin is emptied."},
    "stack": {
        "title": "Stack boxes, cubes or pallets", "like": ("stack", "pallet", "tower", "layer"),
        "needs": {OVERHEAD: "The footprint, so that nothing hangs over.", SIDE: "The height and the layers. From above one box looks like five."},
        "better": {}, "hides": "The far side of a full pallet.", "proof": "The site's pallet label or shipping record."},
    "tend a machine": {
        "title": "Load and unload a machine", "like": ("tend", "machine", "cnc", "press", "mould", "mold", "oven", "fryer", "load and unload"),
        "needs": {SIDE: "The machine's door and the place the part sits, from outside the robot's reach."},
        "better": {OVERHEAD: "The rack of parts in and parts out.", WRIST: "Whether the part is seated."},
        "hides": "The inside of a closed machine.", "proof": "The machine's own cycle counter, read at the start and the end of the shift."},
    "fold": {
        "title": "Fold cloth, laundry or cardboard", "like": ("fold", "laundry", "towel", "cloth", "garment", "napkin"),
        "needs": {OVERHEAD: "The folding surface and the finished stack, with the whole piece in view when it lies flat."},
        "better": {SIDE: "The edges and the height of the stack.", WRIST: "Both grippers, when there are two arms."},
        "hides": "A bad fold in the middle of a stack. Take the end picture before the next piece goes on top.", "proof": "A person feeling through ten finished pieces."},
    "assemble": {
        "title": "Put parts together, plug in or screw", "like": ("assembl", "insert", "plug", "screw", "cable", "connector", "glue"),
        "needs": {SIDE: "The joint itself, close and sharp enough to see whether it is fully home."},
        "better": {WRIST: "The last centimetre.", OVERHEAD: "The parts in and the finished ones out."},
        "hides": "Whether a plug has clicked or a screw is tight. A picture cannot show it.", "proof": "The site's own test of the finished part, or the screwdriver's own reading."},
    "clean": {
        "title": "Wipe, wash or clear a surface", "like": ("clean", "wipe", "wash", "clear the table", "dishes", "disinfect", "tidy"),
        "needs": {OVERHEAD: "The whole surface, the same view before and after."},
        "better": {SIDE: "A low view against the light, which shows streaks and wet patches."},
        "hides": "Whether it is clean enough to eat from. That is not something to see.", "proof": "The site's own check, such as a swab or a person's look."},
    "carry": {
        "title": "Drive or walk things from place to place", "like": ("carry", "deliver to", "cart", "tote", "drive", "mobile", "restock", "shelf", "humanoid"),
        "needs": {"at each stop": "A fixed camera at the place things are handed over. The robot's own cameras see somewhere else each second."},
        "better": {WRIST: "The robot's own view when it sets something down."},
        "hides": "Everything between the stops.", "proof": "A scan at each stop, by the robot or by the person who takes it."},
    "other": {
        "title": "Another kind of work", "like": (), "needs": {OVERHEAD: BENCH},
        "better": {SIDE: "Height, and whether the gripper has let go.", WRIST: "What the gripper holds."},
        "hides": "Whatever is behind the arm, inside something or under something else.", "proof": "The site's own record of finished work, or a person checking a few by hand."},
}

# What can stand in when there is no fitting camera. Each of these is a real way to know, and a unit says which one settled it.
INSTEAD = {"site record": "the site's own scan, order list or tally", "scale": "a scale or counter where finished work goes out",
           "machine": "the machine's or the robot's own counter, read and written down", "person": "a person who checks and says so by name"}


def work_of(job):
    """Which kind of work a job card is about, from its own words. The card may also say it outright, as "work"."""
    job = job or {}
    if job.get("work") in WORK:
        return job["work"]
    said = " ".join(str(job.get(key) or "") for key in ("title", "unit", "counted_as", "description")).lower()
    title = str(job.get("title") or "").lower()              # what the job is called says more than what its rules mention
    times = lambda word, text: len(re.findall(rf"\b{re.escape(word)}", text))
    scores = {name: sum(times(word, said) + 3 * bool(times(word, title)) for word in one["like"]) for name, one in WORK.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "other"


def _shows(camera):
    """The recommended view a camera stands for, by what its owner calls it and by what it sits on."""
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", f"{camera.get('view') or ''} {camera.get('id') or ''}").lower()       # camTop is cam top
    fixed = camera.get("mount") == "fixed"                   # what is bolted down is not on the arm, whatever it is called
    if camera.get("mount") == "arm" or not fixed and re.search(r"wrist|gripper|(?<![a-z])hand(?!ed|over|le|off|ing)", name):
        return WRIST
    if re.search(r"(?<![a-z])(over|top|above|ceiling|high|bird)", name):      # and not handover, stop or desktop
        return OVERHEAD
    if camera.get("mount") == "moving" or any(word in name for word in ("head", "chest", "mast")):
        return "on the robot"
    return SIDE


def known(cameras, robot_state=False, tries=False, helped=False, instead=()):
    """Which of the eight numbers will read "not known" with this set: [(number, why, what would settle it)]."""
    fixed = [one for one in cameras if _shows(one) not in (WRIST, "on the robot")]
    judged = bool(fixed) or bool(set(instead) - {"person"})
    out = []
    if not judged:
        out.append(("good units", "no fixed camera and no other record shows how a unit came out" if not cameras else
                    "only a camera on the robot sees the work, and it has often turned away by the end",
                    "let the robot look back at the finished unit at the end of each cycle, or use " + INSTEAD["site record"]))
    if not helped:
        out.append(("good alone", "nothing here records when a person helps", "press \"I stepped in\", or let the robot's remote program write it down"))
        out.append(("stepped in", *out[-1][1:]))
    if not robot_state:
        out.append(("where the time went", "the robot gives no word on whether it is working", "connect its controller or one line in its own program"))
        out.append(("back to work", *out[-1][1:]))
    if not any(one.get("marks") for one in cameras):
        out.append(("in its place", "no camera here can show that something moved", "approve the views, or have a person check against a mark on the bench"))
    if not tries:
        out.append(("its own normal", "units are not timed one by one", "one line at the start and at the end of each unit from the robot's program"))
    return out


def advise(work, cameras, robot_state=False, tries=False, helped=False, instead=()):
    """{"work","title","recommended","there","missing","hides","proof","not known","says"}: what to add, and what it costs not to."""
    one = WORK.get(work) or WORK["other"]
    there = {}
    for camera in cameras:
        there.setdefault(_shows(camera), []).append(camera.get("id"))
    recommended = [{"view": view, "why": why, "needed": view in one["needs"]} for view, why in [*one["needs"].items(), *one["better"].items()]]
    fixed = any(view in there for view in (OVERHEAD, SIDE))
    missing = [each for each in recommended if each["view"] not in there and not (each["view"] == "at each stop" and fixed)]
    unknown = known(cameras, robot_state, tries, helped, instead)
    says = [f"{one['title']}. Recommended:"] + [f"- {each['view']}{'' if each['needed'] else ', if you can'}: {each['why']}" for each in recommended]
    if not cameras:
        says.append("There is no camera. That is allowed. Each unit is then settled by " + (", or by ".join(INSTEAD[way] for way in instead) if instead else
                    "nothing yet, so choose one: " + "; ".join(INSTEAD.values())) + ".")
    for each in [each for each in missing if each["needed"] and cameras]:
        says.append(f"There is no {each['view']} view, and many units will end as \"cannot tell\" without it. Add one, or use this instead: {one['proof']}")
    says.append(f"What no camera shows: {one['hides']}")
    for why, fix in dict.fromkeys((why, fix) for _, why, fix in unknown):
        names = " and ".join(name for name, *rest in unknown if rest == [why, fix])
        says.append(f"Not known here: {names}, because {why}. To change that: {fix}.")
    says.append("Leave the cameras that the robot's own model uses where they are. Add others beside them.")
    return {"work": work if work in WORK else "other", "title": one["title"], "recommended": recommended, "there": there, "missing": missing,
            "hides": one["hides"], "proof": one["proof"], "not known": unknown, "says": [common.words(line, 600) for line in says]}
