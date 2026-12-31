"""Synthetic inspector for offline policy and controller tests only."""
from copy import deepcopy
import time

from station import field, production
from station.files import read_json, write_json
from .test_field import example, pick


def fixture(kind, now, views=("main",), tool="Grip-A"):
    record,sample = example("desk",now)
    if kind in ("desk","tray"):
        record,sample = example(kind,now)
    else:
        kit = field.specification(kind)
        record["requested"] = kind
        observed = record["observed"]
        observed.update(mode=kit["mode"], host="fixture OS", protection={k:k for k in kit["protection"]},
                        arms=[dict(id=k,side=k,model=kit["model"],tool=tool,bus=k,firmware="fixture",payload=1)
                              for k in kit["arms"]])
        observed["cameras"] = {k:dict(id=k,bus=k,external=True,source="usb:"+k,model="fixture",
                                     stream=dict(width=640,height=480,fps=30,color="rgb8")) for k in views}
        sample.update(arms=kit["arms"],cameras={k:k for k in views},
                      drives=[dict(id=k,side=k,healthy=True,powered=True,following=True,at=now) for k in kit["arms"]],
                      frames={k:dict(id=1,at=now,clock="station",clear=True) for k in views})
    sample["scene"] = "target-1"
    bind(record,sample,now)
    return record,sample


def bind(record,sample,now):
    key = sample["configuration"] = field.binding(record)
    for proof in record["tested"].values():
        proof.update(configuration=key,expires=now+90)


def commission(runner, revision="v2", asset="Workcell-A"):
    now = time.time()
    profile = runner.profile
    kind = field.profiles(profile["driver"],profile.get("armCount",1))[0]
    views = read_json(runner.folder/"station.json")["equipment"]["views"]
    record,sample = fixture(kind,now,views,runner.plan["tool"])
    record["observed"].update(job=runner.job,controller=revision,hardware=runner.setup,owner=asset,
                              rules=field.fingerprint(runner.plan))
    bind(record,sample,now)
    write_json(runner.folder/"installation.json",record)
    refresh(runner,sample)
    return sample


def describe(runner, program, options):
    (runner.folder/"installation.json").unlink(missing_ok=True)
    try:
        program.describe(runner,**options)
    except production.MeasurementRequired as missing:
        sample = commission(runner,missing.revision,options["asset"])
        return program.describe(runner,**options),sample
    raise AssertionError("Controller described without a measured revision")


def refresh(runner,sample,phase="ready",attempt=None):
    now = time.time()
    sample.update(at=now,robotAt=now)
    for drive in sample["drives"]:
        drive.update(at=now)
    for frame in sample["frames"].values():
        frame.update(at=now,id=frame["id"]+1)
    if phase == "completed" and (runner.folder/"cycle.pending").exists():
        start = read_json(runner.folder/"cycle.pending")["at"]
        events = [dict(event,at=start+(now-start)*(i+1)/7) for i,event in enumerate(pick())]
        sample["proof"] = dict(attempt=attempt,independent=True,agrees=True,stable=True,at=now,
                               grips={k:deepcopy(events) for k in sample["arms"]})
    write_json(runner.folder/"field-sample.json",sample)
