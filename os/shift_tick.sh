#!/bin/sh
# What the computer's own scheduler runs on Linux and Mac: nothing happens unless a finished run is waiting.
# A scheduler starts with a bare environment and in no particular folder, so everything here is a full path.
STATION="$1"; RUNS="$2"; PYTHON="$3"; HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$STATION" || exit 1
"$PYTHON" "$HERE/quiet_check.py" "$STATION" "$RUNS" > /dev/null 2>> "$STATION/tick.log"
case $? in
  0) ;;                                                                    # something is waiting: start the agent
  1) exit 0 ;;                                                             # nothing to do: stay quiet
  *) echo "$(date '+%Y-%m-%d %H:%M:%S') the quiet check itself failed; see above" >> "$STATION/tick.log"; exit 1 ;;   # never mistake a broken check for a quiet shift
esac
"$PYTHON" "$HERE/stand_in_agent.py" "$STATION" "$RUNS" "Check every finished attempt that has no answer yet." >> "$STATION/tick.log" 2>&1
