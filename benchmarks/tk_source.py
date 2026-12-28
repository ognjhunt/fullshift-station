"""Run the actual GUI entry point, instrumented before it starts."""
import os, sys, runpy
from pathlib import Path
script = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(script.parent))
sys.argv[:] = [str(script)]
import tk_hook
runpy.run_path(str(script), run_name="__main__")
