"""Alternate real, static standalone reports in one disposable browser. Time opening separately from generation."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from history import plan, revision, run, summaries
from workloads import records


def render(home, commit, args):
    home.mkdir()
    root = records(home, args.size, True, args.through, args.same_day)
    with run.revision(commit, home) as (src, _, _):
        shutil.copytree(src / "assets", root / "assets", dirs_exist_ok=True)
        subprocess.run([sys.executable, "-B", str(src / "fullshift"), "page"], env={**os.environ, "FULLSHIFT_HOME": str(root)},
                       cwd=src, timeout=600, capture_output=True, check=True)
    return root / "index.html"


def sample(browser, path, scripts, verify_last):
    page = browser.new_page(java_script_enabled=scripts)
    errors = []
    page.set_default_timeout(30000)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith("file:") else route.abort())
    try:
        if scripts:
            # Distinguish browser actionability and protocol delays from actual input to paint.
            page.add_init_script("""addEventListener("click", event => {
                if (event.target.id !== "check") return;
                requestAnimationFrame(() => {
                    if (!document.getElementById("say").getClientRects().length) return;
                    requestAnimationFrame(() => {
                        window.promptPaint = performance.now() - event.timeStamp;
                        // A long daily table can leave an expanded prompt entirely below the viewport.
                        const box = document.getElementById("words").getBoundingClientRect();
                        window.promptVisible = box.width > 0 && box.height > 0 &&
                            box.bottom > 0 && box.right > 0 && box.top < innerHeight && box.left < innerWidth;
                    });
                });
            }, true);""")
        # Same opening milestone as the original standalone workload.
        start = time.perf_counter()
        page.goto(path.as_uri())
        page.locator("article").first.wait_for()
        if scripts:
            page.evaluate("() => requestAnimationFrame(() => requestAnimationFrame(() => window.painted = true))")
            page.wait_for_function("() => window.painted === true", polling=5)
        ready = time.perf_counter()
        result = {"open_ms" if scripts else "static_visible_ms": (ready-start)*1000}
        if scripts:
            page.locator("#check").click()
            page.locator("#say").wait_for(state="visible")
            result["check_ms"] = (time.perf_counter()-ready)*1000
            page.wait_for_function("() => typeof window.promptPaint === 'number'", polling=10)
            result["input_to_paint_ms"], result["prompt_visible"] = page.evaluate("[window.promptPaint, window.promptVisible]")
            assert result["input_to_paint_ms"] >= 0
        # Compare the entire static document on the first and last pair, then count every time.
        if verify_last:
            page.locator("article").last.wait_for()
            page.locator("article summary").last.focus()
            page.keyboard.press("Enter")
            assert page.evaluate("() => document.activeElement.parentElement.open === true")
            result["last_ms"] = (time.perf_counter()-start)*1000
            digest = page.evaluate("""() => Array.from(document.querySelectorAll('article'),
                el => [el.textContent, Array.from(el.querySelectorAll('img'), img => [img.getAttribute('src'), img.alt])])""")
            # Opening the last details can leave the first lazy photo far outside the viewport.
            # Visit it after the timers and still require the original to load successfully.
            photo = page.locator("article img").first
            photo.scroll_into_view_if_needed()
            page.wait_for_function("document.querySelector('article img').complete", polling=25)
            assert photo.evaluate("img => img.naturalWidth > 0 && img.naturalHeight > 0"), "First report photo failed to load"
            result["articles_sha256"] = hashlib.sha256(json.dumps(digest).encode()).hexdigest()
        count = page.locator("article").count()
        assert count and not errors, errors
        return result, count
    finally:
        page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=revision, required=True)
    parser.add_argument("--after", type=revision, default="HEAD")
    parser.add_argument("--samples", type=int, default=102)
    parser.add_argument("--size", type=int, default=10000)
    parser.add_argument("--through", type=datetime.fromisoformat,
                        default=(datetime.now().astimezone()-timedelta(days=2)).replace(hour=20, microsecond=0))
    parser.add_argument("--same-day", action="store_true")
    parser.add_argument("--no-script", action="store_true")
    parser.add_argument("--browser", choices=("chrome", "msedge", "chromium", "firefox", "webkit"), default="chromium")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (args.output.exists() or not 1 <= args.size <= 10000 or args.through.tzinfo is None
            or not 3 <= args.samples <= 600 or args.samples % 3):
        parser.error("Use a new output, 1..10000 attempts, an offset timestamp and 3..600 samples divisible by three")
    if args.through.year < 2000 or args.through > datetime.now(timezone.utc):
        parser.error("Use an end time since 2000 in the past")
    args.through = args.through.astimezone(timezone.utc).isoformat()
    rows = []
    report = dict(trials={"page": rows}, settings={k: v for k, v in vars(args).items() if k != "output"},
                  seed=run.SEED, host=run.describe(), driver=revision("HEAD"), complete=False,
                  started=datetime.now(timezone.utc).isoformat(), failures=[], offscreen_prompts=[])
    args.output.parent.mkdir(exist_ok=True, parents=True)

    def save():
        part = args.output.with_suffix(".part")
        part.write_text(json.dumps(report, indent=1, allow_nan=False)+"\n", encoding="utf-8")
        part.replace(args.output)

    run.room(tempfile.gettempdir(), args.size*48000+520*run.MIB)
    save()
    try:
        with tempfile.TemporaryDirectory(prefix="station-view-") as temp:
            home = Path(temp)
            run.isolate(home)
            paths = {side: render(home/side, commit, args) for side, commit in zip("ab", (args.before, args.after))}
            report["bytes"] = {side: path.stat().st_size for side, path in paths.items()}
            from playwright.sync_api import sync_playwright
            with sync_playwright() as driver:
                engine = args.browser
                options = {"channel": engine} if engine in ("chrome", "msedge") else {}
                with getattr(driver, "chromium" if options else engine).launch(**options) as browser:
                    report["version"] = browser.version
                    for side, n in plan(args.samples):
                        if n > len(rows):
                            run.room(temp, 48*run.MIB)
                            rows.append(dict(n=n, first=side))
                        result, count = sample(browser, paths[side], not args.no_script, n in (1, args.samples))
                        if not args.no_script and not result.pop("prompt_visible"):
                            report["offscreen_prompts"].append({"n": n, "side": side})
                        assert count == report.setdefault("articles", count)
                        if "articles_sha256" in result:
                            digest = result.pop("articles_sha256")
                            assert digest == report.setdefault("articles_sha256", digest)
                        if args.same_day:
                            assert count == args.size
                        rows[-1][side] = result
                        if n % 5 == 0 or n == 1:
                            print(n, side, result, flush=True)
                            save()
            report.update(results=summaries(report["trials"]), complete=True)
    except BaseException as exc:
        report["failures"].append(str(exc))
        raise
    finally:
        report["ended"] = datetime.now(timezone.utc).isoformat()
        save()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    main()
