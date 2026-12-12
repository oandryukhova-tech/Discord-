from pathlib import Path

import pytest

from bot.courses import CourseError, grade, load_courses, parse_course

COURSES = Path(__file__).resolve().parent.parent / "courses"


def minimal(**over):
    data = {
        "id": "c", "title": "Курс",
        "lessons": [
            {"id": "a", "title": "A", "text": "текст",
             "quiz": [{"question": "?", "options": ["да", "нет"], "answer": 1}]},
            {"id": "b", "title": "B", "text": "текст"},
        ],
    }
    data.update(over)
    return data


def test_bundled_courses_are_valid():
    courses = load_courses(COURSES)
    assert "onboarding" in courses


def test_answer_is_one_based():
    course = parse_course(minimal(), "t")
    assert course.lessons[0].quiz[0].answer == 0


def test_lessons_open_in_order():
    course = parse_course(minimal(), "t")
    assert course.next_lesson(set()).id == "a"
    assert course.next_lesson({"a"}).id == "b"
    assert course.next_lesson({"a", "b"}) is None
    assert course.is_complete({"a", "b"})
    assert not course.is_complete({"b"})


def test_grade_threshold():
    data = minimal(pass_score=0.6)
    data["lessons"][0]["quiz"] = [
        {"question": str(i), "options": ["x", "y"], "answer": 1} for i in range(5)
    ]
    course = parse_course(data, "t")
    lesson = course.lessons[0]
    r = grade(lesson, [0, 0, 0, 1, 1], course.pass_score)
    assert (r.correct, r.total, r.passed, r.wrong) == (3, 5, True, (3, 4))
    assert not grade(lesson, [0, 0, 1, 1, 1], course.pass_score).passed


def test_lesson_without_quiz_always_passes():
    course = parse_course(minimal(), "t")
    assert grade(course.lessons[1], [], course.pass_score).passed


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d["lessons"][0]["quiz"][0].update(answer=3), "answer"),
    (lambda d: d["lessons"][0]["quiz"][0].update(answer=0), "answer"),
    (lambda d: d["lessons"][0]["quiz"][0].update(options=["один"]), "вариантов"),
    (lambda d: d["lessons"][1].update(id="a"), "повторяется"),
    (lambda d: d["lessons"][1].update(text="x" * 5000), "длиннее"),
    (lambda d: d.update(pass_score=2), "pass_score"),
    (lambda d: d.pop("title"), "title"),
])
def test_validation_errors(mutate, message):
    data = minimal()
    mutate(data)
    with pytest.raises(CourseError, match=message):
        parse_course(data, "t")
