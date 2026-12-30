"""Let this computer open Fullshift by itself after somebody signs in, so that a robot computer has its page back after a power cut.

For the current user only, without administrator rights. The computer itself has to come back too: it must switch on when the power
returns and sign in by itself. Those are settings of the computer, and README.md names them. Opening Fullshift moves no arm.
"""

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from .files import Trouble, hold, let_go, write_bytes

NAME = "io.fullshift.station"
WINDOWS = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command():
    """The app that runs now, as the computer has to start it."""
    if os.environ.get("FULLSHIFT_WINDOW"):  # the program of the window around this one, which starts this one
        return [os.environ["FULLSHIFT_WINDOW"]]
    if getattr(sys, "frozen", False):
        return [sys.executable, "--serve", "--open"]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "app.py"), "--serve", "--open"]


def _file(platform):
    if platform == "darwin":
        return Path.home() / "Library/LaunchAgents" / f"{NAME}.plist"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / f"{NAME}.desktop"


def on(platform=sys.platform):
    if platform != "win32":
        return _file(platform).is_file()
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS) as key:
            return bool(winreg.QueryValueEx(key, NAME)[0])
    except OSError:
        return False


def turn(wanted, platform=sys.platform, words=None):
    """Switch it on or off. A Trouble says what a person has to do first."""
    words = words or command()
    if platform == "win32":
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, WINDOWS) as key:
            if wanted:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(words))
            elif on(platform):
                winreg.DeleteValue(key, NAME)
        return
    path = _file(platform)
    if not wanted:
        path.unlink(missing_ok=True)
    elif platform == "darwin":
        if "/AppTranslocation/" in words[0] or words[0].startswith("/Volumes/"):  # a Mac runs a fresh download from a place that is gone tomorrow
            raise Trouble("First drag Fullshift Station into the folder Applications and open it there. Then switch this on.")
        write_bytes(path, plistlib.dumps(dict(Label=NAME, ProgramArguments=words, RunAtLoad=True, ProcessType="Interactive",
                                              AssociatedBundleIdentifiers=[NAME], ExitTimeOut=60)))
    else:
        write_bytes(path, entry(words).encode())


def settle(folder):
    """A Linux app that was only unpacked lies in Downloads, where somebody tidies it away. So it is copied into `folder` once, and again
    when a newer one is opened. Gives the program that lies there, or None when that is the one that runs."""
    here, there = Path(sys.executable).resolve(), folder / Path(sys.executable).name
    if here == there.resolve():
        return None
    mark = lambda path: path.is_file() and (path.stat().st_size, int(path.stat().st_mtime))
    fresh, old = folder.with_name(folder.name + ".new"), folder.with_name(folder.name + ".old")
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    only = hold(folder.with_name("." + folder.name + ".lock"), 120)  # copying takes some seconds, and somebody clicks again meanwhile
    try:
        if mark(here) != mark(there):
            shutil.rmtree(fresh, ignore_errors=True)
            shutil.copytree(here.parent, fresh, symlinks=True)
            shutil.rmtree(old, ignore_errors=True)
            if folder.exists():
                folder.rename(old)
            fresh.rename(folder)
            shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(fresh, ignore_errors=True)
        if old.exists() and not folder.exists():
            old.rename(folder)
        let_go(only)
    return there


def menu():
    """Among the programs of a Linux desktop, where nobody else puts an app that was only unpacked."""
    root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    path, text = root / "applications" / f"{NAME}.desktop", entry(command()[:1], Path(__file__).resolve().parent.parent / "web/mark.svg")
    if not path.is_file() or path.read_text() != text:
        write_bytes(path, text.encode())


def entry(words, icon=""):
    """What a Linux desktop needs to show or to start a program."""
    if any(mark in word for word in words for mark in '\n\r"$`\\'):
        raise Trouble("Move Fullshift Station to a folder with a simpler name first.")
    line = " ".join('"' + word.replace("%", "%%") + '"' for word in words)
    return f"[Desktop Entry]\nType=Application\nName=Fullshift Station\nExec={line}\nTerminal=false\n" + (f"Icon={icon}\n" if icon else "")
