"""Every module that offers something to the page. Importing this loads them all."""
from . import cameras, checkin, enrollment, fullshift, jobs, runs, server

__all__ = ["cameras", "checkin", "enrollment", "fullshift", "jobs", "runs", "server"]
