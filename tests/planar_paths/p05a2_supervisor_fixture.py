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
    SupervisorKey,
)

LiteralEvent = Literal[
    "reserve", "publication", "revalidate", "settle", "seal", "link", "finalize"
]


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
            db.execute(
                "CREATE TABLE admissions (slot TEXT PRIMARY KEY, "
                "run TEXT NOT NULL UNIQUE)"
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
                "publication",
                "revalidate",
                "settle",
                "seal",
                "link",
                "finalize",
            }:
                raise sqlite3.DatabaseError("invalid fixture supervisor history")
            history.append(SupervisorEvent(cast("LiteralEvent", kind), record))
        return tuple(history)

    @staticmethod
    def _contract(db: sqlite3.Connection, key: SupervisorKey) -> tuple[str, bool]:
        row = db.execute(
            "SELECT run FROM admissions WHERE slot=?", (key.admission_sha256,)
        ).fetchone()
        if row is not None:
            if row[0] != key.contract_sha256:
                raise sqlite3.DatabaseError("another source owns this admitted run")
            return key.contract_sha256, True
        unmapped = db.execute(
            "SELECT history.run FROM history "
            "LEFT JOIN admissions ON history.run=admissions.run "
            "WHERE admissions.run IS NULL AND history.run != ? LIMIT 1",
            (key.contract_sha256,),
        ).fetchone()
        if unmapped is not None:
            raise sqlite3.DatabaseError(
                "legacy fixture history lacks an admission slot"
            )
        return key.contract_sha256, False

    def history(self, key: SupervisorKey | str) -> SupervisorHistory | None:
        try:
            with closing(self._connection()) as db, db:
                db.execute("BEGIN")
                run = key if isinstance(key, str) else self._contract(db, key)[0]
                return self._history(db, run)
        except sqlite3.Error:
            return None

    def compare_and_append(
        self,
        key: SupervisorKey | str,
        expected: SupervisorHistory,
        event: SupervisorEvent,
    ) -> bool:
        try:
            with closing(self._connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                run, has_slot = (
                    (key, True) if isinstance(key, str) else self._contract(db, key)
                )
                if self._history(db, run) != expected:
                    return False
                if isinstance(key, SupervisorKey) and not has_slot:
                    if expected or event.kind != "reserve":
                        return False
                    db.execute(
                        "INSERT INTO admissions VALUES (?, ?)",
                        (key.admission_sha256, run),
                    )
                db.execute(
                    "INSERT INTO history VALUES (?, ?, ?, ?)",
                    (run, len(expected) + 1, event.kind, event.record),
                )
        except sqlite3.Error:
            return False
        return True
