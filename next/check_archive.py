"""Check a locally built release archive on its target OS, in a clean user
directory. Only run locally built artifacts or trusted reviewed downloads.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def check(artifact, revision):
    system = sys.platform
    name, program, unpack = {
        "linux": ("Linux.tar.gz", "Fullshift Station/Fullshift Station", ["tar", "-xzf"]),
        "darwin": ("Mac.zip", "Fullshift Station.app/Contents/MacOS/Fullshift Station", ["ditto", "-x", "-k"]),
        "win32": ("Windows.zip", "Fullshift Station/Fullshift Station.exe", ["tar", "-xf"]),
    }[system]
    if artifact.name != "Fullshift-Station-" + name or not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Wrong platform or missing source revision.")
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder) / "new user"
        home.mkdir()
        subprocess.run(
            [*unpack, str(artifact.resolve()), *(["."] if system == "darwin" else [])], cwd=folder, check=True
        )
        app = Path(folder) / program
        env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "MUJOCO_GL", "WINDIR", "COMSPEC")
        }
        env.update(
            HOME=str(home),
            USERPROFILE=str(home),
            LOCALAPPDATA=str(home),
            APPDATA=str(home),
            FULLSHIFT_DATA=str(home / "data"),
            OPENBLAS_NUM_THREADS="1",
            LP_NUM_THREADS="2",
        )
        if not app.is_file() or not os.access(app, os.X_OK):
            raise ValueError("The extracted app is missing or cannot start.")
        subprocess.run([str(app), "--check-build"], cwd=home, env=env, timeout=180, check=True)
    with artifact.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    report = dict(revision=revision, sha256=digest, extracted=True, started=True, dependencies=True)
    Path(str(artifact) + ".check.json").write_text(json.dumps(report) + "\n")


if __name__ == "__main__":
    with_sha = sys.argv[1]
    archives = [p for p in Path.cwd().glob("Fullshift-Station-*") if p.name.endswith((".zip", ".tar.gz"))]
    if len(archives) != 1:
        sys.exit("Check exactly one archive at a time.")
    check(archives[0], with_sha)
