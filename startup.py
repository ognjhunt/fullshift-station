"""Optional login startup for the current desktop user. No admin or robot permissions."""
import json
import os
import subprocess
import sys
from pathlib import Path


def _plist(settings):
    """Only the Mac login option needs a property list. Some Python builds cannot load the XML library."""
    try:
        from plistlib import dumps
    except ImportError:
        if sys.platform != "darwin":
            raise ValueError("This Python cannot load its property list library.") from None
        try:
            # Convert our own settings via stdin. Keep the job path and environment off the command line.
            return subprocess.run(["/usr/bin/plutil", "-convert", "xml1", "-o", "-", "--", "-"],
                                  input=json.dumps(settings).encode(), capture_output=True, timeout=5, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            raise ValueError("This Mac could not prepare the sign-in settings. Check the Python installation.") from None
    return dumps(settings)


def install(enable, home, platform=sys.platform):
    frozen = getattr(sys, "frozen", False)
    executable = Path(sys.executable).resolve()
    command = [str(executable)]
    if not frozen:
        command.append(str(Path(__file__).with_name("desktop.py").resolve()))
    command.append("--login")
    if platform == "darwin":
        path = home / "Library/LaunchAgents/io.fullshift.monitor.plist"
        if enable:
            content = _plist(dict(Label="io.fullshift.monitor", ProgramArguments=command, RunAtLoad=True))
    elif platform == "win32":
        import winreg
        if not frozen:
            command[0] = str(executable.with_name("pythonw.exe"))
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            if enable:
                winreg.SetValueEx(key, "Fullshift Monitor", 0, winreg.REG_SZ, subprocess.list2cmdline(command))
            else:
                try:
                    winreg.DeleteValue(key, "Fullshift Monitor")
                except FileNotFoundError:
                    pass
        return
    else:
        path = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "autostart/fullshift-monitor.desktop"
        if any(any(c in arg for c in '\n\r"$`\\') for arg in command):
            raise ValueError("Move the app to a simpler path to start at sign-in.")
        args = " ".join('"' + arg.replace("%", "%%") + '"' for arg in command)
        content = ("[Desktop Entry]\nType=Application\nName=Fullshift Monitor\nExec=" + args + "\n").encode()
    if enable:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    else:
        path.unlink(missing_ok=True)
    return path


def _path_for_a_service():
    """Where the agent's command line and ffmpeg are found. Folders with marks that a service file reads in its own way are left out."""
    return os.pathsep.join(folder for folder in os.environ.get("PATH", "").split(os.pathsep) if folder and not any(mark in folder for mark in '\n\r"$`%\\'))


def _own_agent():
    """The operator's own agent program (FULLSHIFT_AGENT, see oncall.py) as {name: value}, on one line, or {} when there is none."""
    try:
        said = json.loads(os.environ.get("FULLSHIFT_AGENT") or "null")
    except ValueError:
        raise ValueError('FULLSHIFT_AGENT must be the program and its words, like ["python3", "/path/agent.py"].') from None
    return {"FULLSHIFT_AGENT": json.dumps(said)} if said else {}


def keep(on, root, station, platform=sys.platform, home=None, run=subprocess.run):
    """Have this computer keep the watch by itself: from sign-in, again after a crash, and after a restart. For this user only.

    Returns what was done and what a person still has to do. No administrator rights are asked for or used.
    """
    home, name = Path(home or Path.home()), "fullshift-watch"
    python = Path(sys.executable)
    if getattr(sys, "frozen", False):
        raise ValueError("The desktop app keeps the watch while it is open. Switch on Resume when I sign in there.")
    command = [str(python), str(station), "watch"]
    if platform == "win32":
        if on and Path(root).resolve() != Path(station).resolve().parent:
            raise ValueError("On Windows this works only when Station keeps its records in its own folder, and FULLSHIFT_HOME points somewhere else. "
                             "Use the desktop app and switch on Resume when I sign in, or start the watch by hand: python fullshift watch")
    elif on and any(any(mark in part for mark in '\n\r"$`%\\') for part in [*command, str(root)]):
        raise ValueError("Move Station and its records to a folder with a simpler name first.")
    own = _own_agent() if on else {}
    also = (" What else is set only in this terminal, such as a key for the agent on call, does not reach the watch. Look in a few minutes "
            "whether the agent runs: ./fullshift doctor") if (Path(root) / "watch" / "agent.json").is_file() else ""
    if platform == "darwin":
        path = home / "Library/LaunchAgents" / f"io.fullshift.{name}.plist"
        if on:
            content = _plist(dict(Label=f"io.fullshift.{name}", ProgramArguments=command, RunAtLoad=True,
                                  KeepAlive=True, ThrottleInterval=30, StandardErrorPath=str(Path(root) / "watch" / "watch.log"),
                                  EnvironmentVariables={"FULLSHIFT_HOME": str(root), "PATH": os.environ.get("PATH", ""), **own}))
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            run(["launchctl", "unload", str(path)], capture_output=True, timeout=20)
            path.unlink()
        if not on:
            return "This Mac no longer keeps the watch by itself."
        path.write_bytes(content)
        done = run(["launchctl", "load", str(path)], capture_output=True, timeout=20).returncode == 0
        return ("The watch runs now and starts again by itself. " if done else f"Written to {path}. It starts at the next sign-in. ") + "This Mac has to be signed in and set never to sleep." + also
    if platform == "win32":
        import winreg
        pythonw = python.with_name("pythonw.exe")
        line = subprocess.list2cmdline([str(pythonw if pythonw.is_file() else python), str(station), "watch"])
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            if on:
                winreg.SetValueEx(key, "Fullshift Watch", 0, winreg.REG_SZ, line)
                return "The watch starts at the next sign-in. Start it now in a window of its own: python fullshift watch. This computer has to be signed in and set never to sleep." + (
                    " FULLSHIFT_AGENT is not passed on here: it reaches the watch only when it is kept for this user, in the environment variables of Windows."
                    if own else "") + also
            try:
                winreg.DeleteValue(key, "Fullshift Watch")
            except FileNotFoundError:
                pass
        return "This computer no longer keeps the watch by itself."
    path = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "systemd/user" / f"{name}.service"
    if not on:
        run(["systemctl", "--user", "disable", "--now", name], capture_output=True, timeout=20)
        path.unlink(missing_ok=True)
        return "This computer no longer keeps the watch by itself."
    path.parent.mkdir(parents=True, exist_ok=True)
    marks = str.maketrans({"\\": "\\\\", '"': '\\"', "%": "%%"})    # how a service file writes these three
    agent = "".join(f'Environment="{key}={value.translate(marks)}"\n' for key, value in own.items())
    path.write_text(f"[Unit]\nDescription=Fullshift Station watch\nStartLimitIntervalSec=0\n\n[Service]\nEnvironment=\"FULLSHIFT_HOME={root}\"\nEnvironment=\"PATH={_path_for_a_service()}\"\n{agent}"
                    f"ExecStart=\"{command[0]}\" \"{command[1]}\" watch\nRestart=always\nRestartSec=30\n\n[Install]\nWantedBy=default.target\n", encoding="utf-8")
    try:
        done = (run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=20).returncode == 0
                and run(["systemctl", "--user", "enable", "--now", name], capture_output=True, timeout=20).returncode == 0)
    except (OSError, subprocess.SubprocessError):
        done = False
    return ("The watch runs now and starts again by itself. " if done else f"Written to {path}, but this computer has no user services to start it. Start ./fullshift watch another way. ") + (
        "So that it also runs with nobody signed in, a person types once: loginctl enable-linger") + also
