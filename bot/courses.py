"""Courses: loading from YAML, validation, grading and lesson order.

Nothing here talks to Discord, so it can be tested on its own.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

# Discord limits that the content must fit into.
MAX_LESSON_TEXT = 4000  # embed description is 4096
MAX_OPTIONS = 5  # one row of buttons
MAX_OPTION_LEN = 80  # button label


class CourseError(ValueError):
    """A course file is malformed. The message says which file and what is wrong."""


@dataclass(frozen=True)
class Question:
    text: str
    options: tuple[str, ...]
    answer: int  # index into options
    explanation: str = ""


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    text: str
    quiz: tuple[Question, ...] = ()


@dataclass(frozen=True)
class Course:
    id: str
    title: str
    description: str
    lessons: tuple[Lesson, ...]
    pass_score: float = 0.8  # share of correct answers needed to pass a lesson's quiz
    completion_role: str | None = None  # role name given when every lesson is passed

    def lesson(self, lesson_id: str) -> Lesson | None:
        return next((l for l in self.lessons if l.id == lesson_id), None)

    def next_lesson(self, passed: set[str]) -> Lesson | None:
        """The first lesson not yet passed, or None when the course is complete.

        Lessons open strictly in order.
        """
        return next((l for l in self.lessons if l.id not in passed), None)

    def is_complete(self, passed: set[str]) -> bool:
        return all(l.id in passed for l in self.lessons)


@dataclass(frozen=True)
class QuizResult:
    correct: int
    total: int
    passed: bool
    wrong: tuple[int, ...] = field(default=())  # indexes of questions answered wrong


def grade(lesson: Lesson, answers: list[int], pass_score: float) -> QuizResult:
    if len(answers) != len(lesson.quiz):
        raise ValueError(f"ожидалось {len(lesson.quiz)} ответов, получено {len(answers)}")
    wrong = tuple(i for i, (q, a) in enumerate(zip(lesson.quiz, answers)) if q.answer != a)
    total = len(lesson.quiz)
    correct = total - len(wrong)
    passed = total == 0 or correct / total >= pass_score
    return QuizResult(correct=correct, total=total, passed=passed, wrong=wrong)


# --- loading -----------------------------------------------------------------

def _req(data: dict, key: str, where: str, kind: type = str):
    if key not in data or data[key] in (None, ""):
        raise CourseError(f"{where}: не заполнено поле «{key}»")
    value = data[key]
    if kind is str:
        value = str(value).strip()
    elif not isinstance(value, kind):
        raise CourseError(f"{where}: поле «{key}» должно быть {kind.__name__}")
    return value


def _parse_question(data: dict, where: str) -> Question:
    if not isinstance(data, dict):
        raise CourseError(f"{where}: вопрос должен быть словарём")
    text = _req(data, "question", where)
    options = _req(data, "options", where, list)
    if not 2 <= len(options) <= MAX_OPTIONS:
        raise CourseError(f"{where}: вариантов ответа должно быть от 2 до {MAX_OPTIONS}")
    options = tuple(str(o).strip() for o in options)
    for o in options:
        if not o or len(o) > MAX_OPTION_LEN:
            raise CourseError(f"{where}: вариант ответа пустой или длиннее {MAX_OPTION_LEN} символов: «{o}»")
    answer = data.get("answer")
    if not isinstance(answer, int) or isinstance(answer, bool) or not 1 <= answer <= len(options):
        raise CourseError(f"{where}: «answer» — номер правильного варианта, от 1 до {len(options)}")
    return Question(text=text, options=options, answer=answer - 1,
                    explanation=str(data.get("explanation") or "").strip())


def parse_course(data: dict, source: str) -> Course:
    if not isinstance(data, dict):
        raise CourseError(f"{source}: файл должен описывать один курс")
    course_id = _req(data, "id", source)
    lessons_raw = _req(data, "lessons", source, list)
    if not lessons_raw:
        raise CourseError(f"{source}: в курсе нет уроков")
    pass_score = data.get("pass_score", 0.8)
    if not isinstance(pass_score, (int, float)) or not 0 < pass_score <= 1:
        raise CourseError(f"{source}: «pass_score» — доля от 0 до 1, например 0.8")

    lessons: list[Lesson] = []
    seen: set[str] = set()
    for n, raw in enumerate(lessons_raw, 1):
        where = f"{source}, урок {n}"
        if not isinstance(raw, dict):
            raise CourseError(f"{where}: урок должен быть словарём")
        lesson_id = _req(raw, "id", where)
        if lesson_id in seen:
            raise CourseError(f"{where}: id «{lesson_id}» повторяется")
        seen.add(lesson_id)
        text = _req(raw, "text", where)
        if len(text) > MAX_LESSON_TEXT:
            raise CourseError(f"{where}: текст длиннее {MAX_LESSON_TEXT} символов — разбейте урок на два")
        quiz = tuple(_parse_question(q, f"{where}, вопрос {i}")
                     for i, q in enumerate(raw.get("quiz") or [], 1))
        lessons.append(Lesson(id=lesson_id, title=_req(raw, "title", where), text=text, quiz=quiz))

    return Course(
        id=course_id,
        title=_req(data, "title", source),
        description=str(data.get("description") or "").strip(),
        lessons=tuple(lessons),
        pass_score=float(pass_score),
        completion_role=(str(data["completion_role"]).strip() or None) if data.get("completion_role") else None,
    )


def load_courses(directory: Path) -> dict[str, Course]:
    courses: dict[str, Course] = {}
    for path in sorted(directory.glob("*.y*ml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise CourseError(f"{path.name}: ошибка YAML: {e}") from e
        course = parse_course(data, path.name)
        if course.id in courses:
            raise CourseError(f"{path.name}: курс с id «{course.id}» уже есть")
        courses[course.id] = course
    if not courses:
        raise CourseError(f"в папке {directory} нет ни одного курса (*.yaml)")
    return courses
