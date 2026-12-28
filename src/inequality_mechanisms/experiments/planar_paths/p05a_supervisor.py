"""Independently enumerable, compare-and-append P05A execution history.

An adapter owns durable history outside the evidence checkout and package.
It must never initialize or return an empty history when its authoritative
store is unavailable. Production presently has no bound adapter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True, slots=True)
class SupervisorKey:
    """One stable admission slot and its exact source-bound contract."""

    admission_sha256: str
    contract_sha256: str


@dataclass(frozen=True, slots=True)
class SupervisorEvent:
    """One canonical reservation, measured settlement, or terminal binding."""

    kind: Literal[
        "reserve", "publication", "revalidate", "settle", "seal", "link", "finalize"
    ]
    record: bytes


SupervisorHistory = tuple[SupervisorEvent, ...]


class RunSupervisor(Protocol):
    """Trusted history keyed by a checkout-independent admitted run digest.

    Stores must retain immutable events, report them in durable order and
    provide atomic expected-history comparison. The first reservation must
    also atomically claim the stable admission slot for its contract. A
    conflicting contract or unmapped legacy history is unavailable, never
    verified empty. An unsuccessful append
    must never reserve permission to start work. A successful append must
    survive process death before the caller's next local checkpoint.
    """

    def history(self, key: SupervisorKey) -> SupervisorHistory | None:
        """Return a verified history, including verified empty, or unavailable."""
        ...

    def compare_and_append(
        self,
        key: SupervisorKey,
        expected: SupervisorHistory,
        event: SupervisorEvent,
    ) -> bool:
        """Append once if the complete authoritative history still equals expected."""
        ...
