"""Job-type -> handler registry, split out from runner.py so pipelines.py can
import `register` without runner.py having to import pipelines.py back."""

from collections.abc import Callable

from app.models import JobType

_REGISTRY: dict[JobType, Callable] = {}


def register(job_type: JobType):
    def decorator(fn: Callable) -> Callable:
        _REGISTRY[job_type] = fn
        return fn

    return decorator


def get_handler(job_type: JobType) -> Callable:
    return _REGISTRY[job_type]
