"""Build-time only. Keep exported runtime symbols and PyInstaller's normal Mach-O signing."""
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


def _exports(path):
    return sorted(subprocess.check_output(["/usr/bin/nm", "-gjU", str(path)], timeout=30).splitlines())


@contextmanager
def runtime_libraries(entries, work):
    """Drop local symbols in private copies only. Leave frameworks and extension modules alone."""
    with TemporaryDirectory(dir=work) as scratch:
        binaries = list(entries)
        for i, (name, source, kind) in enumerate(binaries):
            if kind != "BINARY" or not name.startswith(("libpython", "libtcl")) or not name.endswith(".dylib"):
                continue
            original = Path(source)
            copy = Path(scratch) / str(i) / original.name
            try:
                copy.parent.mkdir()
                subprocess.run(["/usr/bin/strip", "-x", "-o", str(copy), str(original)], check=True, timeout=30)
                if 0 < copy.stat().st_size < original.stat().st_size:
                    exports = _exports(original)
                    if exports and exports == _exports(copy):
                        binaries[i] = name, str(copy), kind
            except (OSError, subprocess.SubprocessError):
                # Some toolchains cannot strip the supplied interpreter. Package it unchanged.
                continue
        yield binaries
