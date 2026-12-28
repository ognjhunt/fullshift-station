"""Real Station controls, isolated browser, no real controller or external services."""

import os
from pathlib import Path
from unittest import TestCase, skipUnless
from urllib.parse import urlsplit

from .drive import ENGINE, browser, sync_playwright

WEB = Path(__file__).parents[2] / "web"
ORIGIN = "http://station.invalid"
PAGE = """<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="app.css"><main><div id="controls" class="stack"></div></main>
<script type="module">
import { control } from './production.js';
window.calls = [];
window.current = {fingerprint:'a'.repeat(64),phase:'ready',local:{link:'one',cycle:1,setup:1,ready:true,guard:true}};
window.controls = control(document.getElementById('controls'));
controls.update(current);
</script>"""
STUB = """
export const tab='temporary';
export async function refresh() {}
export async function call(method, value) {
  window.calls.push([method, value]);
  if (method === 'shift.local' && value.op === 'start') return {start:123};
  if (method === 'production.start') return {token:'demo'};
  return {};
}
"""


@skipUnless(sync_playwright or ENGINE, "Playwright is not installed")
class LocalStart(TestCase):
    def test_guard_is_one_local_decision_only_for_the_current_test(self):
        from playwright.sync_api import expect

        def route(r):
            path = urlsplit(r.request.url).path
            if not r.request.url.startswith(ORIGIN + "/"):
                return r.abort()
            if path == "/":
                return r.fulfill(content_type="text/html", body=PAGE)
            if path in ("/ui.js", "/production.js", "/app.css"):
                return r.fulfill(
                    path=WEB / path[1:],
                    content_type="text/css" if path.endswith(".css") else "text/javascript",
                )
            script = {
                "/eyes.js": "export const eyes=new Map();",
                "/page.js": STUB,
                "/shift.js": "export const shift={phase:'waiting',captured:true,hidden:{}};",
            }.get(path)
            return r.fulfill(content_type="text/javascript", body=script) if script else r.abort()

        page = browser().new_page(viewport={"width": 390, "height": 760})
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/*", route)
        page.goto(ORIGIN)
        box = page.get_by_role("checkbox")
        begin = page.get_by_role("button", name="Start unpaid test", exact=True)
        expect(box).to_have_count(1)
        expect(begin).to_be_disabled()
        expect(page.get_by_text("Equipment matched.", exact=False)).to_be_visible()
        box.click()
        expect(begin).to_be_enabled()
        # A changed program invalidates the tick. No command before a fresh click.
        page.evaluate("current.fingerprint='b'.repeat(64); controls.update(current)")
        expect(box).not_to_be_checked()
        expect(begin).to_be_disabled()
        self.assertEqual(page.evaluate("calls"), [])
        box.click()
        if os.environ.get("STATION_CONTROL_PREVIEW"):
            page.screenshot(path=os.environ["STATION_CONTROL_PREVIEW"])
        begin.click()
        self.assertEqual(
            page.evaluate("calls[0]"), ["shift.local", dict(op="start", cycle=1, confirm=True, guard=True)]
        )
        expect(box).to_have_count(0)
        page.evaluate("current.local.start=123; current.allowed=true; controls.update(current)")
        page.wait_for_function("calls.some(([name])=>name==='production.start')")
        expect(page.get_by_role("button", name="End early", exact=True)).to_be_visible()
        page.evaluate(
            "current.allowed=false; current.local={...current.local,guard:false,cycle:2,start:0}; controls.update(current)"
        )
        start = page.get_by_role("button", name="Start", exact=True)
        expect(start).to_be_enabled()
        expect(box).to_have_count(0)
        start.click()
        self.assertEqual(
            page.evaluate("calls.filter(([name])=>name==='shift.local').at(-1)"),
            ["shift.local", dict(op="start", cycle=2, confirm=True)],
        )
        self.assertFalse(errors)
