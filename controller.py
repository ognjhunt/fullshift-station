"""Read controller samples. Require continuous coverage before claiming downtime or event totals."""
import csv
import math
from bisect import bisect_right
from datetime import timedelta

from fleet import timestamp

LATE = timedelta(seconds=90)                                 # without a reading for this long nothing is known


class Controller:
    def __init__(self, path, now):
        self.times, self.samples = [], []
        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = csv.DictReader(file, strict=True)
            fields = ["at", "state", "down", "assisted"]
            if rows.fieldnames not in (fields, fields + ["network_down"]):
                raise ValueError("controller.csv needs at,state,down,assisted and optionally network_down.")
            self.network = "network_down" in rows.fieldnames
            for row in rows:
                at = timestamp(row["at"])
                state = row["state"]
                if (None in row or state not in ("running", "idle", "fault", "calibration")
                        or any(row[k] not in ("0", "1") for k in rows.fieldnames[2:])
                        or (row.get("network_down") == "1" and row["down"] != "1")
                        or at > now or (self.times and at < self.times[-1])):
                    raise ValueError(f"Check controller.csv line {rows.line_num}.")
                sample = (state, row["down"] == "1", row["assisted"] == "1", row.get("network_down") == "1")
                if self.times and at == self.times[-1]:
                    if self.samples[-1] != sample:
                        raise ValueError("Conflicting controller samples.")
                    continue
                self.times.append(at)
                self.samples.append(sample)
        self.state = (self.samples[-1][0] if self.times and now - self.times[-1] < LATE
                      else "unknown")

    def totals(self, start, end):
        """What the readings show between two moments, and how much they do not show. None when they show nothing of it.

        A stretch without a reading for 90 seconds or more is not known, all of it: the robot may have changed right after the
        last one. "unknown_s" is how long that was. Only when "whole" is true are these totals. Otherwise they are what was
        seen, so at least that much, and nothing that asks for a total may take them for one.
        """
        i = max(0, bisect_right(self.times, start) - 1)
        known = down_for = helped_for = offline_for = timedelta()
        faults = interventions = 0
        whole = True
        while i < len(self.times) and self.times[i] < end:
            at = self.times[i]
            until = min(end, self.times[i+1]) if i+1 < len(self.times) else end
            state, down, assisted, network = self.samples[i]
            if at >= start:
                if i and at - self.times[i-1] < LATE:
                    faults += int(state == "fault" and self.samples[i-1][0] != "fault")
                    interventions += int(assisted and not self.samples[i-1][2])
                elif state == "fault" or assisted:
                    whole = False                            # it may have begun before anybody looked
            if until - at < LATE:
                duration = until - max(start, at)
                known += duration
                down_for += duration * down
                helped_for += duration * assisted
                offline_for += duration * network
            i += 1
        unknown = end - start - known
        if unknown and not known:
            return None
        return dict(seconds=int(down_for.total_seconds()), fault=faults, intervention=interventions,
                    human_s=int(helped_for.total_seconds()), offline_s=int(offline_for.total_seconds()) if self.network else None,
                    unknown_s=math.ceil(unknown.total_seconds()), whole=whole and not unknown)
