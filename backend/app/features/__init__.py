"""Auto-discovered feature packages: app/features/<name>/ registers handlers, jobs and a router."""

import importlib
import pkgutil
import sys
from collections.abc import Callable

from fastapi import FastAPI

_STARTUP: list[Callable] = []


def feature_names() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if m.ispkg)


def load_features() -> None:
    for name in feature_names():
        importlib.import_module(f"{__name__}.{name}")


def include_routers(app: FastAPI) -> None:
    """Mounts `router` from app/features/<name>/router.py when the package imported it."""
    for name in feature_names():
        module = sys.modules.get(f"{__name__}.{name}.router")
        if module is not None and hasattr(module, "router"):
            app.include_router(module.router)


def on_startup(fn: Callable) -> Callable:
    """Async fns run as background tasks (cancelled on shutdown); sync fns are called once."""
    _STARTUP.append(fn)
    return fn


def startup_hooks() -> list[Callable]:
    return list(_STARTUP)
