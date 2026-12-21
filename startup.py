"""Optional login startup for the current desktop user. No admin or robot permissions."""
import os
import plistlib
import subprocess
import sys
from pathlib import Path



def install(enable, home, platform=sys.platform):
    frozen = getattr(sys, "frozen", False)
    executable = Path(sys.executable).resolve()
    command = [str(executable)]
    if not frozen:
        command.append(str(Path(__file__).with_name("desktop.py").resolve()))
    command.append("--login")
    if platform == "darwin":
        path = home / "Library/LaunchAgents/io.fullshift.monitor.plist"
        content = plistlib.dumps(dict(Label="io.fullshift.monitor", ProgramArguments=command, RunAtLoad=True))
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
