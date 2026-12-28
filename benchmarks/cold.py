"""One first open in a fresh Python interpreter. OS caches are never reset."""
import json
import os
import sys
import time
from pathlib import Path


def main():
    src, station = (Path(p) for p in sys.argv[1:3])
    if Path(os.environ["FULLSHIFT_STATIONS"]).resolve() not in station.resolve().parents:
        raise ValueError("Only a benchmark station can be opened")
    sys.path[:0] = [str(src / "next"), str(src)]
    from station import api, everything, server
    assert everything

    def open_once():
        began, cpu = time.perf_counter(), time.process_time()
        app = api.running = server.App(station)
        ready = time.perf_counter()
        first = app.state()
        visible = time.perf_counter()
        result = dict(open_ms=(ready-began)*1000, state_ms=(visible-ready)*1000,
                      usable_ms=(visible-began)*1000, cpu_ms=(time.process_time()-cpu)*1000)
        if first.get("trouble") or sum(first["today"].values()) != int(sys.argv[3]):
            raise ValueError("Incomplete history on first open")
        return result

    if len(sys.argv) > 4:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from workloads import profile
        print(json.dumps(profile(open_once)))
    else:
        print(json.dumps(open_once()))


if __name__ == "__main__":
    main()
