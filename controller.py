"""Read controller samples. Require continuous coverage before claiming downtime or event totals."""
import csv
from bisect import bisect_right

from fleet import timestamp


class Controller:
    def __init__(self, path, now):
        self.times, self.samples = [], []
        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = csv.DictReader(file, strict=True)
            if rows.fieldnames != ["at", "state", "down", "assisted"]:
                raise ValueError("controller.csv needs at,state,down,assisted.")
            for row in rows:
                at = timestamp(row["at"])
                state = row["state"]
                if (None in row or state not in ("running", "idle", "fault", "calibration")
                        or any(row[k] not in ("0", "1") for k in ("down", "assisted"))
                        or at > now or (self.times and at < self.times[-1])):
                    raise ValueError(f"Check controller.csv line {rows.line_num}.")
                sample = (state, row["down"] == "1", row["assisted"] == "1")
                if self.times and at == self.times[-1]:
                    if self.samples[-1] != sample:
                        raise ValueError("Conflicting controller samples.")
                    continue
                self.times.append(at)
                self.samples.append(sample)
        self.state = (self.samples[-1][0] if self.times and (now-self.times[-1]).total_seconds() < 90
                      else "unknown")

    def totals(self, start, end):
        i = bisect_right(self.times, start) - 1
        if i < 0:
            return None
        seconds = faults = interventions = 0
        while i < len(self.times) and self.times[i] < end:
            at = self.times[i]
            until = min(end, self.times[i+1]) if i+1 < len(self.times) else end
            if (until-at).total_seconds() >= 90:
                return None
            state, down, assisted = self.samples[i]
            if down:
                seconds += (until-max(start, at)).total_seconds()
            if at >= start:
                if (state == "fault" or assisted) and (not i or (at-self.times[i-1]).total_seconds() >= 90):
                    return None
                faults += int(state == "fault" and self.samples[i-1][0] != "fault")
                interventions += int(assisted and not self.samples[i-1][2])
            i += 1
        return dict(seconds=int(seconds), fault=faults, intervention=interventions)
