"""Time the operator flow in an empty Station, through a reset and a counted tower."""
import time

from receiver import roles


def setup(args, page, home, row, code, save):
    from browser import receiver_log
    page.set_default_timeout(45000)
    steps = row["steps"] = []
    started = time.monotonic()

    def click(name):
        page.get_by_role("button", name=name).first.click()

    def until(text, tag="h1"):
        page.locator(tag, has_text=text).first.wait_for()

    def step(name, action, target=None, tag="h1"):
        before = time.monotonic()
        action()
        if target:
            until(target, tag)
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        steps.append(dict(name=name, elapsed_ms=(time.monotonic()-before)*1000))
        save()

    def shot(name):
        path = args.output.with_suffix("."+name+".jpg")
        if path.exists():
            raise RuntimeError("Choose an unused screenshot name")
        page.screenshot(path=str(path), type="jpeg", quality=82, full_page=True)

    def move(to):
        page.evaluate("bench.moving = true")
        page.wait_for_timeout(2000)
        page.evaluate("scene => {bench.scene = scene; bench.moving = false}", to)

    until("Set up your work cell")
    shot("start")
    step("Open cameras", lambda: click("Choose the cameras"), "Which camera is which?")
    tiles = page.locator(".tile")
    tiles.nth(2).get_by_role("button", name="From above").wait_for()
    for i, label in enumerate(("From above", "From the side")):
        step(label, lambda: tiles.nth(i).get_by_role("button", name=label).click())
    step("Use cameras", lambda: click("Use these"), "What should it do?")
    page.get_by_label("What should the robot do?").fill("Stack all the cubes into one tower")
    step("Continue", lambda: click("Continue"), "Is this right?")
    step("Confirm", lambda: click("That is right"), "Do the job once")
    page.wait_for_timeout(1600)
    step("Practice including two seconds of motion and settling", lambda: move("done"), "Is this one finished?")
    step("Confirm practice", lambda: click("Yes, it is finished"), "Connect it to Fullshift")
    page.get_by_label("The code").fill(code)
    step("Pair with local fixture", lambda: click("Connect"), "Waiting for the next job", "h2")
    page.get_by_text("Starting views captured.", exact=False).first.wait_for()
    row["paired_ms"] = (time.monotonic()-started)*1000
    expected = {role for role, _ in roles(args.views)}
    row["jobs"] = []
    for i, (scene, answer) in enumerate((("start", "not a job"), ("done", "finished")), 1):
        # Give Station an idle view of this tray before each movement.
        page.evaluate("n => bench.attempt = n", i)
        page.wait_for_timeout(3600)
        move(scene)
        until("Waiting for the next job", "h2")
        limit = time.monotonic()+45
        while time.monotonic() < limit:
            jobs = [one for one in receiver_log(home) if one.get("shots")]
            if len(jobs) >= i:
                break
            page.wait_for_timeout(200)
        assert len(jobs) == i and jobs[-1]["number"] == i
        work = jobs[-1]
        row["jobs"].append(work)
        save()
        assert work["answer"] == answer and not work["unseen"] and not work.get("mismatch")
        assert all(photo["tag"] == i for photo in work["shots"])
        assert any(photo["when"] == "during" for photo in work["shots"])
        for when in ("before", "after"):
            group = [photo for photo in work["shots"] if photo["when"] == when]
            assert len(group) == len(expected) and {p["camera"] for p in group} == expected
            assert all(p["height"] == args.height for p in group)
    page.locator(".fact.huge dd", has_text="1").wait_for()
    row["displayed"] = page.locator(".fact.huge dd").first.inner_text().strip()
    assert row["displayed"] == "1"
    row["page"] = page.evaluate("measurements()")
    row["opened"] = page.evaluate("bench.opened")
    assert set(row["opened"]) == {device for _, device in roles(args.views)}
    shot("shift")
    save()
