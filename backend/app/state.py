"""Process-wide singletons (one backend process = one copy of the models)."""
from __future__ import annotations

from .services.db_writer import DbWriter
from .services.models import registry
from .services.runs import RunManager

writer = DbWriter()
runs = RunManager(registry, writer)
models = registry
