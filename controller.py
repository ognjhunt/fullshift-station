"""Read controller samples. Require continuous coverage before claiming downtime or event totals."""
import csv
from bisect import bisect_right

from fleet import timestamp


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
        self.state = (self.samples[-1][0] if self.times and (now-self.times[-1]).total_seconds() < 90
                      else "unknown")

    def totals(self, start, end):
        i = bisect_right(self.times, start) - 1
        if i < 0:
            return None
        seconds = faults = interventions = human = offline = 0
        while i < len(self.times) and self.times[i] < end:
            at = self.times[i]
            until = min(end, self.times[i+1]) if i+1 < len(self.times) else end
            if (until-at).total_seconds() >= 90:
                return None
            state, down, assisted, network = self.samples[i]
            duration = (until-max(start, at)).total_seconds()
            if down:
                seconds += duration
            if assisted:
                human += duration
            if network:
                offline += duration
            if at >= start:
                if (state == "fault" or assisted) and (not i or (at-self.times[i-1]).total_seconds() >= 90):
                    return None
                faults += int(state == "fault" and self.samples[i-1][0] != "fault")
                interventions += int(assisted and not self.samples[i-1][2])
            i += 1
        return dict(seconds=int(seconds), fault=faults, intervention=interventions,
                    human_s=int(human), offline_s=int(offline) if self.network else None)
