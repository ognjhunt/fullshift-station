"""Chromium endurance driver with limited DevTools body history, on Playwright's private browser pipe.

The usual Playwright page calls Network.enable with default buffers. On a long job stream
that can keep hundreds of MiB of already-sent bodies. Use our own target for this optional
measurement so the limits apply to its only inspector. No application or HTTP payload changes.
"""
import json
import time
from urllib.parse import urlsplit


LIMITS = dict(maxTotalBufferSize=1024*1024, maxResourceBufferSize=65536, maxPostDataSize=0)


def http_failure(base, status, url):
    """Name a local request class without retaining tickets, file paths or query strings."""
    message = f"HTTP {status}"
    if not url.startswith(base + "/"):
        return message
    path = urlsplit(url).path
    kind = {"/open": "entry", "/": "page", "/favicon.ico": "favicon", "/mark.svg": "favicon"}.get(path, "resource")
    if path.startswith("/files/"):
        kind = "picture"
    elif path.startswith("/api/"):
        kind = "API"
    return f"{message} ({kind})"


class Target:
    def __init__(self, browser, base, failures):
        origin = urlsplit(base)
        if not origin.port or base != "http://127.0.0.1:"+str(origin.port):
            raise ValueError("Only the temporary loopback station is eligible")
        self.base, self.failures = base, failures
        self.seq = 0
        self.answers = {}
        # One blank page runs the synchronous Playwright event loop during waits.
        # It stays blank, behind Station, and its entire process costs are included.
        self.pump = browser.new_page()
        self.wait_for_timeout = self.pump.wait_for_timeout
        self.control = browser.new_browser_cdp_session()
        send = self.control.send
        self.context = send("Target.createBrowserContext", {"disposeOnDetach": True})["browserContextId"]
        target = send("Target.createTarget", {"url": "about:blank", "browserContextId": self.context})["targetId"]
        self.session = send("Target.attachToTarget", {"targetId": target, "flatten": False})["sessionId"]
        self.control.on("Target.receivedMessageFromTarget", self.receive)
        send("Target.activateTarget", {"targetId": target})

    def post(self, method, params, wait=True):
        self.seq += 1
        n = self.seq
        if wait:
            self.answers[n] = None
        self.control.send("Target.sendMessageToTarget", dict(sessionId=self.session, message=json.dumps(
            dict(id=n, method=method, params=params))))
        return n

    def receive(self, event):
        if event["sessionId"] != self.session:
            return
        packet = json.loads(event["message"])
        name, data = packet.get("method"), packet.get("params", {})
        if packet.get("id") in self.answers:
            self.answers[packet["id"]] = packet
        elif name == "Fetch.requestPaused":
            word = {"requestId": data["requestId"]}
            if data["request"]["url"].startswith((self.base+"/", "data:", "blob:")):
                self.post("Fetch.continueRequest", word, wait=False)
            else:
                self.failures.append("Unexpected external request")
                self.post("Fetch.failRequest", dict(word, errorReason="BlockedByClient"), wait=False)
        elif name == "Network.responseReceived" and data["response"]["status"] >= 400:
            response = data["response"]
            self.failures.append(http_failure(self.base, response["status"], response.get("url", "")))
        elif name == "Runtime.exceptionThrown":
            self.failures.append("Page exception")
        elif packet.get("error"):
            self.failures.append("Inspector could not handle a request")

    def send(self, method, **params):
        n = self.post(method, params)
        deadline = time.monotonic()+30
        while self.answers[n] is None:
            if time.monotonic() > deadline:
                raise TimeoutError("Timed out in " + method)
            self.wait_for_timeout(2)
        result = self.answers.pop(n)
        if result.get("error"):
            raise RuntimeError("Chromium did not accept " + method)
        return result["result"]

    def evaluate(self, expression, *params):
        if params or expression.startswith(("() =>", "async () =>")):
            expression = "("+expression+")("+",".join(map(json.dumps, params))+")"
        reply = self.send("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if reply.get("exceptionDetails"):
            raise RuntimeError("Station page evaluation failed")
        return reply["result"].get("value")

    def wait(self, test, seconds):
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            if self.evaluate(test):
                return
            self.wait_for_timeout(25)
        raise TimeoutError("Station did not show the requested screen")

    def open(self, url, fixture, *, slowdown=1):
        if not url.startswith(self.base+"/"):
            raise ValueError("Launch did not point to this station")
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.send("Network.enable", **LIMITS)
        self.send("Network.setCacheDisabled", cacheDisabled=True)
        self.send("Network.setBypassServiceWorker", bypass=True)
        self.send("Fetch.enable", patterns=[dict(urlPattern="*", requestStage="Request")])
        self.send("Emulation.setDeviceMetricsOverride", width=1280, height=800, deviceScaleFactor=1, mobile=False)
        if slowdown != 1:
            self.send("Emulation.setCPUThrottlingRate", rate=slowdown)
        self.send("Page.addScriptToEvaluateOnNewDocument", source=fixture)
        if self.send("Page.navigate", url=url).get("errorText"):
            raise RuntimeError("Station could not open")
        self.wait("document.readyState === 'complete' && !!document.querySelector('main h1, main h2')", 30)
        self.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        if self.evaluate("document.hidden"):
            raise RuntimeError("The isolated Station page is not in front")

    def interact(self, screen):
        """Send a trusted click at the visible navigation link. Require the destination to appear."""
        if screen not in ("setup", "shift"):
            raise ValueError("Unexpected destination")
        point = self.evaluate("""name => {
            const link = document.querySelector('nav a[href="#/'+ name +'"]');
            if (!link) return;
            const box = link.getBoundingClientRect(), x=box.left+box.width/2, y=box.top+box.height/2;
            return link.contains(document.elementFromPoint(x, y)) ? {x, y} : null;
        }""", screen)
        if not point:
            raise TimeoutError("Navigation link is not visible")
        for action in ("mousePressed", "mouseReleased"):
            self.send("Input.dispatchMouseEvent", type=action, **point, button="left", clickCount=1)
        self.wait("!!document.querySelector('.screen."+screen+"')", 5)

    def close(self):
        self.control.remove_listener("Target.receivedMessageFromTarget", self.receive)
        try:
            self.control.send("Target.disposeBrowserContext", {"browserContextId": self.context})
        finally:
            self.control.detach()
            self.pump.close()
