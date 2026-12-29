"""Private local operational events. Run evidence and office verdicts remain in run.json.

The controller's inference worker and the Station server can write independently.
No rollup, media, controller command, secret or grade lives in this database.
"""

import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from uuid import uuid4

from .files import Trouble, load, read_json
from .timing import digest


def scope(facts):
    """Never bind records to a replaceable pairing credential or editable display name."""
    job = facts.get("job") or {}
    managed = facts["name"] if re.fullmatch("FS-[A-F0-9]{12}", facts["name"]) else None
    return digest("records-1", facts.get("id"), managed, job.get("id") or facts["name"])


def current(station, body):
    facts = station.facts
    if not facts.get("job") or body.get("scope") != scope(facts):
        raise Trouble("The job has changed. Open Records again.")
    return facts


@contextmanager
def database(folder, *, write=False):
    path = folder / "operations.sqlite3"
    if path.is_symlink() or any(
        path.with_name(path.name + s).is_symlink() for s in ("-journal", "-wal", "-shm")
    ):
        raise Trouble("Keep the production record in this station folder.")
    if not path.exists():
        if not write:
            yield None
            return
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    db = None
    try:
        db = sqlite3.connect(str(path), timeout=0.35)
        db.execute("PRAGMA trusted_schema=OFF")
        if write:
            # Create the schema outside the data transaction. A rejected first entry
            # must leave a readable empty ledger rather than a file without a table.
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL,
                identity TEXT NOT NULL, at INTEGER NOT NULL, payload TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS history ON events(scope, kind, identity, id)")
            db.execute("BEGIN IMMEDIATE")
        else:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            if db.execute("PRAGMA page_count").fetchone()[0] == 0:
                yield None
                return
        yield db
        if write:
            db.commit()
    except sqlite3.Error as problem:
        raise Trouble(
            "Station could not read or save the production record. Check the local disk and try again."
        ) from problem
    finally:
        if db is not None:
            db.close()


def append(db, job, kind, identity, data):
    stamp = int(time.time() * 1000)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    result = db.execute(
        "INSERT INTO events(scope, kind, identity, at, payload) VALUES (?,?,?,?,?)",
        (job, kind, identity, stamp, payload),
    )
    return dict(data, id=identity, revision=result.lastrowid, recorded=stamp)


def entries(db, job, kind, *, identity=None, latest=False):
    if db is None:
        return []
    query = "SELECT id, identity, at, payload FROM events WHERE scope=? AND kind=?"
    args = [job, kind]
    if identity is not None:
        query += " AND identity=?"
        args.append(identity)
    if latest:
        query += " ORDER BY id DESC LIMIT 1"
    else:
        query += " ORDER BY id"
    return [
        dict(load(payload), id=key, revision=seq, recorded=stamp)
        for seq, key, stamp, payload in db.execute(query, args)
    ]


def latest(db, job, kind, identity=None):
    return next(iter(entries(db, job, kind, identity=identity, latest=True)), None)


def versions(db, job, kind):
    return {row["id"]: row for row in entries(db, job, kind)}


def usage(
    folder,
    signal,
    key,
    provider,
    estimate,
    infer,
    *,
    model,
    version,
    hardware,
    controller,
    ready=None,
    job=None,
):
    """Meter each dispatched request, including exceptions and responses discarded after a hold.

    Runs on the inference worker. A crash leaves a pending receipt with an unknown
    charge. The configured rate is an estimate even if every call succeeds.
    """
    job = job or scope(read_json(folder / "station.json", require_read=True))
    request = uuid4().hex
    values = dict(
        signal=signal,
        configuration=key,
        provider=provider,
        started=int(time.time() * 1000),
        durationMs=None,
        status="pending",
        microUsd=None,
        basis=None,
        model=model,
        version=version,
        hardware=hardware,
        controller=controller,
    )
    with database(folder, write=True) as db:
        append(db, job, "inference", request, values)
    start = time.perf_counter()
    try:
        if ready is not None and not ready():
            values.update(status="withheld")
            raise Trouble("The command, observation or authorization expired before dispatch.")
        result = infer()
        actual = result.micro_usd
        if actual is not None and (type(actual) is not int or not 0 <= actual <= 10**12):
            raise ValueError("Invalid inference amount.")
        values.update(
            status="returned",
            microUsd=actual if actual is not None else estimate,
            basis="actual" if actual is not None else "estimated" if estimate is not None else None,
        )
        return result
    except BaseException:
        if values["status"] != "withheld":
            values.update(status="error")
        raise
    finally:
        values.update(durationMs=round((time.perf_counter() - start) * 1000, 3))
        with database(folder, write=True) as db:
            append(db, job, "inference", request, values)
