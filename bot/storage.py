"""Staff progress in SQLite: one row per employee per passed (or attempted) lesson."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS progress (
    guild_id     INTEGER NOT NULL,
    user_id      INTEGER NOT NULL,
    course_id    TEXT    NOT NULL,
    lesson_id    TEXT    NOT NULL,
    best_correct INTEGER NOT NULL,
    total        INTEGER NOT NULL,
    attempts     INTEGER NOT NULL DEFAULT 1,
    passed       INTEGER NOT NULL,
    passed_at    TEXT,
    updated_at   TEXT    NOT NULL,
    PRIMARY KEY (guild_id, user_id, course_id, lesson_id)
);
"""


@dataclass(frozen=True)
class LessonRecord:
    user_id: int
    course_id: str
    lesson_id: str
    best_correct: int
    total: int
    attempts: int
    passed: bool
    passed_at: str | None


class Storage:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def record_attempt(self, guild_id: int, user_id: int, course_id: str, lesson_id: str,
                       correct: int, total: int, passed: bool) -> None:
        """Save a quiz attempt. A lesson once passed stays passed; the best score is kept."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.db:
            self.db.execute(
                """
                INSERT INTO progress (guild_id, user_id, course_id, lesson_id,
                                      best_correct, total, attempts, passed, passed_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                ON CONFLICT (guild_id, user_id, course_id, lesson_id) DO UPDATE SET
                    best_correct = MAX(best_correct, excluded.best_correct),
                    total        = excluded.total,
                    attempts     = attempts + 1,
                    passed_at    = COALESCE(passed_at, excluded.passed_at),
                    passed       = MAX(passed, excluded.passed),
                    updated_at   = excluded.updated_at
                """,
                (guild_id, user_id, course_id, lesson_id, correct, total,
                 int(passed), now if passed else None, now),
            )

    def passed_lessons(self, guild_id: int, user_id: int, course_id: str) -> set[str]:
        rows = self.db.execute(
            "SELECT lesson_id FROM progress WHERE guild_id=? AND user_id=? AND course_id=? AND passed=1",
            (guild_id, user_id, course_id),
        )
        return {r["lesson_id"] for r in rows}

    def records(self, guild_id: int, course_id: str | None = None,
                user_id: int | None = None) -> list[LessonRecord]:
        sql = "SELECT * FROM progress WHERE guild_id=?"
        args: list = [guild_id]
        if course_id is not None:
            sql += " AND course_id=?"
            args.append(course_id)
        if user_id is not None:
            sql += " AND user_id=?"
            args.append(user_id)
        sql += " ORDER BY user_id, course_id, updated_at"
        return [
            LessonRecord(user_id=r["user_id"], course_id=r["course_id"], lesson_id=r["lesson_id"],
                         best_correct=r["best_correct"], total=r["total"], attempts=r["attempts"],
                         passed=bool(r["passed"]), passed_at=r["passed_at"])
            for r in self.db.execute(sql, args)
        ]

    def reset(self, guild_id: int, user_id: int, course_id: str | None = None) -> int:
        sql = "DELETE FROM progress WHERE guild_id=? AND user_id=?"
        args: list = [guild_id, user_id]
        if course_id is not None:
            sql += " AND course_id=?"
            args.append(course_id)
        with self.db:
            return self.db.execute(sql, args).rowcount
