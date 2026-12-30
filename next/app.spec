# The Fullshift app, for the kind of computer that this runs on:
#   python -m pip install --no-deps -r needs.txt
#   python -m PyInstaller --noconfirm app.spec
# FULLSHIFT_OWN names a folder with more robots (`own_robots.py`, what it imports, a `needs.txt` of its own, and other files that lie
# beside it in the app too), for Fullshift's own build. `office.json` beside this file holds the address of Fullshift's Office, for the computers of a site.
#
# It is a folder and not one file: one file would unpack 400 MB at every start, and leave them there after every power cut.
import os
import sys
from contextlib import nullcontext
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

NAME = "Fullshift Station"
here = Path(SPECPATH)
own = Path(os.environ["FULLSHIFT_OWN"]).resolve() if os.environ.get("FULLSHIFT_OWN") else None
sys.path[:0] = paths = [str(here), *([str(own)] if own else [])]
from mac_bundle import runtime_libraries

# What everything that is packed says about itself, with its licence.
needs = [place / "needs.txt" for place in (here, own) if place and (place / "needs.txt").is_file()]
parts = [line.split("==")[0] for one in needs for line in one.read_text().splitlines() if "==" in line and (";" not in line or f'"{sys.platform}"' in line)]

beside = [path for path in own.rglob("*") if path.is_file() and path.suffix != ".py" and path.name != "needs.txt"] if own else []
files = [*((str(path), str(path.parent.relative_to(own))) for path in beside), (str(here / "web"), "web"), (str(here / "assets"), "assets"), (str(here / "station" / "*.json"), "station"), *([(str(here / "office.json"), ".")] if (here / "office.json").is_file() else []),
         *collect_data_files("i2rt", includes=[f"robot_models/{part}/**" for part in ("station", "arm/yam", "gripper")]),
         *(file for part in parts for file in copy_metadata(part))]
names = ["desktop", *collect_submodules("station"), *(sorted(one.stem for one in own.glob("*.py")) if own else [])]
# MuJoCo draws through this library on Windows, and finds it only by its folder.
drawing = collect_dynamic_libs("glfw") if sys.platform == "win32" else []
made = Analysis([str(here / "app.py")], pathex=paths, binaries=drawing, datas=files, hiddenimports=names, excludes=["tkinter", "setuptools", "pip", "matplotlib", "scipy"])
picture = {"darwin": "Fullshift.icns", "win32": "Fullshift.ico"}.get(sys.platform)
picture = picture and str(here / "assets" / picture)
program = EXE(PYZ(made.pure), made.scripts, exclude_binaries=True, name=NAME, console=False, upx=False, icon=picture)
with runtime_libraries(made.binaries, workpath) if sys.platform == "darwin" else nullcontext(made.binaries) as binaries:
    folder = COLLECT(program, binaries, made.datas, name=NAME, upx=False)
    if sys.platform == "darwin":
        app = BUNDLE(folder, name=f"{NAME}.app", icon=picture, bundle_identifier="io.fullshift.station",
                     info_plist={"LSUIElement": True, "NSHighResolutionCapable": True, "LSMinimumSystemVersion": "13.0",
                                 "NSCameraUsageDescription": "The robot's cameras show the AI and you what the arm does.",
                                 "NSLocalNetworkUsageDescription": "For robot cameras that are on your network."})
