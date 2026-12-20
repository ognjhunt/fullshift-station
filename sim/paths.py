"""Where the harness keeps things. Each can be moved with an environment variable, so it runs on other machines too."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRIALS = Path(os.environ.get("FST_TRIALS") or "/private/tmp/claude-502/s/902162022576/scratchpad/trials")
STATION_REPO = os.environ.get("FST_STATION_REPO") or "/Users/nijelhunt_1/Desktop/NexArm/fullshift-station"   # what ships; cloned at its committed HEAD


def remove(folder):
    """Delete a folder even where some files in it are read-only, as git's own files are on Windows."""
    import shutil
    import stat

    def again(function, path, _):
        os.chmod(path, stat.S_IWRITE)
        function(path)

    shutil.rmtree(folder, onerror=again)
