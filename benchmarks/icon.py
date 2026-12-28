"""Optional packaged launcher test. Substitute only the system browser, never ask it for a profile."""
import contextlib
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit



def viewer(home, environ, *, python=False):
    """Install a per-process BROWSER handler. Never change an OS association."""
    shim = home / ("test-viewer.py" if python else "test-viewer")
    ticket = home / "test-entry"
    command = [sys.executable, "-I", "-B", str(shim)] if python else [str(shim)]
    if any(os.pathsep in value or "%" in value for value in command):
        raise ValueError("Choose simple temporary and Python paths for the test viewer")
    # Always return success, including on a write error, so the caller
    # cannot try another browser. A missing ticket fails the test below.
    if python:
        shim.write_text("import sys\nfrom pathlib import Path\ntry:\n"
                        "    Path(__file__).with_name('test-entry').write_bytes(sys.argv[1].encode('ascii'))\n"
                        "except Exception:\n    pass\n", encoding="utf-8")
    else:
        shim.write_text('#!/bin/sh\numask 077\nprintf "%s" "$1" > "$HOME/test-entry"\nexit 0\n', encoding="utf-8")
        shim.chmod(0o700)
    handler = shlex.join([*command, "%s"]) if python else str(shim)
    env = dict(environ, BROWSER=handler, PATH=str(home), DISPLAY="", TERM="")
    # Preflight the stdlib handler as used by Station, without invoking
    # webbrowser.open or its fallback list. This also catches path quoting.
    check = ("import sys, webbrowser\n"
             "viewer = webbrowser.get()\n"
             "if type(viewer) is not webbrowser.GenericBrowser or [viewer.name, *viewer.args] != sys.argv[1:]:\n"
             "    raise RuntimeError('Viewer unavailable')\n"
             "if not viewer.open('check'): raise RuntimeError('Cannot write test ticket')\n")
    subprocess.run([sys.executable, "-I", "-B", "-c", check, *command, "%s"],
                   env=env, check=True, timeout=15)
    if ticket.read_bytes() != b"check":
        raise RuntimeError("Viewer handoff unavailable")
    ticket.unlink()
    return shim, ticket, env


@contextlib.contextmanager
def entry(package, src, env, config, row, failures):
    import psutil
    from run import exited
    from station import files, server
    if sys.platform not in ("darwin", "linux", "win32") or not package:
        raise ValueError("The isolated icon fixture needs a packaged launcher")
    # Refuse to contact an existing server, even if it belongs to another test.
    with socket.socket() as probe:
        option = socket.SO_EXCLUSIVEADDRUSE if sys.platform == "win32" else socket.SO_REUSEADDR
        probe.setsockopt(socket.SOL_SOCKET, option, 1)
        probe.bind(("127.0.0.1", server.PORT))
        probe.listen()
    base = f"http://127.0.0.1:{server.PORT}"
    home = Path(env["HOME"])
    bench = config.parent.parent.resolve()
    if (not home.name.startswith("station-perf-") or not bench.name.startswith("station-test-")
            or bench != Path(env["FULLSHIFT_STATIONS"]).resolve().parent
            or ("FULLSHIFT_HOME" in env and bench != Path(env["FULLSHIFT_HOME"]).resolve().parent.parent)):
        raise RuntimeError("Use the disposable harness home")
    shim, ticket, env = viewer(home, env, python=sys.platform == "win32")

    def click():
        before = time.monotonic()
        subprocess.run([str(package)], cwd=src, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45, check=True)
        row.setdefault("handoff_ms", []).append((time.monotonic()-before)*1000)
        url = ticket.read_text(encoding="utf-8")
        ticket.unlink()
        if not url.startswith(base+"/open?k=") or urlsplit(url).netloc != urlsplit(base).netloc:
            raise RuntimeError("Did not receive the local operator entry")
        return url

    pid, since, start = None, time.time(), time.monotonic()
    try:
        try:
            first = [click()]
        finally:
            info = files.read_json(config) or {}
            if info.get("pid"):
                child = psutil.Process(info["pid"])
                if (child.create_time() >= since-1 and os.path.samefile(child.exe(), package)
                        and "--serve" in child.cmdline()):
                    pid = child
        if pid is None:
            raise RuntimeError("Expected a new packaged server from this test")
        if info["port"] != server.PORT or server.running() != base:
            raise RuntimeError("Wrong test server or port")
        def open_view():
            return first.pop() if first else click()
        yield child, base, start, open_view
    finally:
        if pid:
            before = time.monotonic()
            with contextlib.suppress(psutil.NoSuchProcess):
                pid.terminate()
                if not exited(pid, 6, failures, "packaged server", psutil.TimeoutExpired):
                    pid.kill()
                    pid.wait(timeout=5)
            row.setdefault("terminate_ms", []).append((time.monotonic()-before)*1000)
        shim.unlink(missing_ok=True)
        ticket.unlink(missing_ok=True)
