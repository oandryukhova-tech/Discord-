"""Progress summaries for /прогресс and /отчет, and CSV export."""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from .courses import Course
from .storage import LessonRecord


@dataclass(frozen=True)
class CourseProgress:
    user_id: int
    course: Course
    passed: int
    total: int
    attempts: int

    @property
    def complete(self) -> bool:
        return self.passed >= self.total

    def bar(self, width: int = 10) -> str:
        filled = round(width * self.passed / self.total) if self.total else width
        return "▰" * filled + "▱" * (width - filled)

    def line(self) -> str:
        mark = "✅" if self.complete else ("🟡" if self.passed else "⬜")
        return f"{mark} {self.bar()} {self.passed}/{self.total}"


def summarize(course: Course, records: list[LessonRecord]) -> dict[int, CourseProgress]:
    """Per-employee progress in one course. Lessons no longer in the course are ignored."""
    lesson_ids = {l.id for l in course.lessons}
    by_user: dict[int, list[LessonRecord]] = {}
    for r in records:
        if r.course_id == course.id and r.lesson_id in lesson_ids:
            by_user.setdefault(r.user_id, []).append(r)
    return {
        uid: CourseProgress(
            user_id=uid, course=course,
            passed=sum(r.passed for r in rs), total=len(course.lessons),
            attempts=sum(r.attempts for r in rs),
        )
        for uid, rs in by_user.items()
    }


def to_csv(course: Course, records: list[LessonRecord], names: dict[int, str]) -> bytes:
    """One row per employee, one column per lesson. Opens in Excel (UTF-8 with BOM, ';')."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Сотрудник", "ID", "Пройдено", "Всего"] + [l.title for l in course.lessons])
    by_user: dict[int, dict[str, LessonRecord]] = {}
    for r in records:
        if r.course_id == course.id:
            by_user.setdefault(r.user_id, {})[r.lesson_id] = r
    for uid, lessons in sorted(by_user.items(), key=lambda kv: names.get(kv[0], "").lower()):
        cells = []
        for l in course.lessons:
            r = lessons.get(l.id)
            if r is None:
                cells.append("")
            elif r.passed:
                cells.append(f"сдан {r.best_correct}/{r.total} ({(r.passed_at or '')[:10]})")
            else:
                cells.append(f"не сдан {r.best_correct}/{r.total}, попыток: {r.attempts}")
        passed = sum(1 for l in course.lessons if (r := lessons.get(l.id)) and r.passed)
        w.writerow([names.get(uid, str(uid)), uid, passed, len(course.lessons)] + cells)
    return ("﻿" + buf.getvalue()).encode("utf-8")
