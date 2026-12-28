# An ordinary macOS app bundle. Keep the original name, icon and bundle identity.
# Avoid extracting a separate copy of Python and Tcl/Tk on every process start.
from pathlib import Path

here = Path(SPECPATH)
made = Analysis([str(here / "desktop.py")], pathex=[str(here)], datas=[(str(here / "fullshift"), ".")],
                hiddenimports=["html", "zipfile", "hashlib"])
code = PYZ(made.pure)
program = EXE(code, made.scripts, exclude_binaries=True, name="Fullshift", console=False, upx=False)
folder = COLLECT(program, made.binaries, made.datas, name="Fullshift", upx=False)
app = BUNDLE(folder, name="Fullshift.app", bundle_identifier="Fullshift")
