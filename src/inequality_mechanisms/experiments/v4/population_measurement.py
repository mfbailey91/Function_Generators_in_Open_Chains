"""Optional stage timing scopes in the native population execution path."""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from typing import Any

StageObserver = Callable[[str, Mapping[str, Any]], AbstractContextManager[None]]


def measure_stage(
    observer: StageObserver | None, stage: str, **details: Any
) -> AbstractContextManager[None]:
    if observer is None:
        return nullcontext()
    return observer(stage, details)
