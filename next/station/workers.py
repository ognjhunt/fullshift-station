"""Run a camera calculation in a separate process in source and packaged builds."""
import os
from pathlib import Path
import sys


def command(module, python=None):
    external = python or os.environ.get("FULLSHIFT_HARDWARE_PYTHON")
    if not external and getattr(sys, "fullshift_workers", False):
        return [sys.executable, "--worker", module]
    return [external or sys.executable, "-I", "-B", str(Path(__file__).with_name(module + ".py"))]
