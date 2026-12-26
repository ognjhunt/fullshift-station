"""What the page can call, what it always knows, and what runs by itself."""
import errno
import os

from .files import Trouble

CALLS = {}
PIECES = {}
BACKGROUND = []
running = None                                     # the server's App while one runs in this program


def offer(name, needs_station=True):
    """Make a function callable as POST /api/<name>. It gets (station, body) and returns a dict, or raises Trouble."""
    def keep(function):
        CALLS[name] = (function, needs_station)
        return function
    return keep


def part_of_state(name):
    """Add `state[name] = function(station)` to what the page always knows. Quick, and reading only."""
    def keep(function):
        PIECES[name] = function
        return function
    return keep


def every(seconds):
    """Run function(station) again and again while the program is open, `seconds` apart. An error is logged, never fatal."""
    def keep(function):
        BACKGROUND.append((seconds, function))
        return function
    return keep


def call(name, station, body=None):
    if os.environ.get("FULLSHIFT_MANAGED_JOB") and name in ("station.name", "station.make", "station.open", "job.choose", "job.save"):
        raise Trouble("This station belongs to one job. Open a different job from Fullshift.")
    if name not in CALLS:
        raise Trouble("This version of Station cannot do that. Close the page and open Station again.")
    function, needs_station = CALLS[name]
    if needs_station and station is None:
        raise Trouble("Open or make a station first.")
    if body is not None and not isinstance(body, dict):
        raise Trouble("Expected one JSON object.")
    try:
        return function(station, body or {}) or {}
    except OSError as problem:
        if problem.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", None)):
            raise Trouble("This computer's disk is full. Make some room, and Station goes on by itself.") from None
        raise
