"""Check the presence and shape of a hardware decision. Humans judge evidence."""

import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Existing device and planning entry points, plus additions in integration directories.
WORDS = re.compile(
    r"(?:^|[/_\-.])(?:robots?|hardware|controller|drivers?|sdk|motion|arm|gripper|kinematics|collision|planning|calibration|metrology|readback|setups|workcell|moveit|servo|pair|yam|openyam|nexarm|xarm|lite6|piper|fr3|ur5e|ur10e|so101|aloha|ik|joints|correction)(?=[/_\-.]|$)",
    re.I,
)
CODE = {
    ".py",
    ".rs",
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".cpp",
    ".h",
    ".hpp",
    ".c",
    ".swift",
    ".xacro",
    ".urdf",
    ".xml",
    ".yaml",
    ".yml",
    ".toml",
}


def covered(p):
    name = Path(p).name
    if name.startswith("test_") or ".test." in name or "tests" in Path(p).parts or p.startswith((".github/", "tools/")):
        return False
    if name in {"needs.txt", "requirements.txt"}:
        return True
    if Path(p).suffix not in CODE:
        return False
    return (
        p.startswith(("drivers/", "adapters/", "ros2/", "trial/nexarm/", "app/rehearsal/", "hardware/"))
        or bool(WORDS.search(p))
        or name in {"eyes.py", "desk.py", "around.py", "trajectory.py"}
    )


def validate(records, exists):
    reviewed = set()
    for doc in records:
        for row in doc["decisions"]:
            if row["strategy"] not in ("reuse", "extend", "temporary custom"):
                raise ValueError("Choose reuse, extend, or temporary custom")
            for key in (
                "capability",
                "upstream",
                "revision",
                "compatibility",
                "license",
                "gap",
                "verification",
                "retireWhen",
            ):
                if (
                    not isinstance(row[key], str)
                    or len(row[key].strip()) < 6
                    or row[key].lower().startswith(("todo", "pending"))
                ):
                    raise ValueError("Supply a real decision for " + key)
            if not row["upstream"].startswith("https://"):
                raise ValueError("Link the primary source")
            for key in ("paths", "tests"):
                paths = row[key]
                if not isinstance(paths, list) or not paths:
                    raise ValueError("Missing " + key)
                for path in paths:
                    if Path(path).is_absolute() or ".." in Path(path).parts or not exists(path):
                        raise ValueError("Missing review file " + path)
            if set(row["tests"]) & set(row["paths"]):
                raise ValueError("Use a separate test file")
            reviewed.update(row["paths"])
    return reviewed


def check(base):
    paths = (
        subprocess.check_output(
            ["git", "diff", "--name-only", "--no-renames", "--diff-filter=ACMRT", "-z", base, "--"], cwd=ROOT
        )
        .decode()
        .strip("\0")
        .split("\0")
    )
    docs = [
        json.loads((ROOT / p).read_text()) for p in paths if p.startswith("hardware-reviews/") and p.endswith(".json")
    ]
    reviewed = validate(docs, lambda p: (ROOT / p).is_file())
    missing = sorted({p for p in paths if covered(p)} - reviewed)
    if missing:
        raise SystemExit(
            "Review the manufacturer SDK and maintained alternatives. Update hardware-reviews/*.json for "
            + ", ".join(missing)
        )
    print("Documented integration paths:", len(reviewed))


def self_test():
    assert all(
        covered(p)
        for p in (
            "next/station/yam.py",
            "trial/nexarm/arm.py",
            "drivers/new.py",
            "src/business/setups.ts",
            "hardware/tool.cpp",
            "next/station/unknown_sdk.py",
        )
    )
    assert not any(
        covered(p) for p in ("tests/test_arm.py", "notes.md", "src/money.ts", "operations/robot-jobs.test.mjs")
    )
    doc = {
        "strategy": "extend",
        "upstream": "https://example.org/driver",
        "paths": ["driver.py"],
        "tests": ["test_driver.py"],
        **dict.fromkeys(
            ("capability", "revision", "compatibility", "license", "gap", "verification", "retireWhen"),
            "example record",
        ),
    }
    assert validate([{"decisions": [doc]}], lambda _: True) == {"driver.py"}
    for bad in [
        {"gap": ""},
        {"tests": []},
        {"tests": ["driver.py"]},
        {"upstream": "unknown"},
        {"paths": ["../file.py"]},
    ]:
        try:
            validate([{"decisions": [{**doc, **bad}]}], lambda _: True)
        except ValueError:
            continue
        raise AssertionError(bad)


if __name__ == "__main__":
    if sys.argv[1] == "--self-test":
        self_test()
    else:
        check(sys.argv[1])
