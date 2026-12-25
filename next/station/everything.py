"""Every module that offers something to the page. Importing this loads them all."""
from . import cameras, fullshift, jobs, runs, server

__all__ = ["cameras", "fullshift", "jobs", "runs", "server"]
