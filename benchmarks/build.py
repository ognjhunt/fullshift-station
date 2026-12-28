"""Build exactly one trusted revision in disposable storage. Never installs, signs for distribution or publishes."""
import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

from run import HERE, MIB, describe, isolate, revision, room


def options(src, edition, layout, probe):
    if edition == "managed":
        if layout != "release" or probe:
            raise ValueError("The managed launcher uses its shipped spec without hooks")
        return src/"next", ["desktop.spec"]
    if sys.platform == "darwin" and layout == "release" and (src/"standalone-mac.spec").exists():
        if not probe:
            return src, ["standalone-mac.spec"]
        # Use the same layout, hidden imports and runtime libraries as the release.
        # Only the disposable source export ever contains this injected hook.
        instrumented = src/"test-only.spec"
        with instrumented.open("x", encoding="utf-8") as spec:
            spec.write("from functools import partial\n")
            spec.write(f"Analysis = partial(Analysis, runtime_hooks=[{str(HERE/'tk_hook.py')!r}])\n")
            spec.write((src/"standalone-mac.spec").read_text(encoding="utf-8"))
        return src, [instrumented.name]
    flags = ["--onedir" if layout == "folder" else "--onefile", "--windowed", "--name", "Fullshift",
             "--hidden-import", "html", "--hidden-import", "zipfile", "--hidden-import", "hashlib",
             "--add-data", "fullshift:."]
    if probe:
        flags.extend(["--runtime-hook", str(HERE/"tk_hook.py")])
    return src, [*flags, "desktop.py"]


def executable(dist, folder, system=sys.platform):
    if system == "darwin":
        return dist/"Fullshift.app"/"Contents"/"MacOS"/"Fullshift"
    location = dist/"Fullshift" if folder else dist
    return location/("Fullshift.exe" if system == "win32" else "Fullshift")


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(MIB), b""):
            value.update(block)
    return value.hexdigest()


def contents(launcher, layout):
    """Include web assets, libraries and link targets, not only the bootloader."""
    bundle = launcher.parents[2] if sys.platform == "darwin" else launcher.parent if layout == "folder" else launcher
    if not bundle.is_dir():
        return dict(files=1, installed_bytes=bundle.stat().st_size, content_sha256=digest(bundle))
    entries, count, size = [], 0, 0
    for path in bundle.rglob("*"):
        name = path.relative_to(bundle).as_posix()
        if path.is_symlink():
            entries.append((name, "link", os.readlink(path)))
        elif path.is_file():
            count += 1
            size += path.stat().st_size
            entries.append((name, "file", digest(path)))
    fingerprint = hashlib.sha256(json.dumps(sorted(entries), separators=(",", ":")).encode()).hexdigest()
    return dict(files=count, installed_bytes=size, content_sha256=fingerprint)


def check_install(record, run, launcher, home, archive):
    """Reopen only this build's download in a new folder outside the source export."""
    folder = home/"Installed Station"
    folder.mkdir()
    if sys.platform == "darwin":
        run("install", ["/usr/bin/ditto", "-x", "-k", str(archive), str(folder)], home)
    elif sys.platform.startswith("linux"):
        run("install", ["tar", "-xzf", str(archive), "-C", str(folder)], home)
    elif sys.platform == "win32":
        # The Windows download is already the application. Time a local file copy.
        start = time.monotonic()
        shutil.copy2(launcher, folder/launcher.name)
        record["install_seconds"] = time.monotonic()-start
    else:
        return
    installed = executable(folder, False, sys.platform)
    if (not installed.is_file() or installed.is_symlink() or folder not in installed.resolve().parents
            or not os.access(installed, os.X_OK)
            or contents(installed, "release")["content_sha256"] != record["content_sha256"]):
        raise ValueError("Installed application differs from the tested build")
    if sys.platform == "darwin":
        run("installed_verify", ["/usr/bin/codesign", "--verify", "--deep", "--strict",
                                 str(installed.parents[2])], folder)
    run("installed_check", [str(installed), "--check-build"], folder)


def build(args):
    if not args.revision:
        raise ValueError("Build a trusted commit in a disposable source export")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    log = out/"build.log"
    record = dict(host=describe(), edition=args.edition, layout=args.layout, instrumented=args.tk_probe,
                  pyinstaller=version("pyinstaller"), interpreter=platform.python_version())
    def run(name, command, cwd):
        start = time.monotonic()
        with log.open("a", encoding="utf-8") as f:
            print(name, *command, file=f, flush=True)
            process = subprocess.run(command, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, timeout=600)
        record[name+"_seconds"] = time.monotonic()-start
        process.check_returncode()

    room(tempfile.gettempdir(), 650*MIB)
    room(out, 300*MIB)
    with tempfile.TemporaryDirectory(prefix="station-build-") as folder:
        home = Path(folder).resolve()
        with revision(args.revision, home) as (src, sha, dirty):
            if dirty:
                raise ValueError("Build a trusted commit")
            record["commit"] = sha
            isolate(home)
            os.environ["PYINSTALLER_CONFIG_DIR"] = str(home/"cache")
            directory, flags = options(src, args.edition, args.layout, args.tk_probe)
            run("build", [sys.executable, "-B", "-m", "PyInstaller", "--noconfirm", "--distpath", str(out),
                          "--workpath", str(home/"work"), *flags], directory)
            exe = executable(out, args.layout == "folder")
            run("check", [str(exe), "--check-build"], directory)
            archive = None
            if sys.platform == "darwin":
                bundle = out/"Fullshift.app"
                run("verify", ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)], directory)
                archive = home/"test.zip"
                run("compress", ["/usr/bin/ditto", "-c", "-k", "--keepParent", str(bundle), str(archive)], directory)
                record["download_bytes"] = archive.stat().st_size
            else:
                bundle = exe.parent if args.layout == "folder" else exe
                if sys.platform == "win32" and bundle == exe:
                    record["download_bytes"] = exe.stat().st_size
                if sys.platform.startswith("linux"):
                    archive = home/"test.tar.gz"
                    run("compress", ["tar", "-czf", str(archive), "-C", str(out), bundle.name], directory)
                    record["download_bytes"] = archive.stat().st_size
            record.update(**contents(exe, args.layout), executable=exe.relative_to(out).as_posix(), sha256=digest(exe))
            if args.layout == "release":
                check_install(record, run, exe, home, archive)
            # PyInstaller also creates an intermediate non-bundle copy on macOS.
            if sys.platform == "darwin":
                intermediate = out/"Fullshift"
                if intermediate.is_symlink() or intermediate.is_file():
                    intermediate.unlink()
                elif intermediate.is_dir():
                    shutil.rmtree(intermediate)
    (out/"benchmark-build.json").write_text(json.dumps(record, indent=1)+"\n", encoding="utf-8")
    print(exe)
    return exe


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=("managed", "standalone"))
    parser.add_argument("--revision", default="HEAD", help="Trusted local git revision")
    parser.add_argument("--output", type=Path, required=True, help="New folder outside the source tree")
    parser.add_argument("--layout", choices=("release", "folder", "file"), default="release")
    parser.add_argument("--tk-probe", action="store_true", help="Standalone test-only build with button instrumentation")
    build(parser.parse_args())
