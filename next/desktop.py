"""What the Fullshift Station app runs when it is opened.

It opens the page in the person's own browser and ends. The program behind the page runs by itself, and leaves when no page
is open and nothing is left to send.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from http.client import HTTPConnection
from pathlib import Path
from threading import Event, Thread

# A program from Fullshift's Office has the Office's address beside it. It belongs to one robot, and keeps everything in one place.
OFFICE = (Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent) / "office.json").is_file()
if OFFICE:
    HOME = Path.home() / ".local/share/fullshift-station"
    os.environ.setdefault("FULLSHIFT_APP_HOME", str(HOME / "app"))
    os.environ.setdefault("FULLSHIFT_STATIONS", str(HOME / "data"))

from station import place, server  # noqa: E402
from station.files import Trouble  # noqa: E402


def after(words, name):
    """The word that follows `name`: --port 8757."""
    return words[words.index(name) + 1] if name in words and words.index(name) + 1 < len(words) else None


def tell(text, log=None):
    """Say why nothing opened. The packaged app has no terminal to say it in. `log` keeps it, when that is not the older program's own."""
    (log or server.log)(text)
    if not getattr(sys, "frozen", False):
        return print(text, file=sys.stderr)
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "Fullshift Station", 0x40)
        elif sys.platform == "darwin":
            subprocess.run(["/usr/bin/osascript", "-e", "on run words", "-e", 'display dialog (item 1 of words) with title "Fullshift Station" '
                            'buttons {"OK"} default button 1', "-e", "end run", text], capture_output=True)
        else:                                              # which of them there is depends on the desktop
            ways = (["zenity", "--info", "--no-markup", "--width=420", "--title=Fullshift Station", "--text=" + text],
                    ["kdialog", "--title", "Fullshift Station", "--msgbox", text], ["notify-send", "Fullshift Station", text])
            subprocess.run(next(words for words in ways if shutil.which(words[0])), capture_output=True)
    except Exception:                                      # no window either: the log has it
        pass


def check():
    """Whether everything the app needs was packed into it. Used once after every build, with nothing of the person's."""
    with tempfile.TemporaryDirectory() as temp:
        os.environ.update(FULLSHIFT_APP_HOME=str(Path(temp) / "app"), FULLSHIFT_STATIONS=str(Path(temp) / "stations"))
        up, there = Event(), {}

        def ready(app, base):
            there.update(app=app, port=int(base.rsplit(":", 1)[1]))
            up.set()
        thread = Thread(target=server.serve, kwargs={"home": place.make("Check"), "port": 0, "ready": ready}, daemon=True)
        thread.start()
        assert up.wait(30), "Station did not start."

        def get(path):
            line = HTTPConnection("127.0.0.1", there["port"], timeout=20)
            line.request("GET", path, headers={"X-Station": server.word(there["app"].key, "page", there["app"].run, there["port"])})
            answer = line.getresponse()
            body = answer.read()
            line.close()
            assert answer.status == 200 and body, f"{path} answered {answer.status} with {len(body)} bytes"
            return body
        web = place.ROOT / "web"
        files = [one.relative_to(web).as_posix() for one in web.rglob("*") if one.is_file()]
        assert len(files) > 20, f"Only {len(files)} files of the page are here."
        for name in ["", *files, "fonts/schibsted-grotesk-latin-wght-normal.woff2"]:
            get("/" + name)
        state = json.loads(get("/api/state"))
        broken = [name for name, piece in state.items() if isinstance(piece, dict) and piece.get("trouble")]
        assert state["station"]["name"] == "Check" and not broken, f"These parts do not work: {broken}"
        # Exercise the packaged SQLite driver, Records API and ZIP writer in the disposable check folder.
        from station import api, jobs, portable
        station = there["app"].station
        jobs.save(station, {"words":"Sort the red piece"})
        report = api.call("records.read", station, {})
        scope = report["scope"]
        api.call("records.shift", station, dict(scope=scope, kind="test", start=1000, end=3601000))
        with portable.bundle(station, dict(scope=scope, mode="records")) as (record, length):
            assert length > 0 and record.read(2) == b"PK", "The production record did not export."
        there["app"].server.shutdown()
        thread.join(10)
    print(f"Everything is in the app: {len(files)} files of the page, and Station starts.")


def main(words):
    try:
        if "--check-build" in words:
            check()
        elif "--serve" in words:                           # the program behind the page
            port = after(words, "--port")
            server.serve(port=int(port) if port else None, office=OFFICE, ready=lambda app, base: print(server.address(base), flush=True) if "--say" in words else None)
        else:
            server.launch()
    except Trouble as trouble:
        tell(str(trouble))
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
