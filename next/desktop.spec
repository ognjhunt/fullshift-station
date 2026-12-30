# Only the older program that watches work through cameras, for benchmarks/build.py. The app that people open is app.spec.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

here = Path(SPECPATH)
sys.path.insert(0, str(here))
made = Analysis([str(here / "desktop.py")], pathex=[str(here)], datas=[(str(here / "web"), "web"), (str(here / "assets"), "assets"), (str(here / "station" / "*.json"), "station")],
                hiddenimports=collect_submodules("station"), excludes=["tkinter", "numpy", "cv2", "PIL", "setuptools", "pip"])
code = PYZ(made.pure)
look = dict(name="Fullshift", console=False, upx=False)
if sys.platform == "darwin":                       # an app that unpacks itself first takes seconds to open; a folder does not
    program = EXE(code, made.scripts, exclude_binaries=True, **look)
    from mac_bundle import runtime_libraries
    with runtime_libraries(made.binaries, workpath) as binaries:
        folder = COLLECT(program, binaries, made.datas, name="Fullshift", upx=False)
        app = BUNDLE(folder, name="Fullshift.app", icon=str(here / "assets" / "Fullshift.icns"), bundle_identifier="io.fullshift.station",
                     info_plist={"LSUIElement": True, "NSHighResolutionCapable": True})
else:                                              # one file to keep and to throw away
    program = EXE(code, made.scripts, made.binaries, made.datas, icon=str(here / "assets" / "Fullshift.ico"), **look)
