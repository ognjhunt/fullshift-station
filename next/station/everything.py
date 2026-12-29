"""Every module that offers something to the page. Importing this loads them all."""
from . import cameras, checkin, enrollment, fullshift, jobs, runs, server, production, performance

__all__ = ["cameras", "checkin", "enrollment", "fullshift", "jobs", "runs", "server", "production", "performance"]
