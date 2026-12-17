"""A durable SQLite supervisor for isolated software fixtures only."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal, cast

from inequality_mechanisms.experiments.planar_paths.p05a_supervisor import (
    SupervisorEvent,
    SupervisorHistory,
)

LiteralEvent = Literal["reserve", "settle", "seal", "link", "finalize"]


class FixtureSupervisor:
    """Initialize explicitly, then never recreate a missing supervisor store."""

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

    @classmethod
    def create(cls, path: Path) -> FixtureSupervisor:
        instance = cls(path)
        fd = os.open(instance.path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with closing(instance._connection()) as db, db:
            db.execute(
                "CREATE TABLE history (run TEXT NOT NULL, ordinal INTEGER NOT NULL, "
                "kind TEXT NOT NULL, record BLOB NOT NULL, PRIMARY KEY (run, ordinal))"
            )
        return instance

    def _connection(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)
        db.execute("PRAGMA synchronous = FULL")
        return db

    @staticmethod
    def _history(db: sqlite3.Connection, run_identity: str) -> SupervisorHistory:
        rows = db.execute(
            "SELECT ordinal, kind, record FROM history WHERE run=? ORDER BY ordinal",
            (run_identity,),
        )
        history = []
        for expected, (ordinal, kind, record) in enumerate(rows, start=1):
            if ordinal != expected or kind not in {
                "reserve",
                "settle",
                "seal",
                "link",
                "finalize",
            }:
                raise sqlite3.DatabaseError("invalid fixture supervisor history")
            history.append(SupervisorEvent(cast("LiteralEvent", kind), record))
        return tuple(history)

    def history(self, run_identity: str) -> SupervisorHistory | None:
        try:
            with closing(self._connection()) as db:
                return self._history(db, run_identity)
        except sqlite3.Error:
            return None

    def compare_and_append(
        self,
        run_identity: str,
        expected: SupervisorHistory,
        event: SupervisorEvent,
    ) -> bool:
        try:
            with closing(self._connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if self._history(db, run_identity) != expected:
                    return False
                db.execute(
                    "INSERT INTO history VALUES (?, ?, ?, ?)",
                    (run_identity, len(expected) + 1, event.kind, event.record),
                )
        except sqlite3.Error:
            return False
        return True
