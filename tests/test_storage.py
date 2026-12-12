from bot.courses import parse_course
from bot.report import summarize, to_csv
from bot.storage import Storage

COURSE = parse_course({
    "id": "c", "title": "Курс",
    "lessons": [{"id": "a", "title": "A", "text": "t"}, {"id": "b", "title": "B", "text": "t"}],
}, "t")


def test_passed_lesson_stays_passed_and_best_score_kept():
    s = Storage(":memory:")
    s.record_attempt(1, 10, "c", "a", 3, 3, True)
    s.record_attempt(1, 10, "c", "a", 1, 3, False)
    [r] = s.records(1, "c", 10)
    assert r.passed and r.best_correct == 3 and r.attempts == 2 and r.passed_at


def test_progress_is_per_server():
    s = Storage(":memory:")
    s.record_attempt(1, 10, "c", "a", 1, 1, True)
    assert s.passed_lessons(1, 10, "c") == {"a"}
    assert s.passed_lessons(2, 10, "c") == set()


def test_reset():
    s = Storage(":memory:")
    s.record_attempt(1, 10, "c", "a", 1, 1, True)
    s.record_attempt(1, 10, "d", "a", 1, 1, True)
    assert s.reset(1, 10, "c") == 1
    assert s.passed_lessons(1, 10, "d") == {"a"}


def test_summary_and_csv():
    s = Storage(":memory:")
    s.record_attempt(1, 10, "c", "a", 1, 1, True)
    s.record_attempt(1, 10, "c", "b", 1, 1, True)
    s.record_attempt(1, 20, "c", "a", 0, 1, False)
    s.record_attempt(1, 20, "c", "gone", 1, 1, True)  # lesson removed from the course
    p = summarize(COURSE, s.records(1, "c"))
    assert p[10].complete and p[10].passed == 2
    assert not p[20].complete and p[20].passed == 0
    text = to_csv(COURSE, s.records(1, "c"), {10: "Анна", 20: "Борис"}).decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert lines[0].startswith("Сотрудник;ID;Пройдено;Всего;A;B")
    assert lines[1].startswith("Анна;10;2;2;сдан")
    assert lines[2].startswith("Борис;20;0;2;не сдан 0/1")
