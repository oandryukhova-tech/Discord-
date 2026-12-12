"""Discord bot for staff training: lessons, quizzes and progress tracking.

Run: python -m bot.main
"""
from __future__ import annotations

import io
import logging

import discord
from discord import app_commands

from .config import Config, load_config
from .courses import Course, CourseError, Lesson, grade, load_courses
from .report import summarize, to_csv
from .storage import Storage

log = logging.getLogger("training-bot")

COLOR = discord.Color.from_rgb(88, 101, 242)
GREEN = discord.Color.green()
RED = discord.Color.red()
QUIZ_TIMEOUT = 15 * 60  # seconds a quiz stays answerable


class TrainingBot(discord.Client):
    def __init__(self, config: Config):
        # Only default intents: no privileged intents need to be switched on in the portal.
        super().__init__(intents=discord.Intents.default())
        self.config = config
        self.tree = app_commands.CommandTree(self)
        self.storage = Storage(config.db_path)
        self.courses: dict[str, Course] = load_courses(config.courses_dir)
        register_commands(self)

    async def setup_hook(self) -> None:
        if self.config.guild_id:
            guild = discord.Object(id=self.config.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Синхронизировано %d команд на сервере %s", len(synced), self.config.guild_id)
        else:
            synced = await self.tree.sync()
            log.info("Синхронизировано %d глобальных команд (появятся в течение часа)", len(synced))

    async def on_ready(self) -> None:
        log.info("Бот %s запущен, курсов: %d", self.user, len(self.courses))

    async def close(self) -> None:
        self.storage.close()
        await super().close()


# --- embeds ------------------------------------------------------------------

def lesson_embed(course: Course, lesson: Lesson) -> discord.Embed:
    n = course.lessons.index(lesson) + 1
    e = discord.Embed(title=lesson.title, description=lesson.text, color=COLOR)
    e.set_author(name=f"{course.title} · урок {n} из {len(course.lessons)}")
    if lesson.quiz:
        e.set_footer(text=f"После урока — тест из {len(lesson.quiz)} вопр. "
                          f"Чтобы сдать, нужно {round(course.pass_score * 100)}% правильных ответов.")
    return e


def question_embed(course: Course, lesson: Lesson, index: int) -> discord.Embed:
    q = lesson.quiz[index]
    options = "\n".join(f"**{i}.** {o}" for i, o in enumerate(q.options, 1))
    e = discord.Embed(title=q.text, description=options, color=COLOR)
    e.set_author(name=f"{lesson.title} · вопрос {index + 1} из {len(lesson.quiz)}")
    return e


def clip(text: str, limit: int = 4000) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --- views -------------------------------------------------------------------

class LessonView(discord.ui.View):
    """Under a lesson: start the quiz, or mark a quiz-less lesson as read."""

    def __init__(self, bot: TrainingBot, course: Course, lesson: Lesson):
        super().__init__(timeout=QUIZ_TIMEOUT)
        self.bot, self.course, self.lesson = bot, course, lesson
        button = discord.ui.Button(
            label="Пройти тест" if lesson.quiz else "Изучено",
            style=discord.ButtonStyle.primary if lesson.quiz else discord.ButtonStyle.success,
            emoji="📝" if lesson.quiz else "✅",
        )
        button.callback = self.start
        self.add_item(button)

    async def start(self, interaction: discord.Interaction) -> None:
        if self.lesson.quiz:
            quiz = QuizView(self.bot, self.course, self.lesson)
            await interaction.response.edit_message(
                embed=question_embed(self.course, self.lesson, 0), view=quiz)
        else:
            await finish_lesson(self.bot, interaction, self.course, self.lesson, answers=[])
        self.stop()


class QuizView(discord.ui.View):
    """One question at a time, one button per answer option."""

    def __init__(self, bot: TrainingBot, course: Course, lesson: Lesson):
        super().__init__(timeout=QUIZ_TIMEOUT)
        self.bot, self.course, self.lesson = bot, course, lesson
        self.answers: list[int] = []
        self._build()

    def _build(self) -> None:
        self.clear_items()
        q = self.lesson.quiz[len(self.answers)]
        for i in range(len(q.options)):
            b = discord.ui.Button(label=str(i + 1), style=discord.ButtonStyle.secondary)
            b.callback = self._answer(i)
            self.add_item(b)

    def _answer(self, option: int):
        async def callback(interaction: discord.Interaction) -> None:
            self.answers.append(option)
            if len(self.answers) < len(self.lesson.quiz):
                self._build()
                await interaction.response.edit_message(
                    embed=question_embed(self.course, self.lesson, len(self.answers)), view=self)
            else:
                self.stop()
                await finish_lesson(self.bot, interaction, self.course, self.lesson, self.answers)
        return callback


class NextLessonView(discord.ui.View):
    def __init__(self, bot: TrainingBot, course: Course, label: str):
        super().__init__(timeout=QUIZ_TIMEOUT)
        self.bot, self.course = bot, course
        b = discord.ui.Button(label=label, style=discord.ButtonStyle.primary, emoji="➡️")
        b.callback = self.go
        self.add_item(b)

    async def go(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_next_lesson(self.bot, interaction, self.course, edit=True)


# --- flow --------------------------------------------------------------------

async def show_next_lesson(bot: TrainingBot, interaction: discord.Interaction,
                           course: Course, edit: bool = False) -> None:
    passed = bot.storage.passed_lessons(interaction.guild_id, interaction.user.id, course.id)
    lesson = course.next_lesson(passed)
    if lesson is None:
        embed = discord.Embed(
            title=f"Курс «{course.title}» пройден 🎉",
            description="Все уроки сданы. Посмотреть результаты: `/прогресс`.", color=GREEN)
        view = None
    else:
        embed, view = lesson_embed(course, lesson), LessonView(bot, course, lesson)
    if edit:
        await interaction.response.edit_message(embed=embed, view=view)
    else:
        await interaction.response.send_message(embed=embed, view=view or discord.utils.MISSING,
                                                ephemeral=True)


async def finish_lesson(bot: TrainingBot, interaction: discord.Interaction,
                        course: Course, lesson: Lesson, answers: list[int]) -> None:
    result = grade(lesson, answers, course.pass_score)
    gid, uid = interaction.guild_id, interaction.user.id
    was_complete = course.is_complete(bot.storage.passed_lessons(gid, uid, course.id))
    bot.storage.record_attempt(gid, uid, course.id, lesson.id,
                               result.correct, result.total, result.passed)
    now_complete = course.is_complete(bot.storage.passed_lessons(gid, uid, course.id))

    lines = []
    if result.total:
        lines.append(f"Правильных ответов: **{result.correct} из {result.total}**.")
    for i in result.wrong:
        q = lesson.quiz[i]
        lines.append(f"\n❌ **{q.text}**\nПравильно: {q.options[q.answer]}"
                     + (f"\n_{q.explanation}_" if q.explanation else ""))

    if result.passed:
        title = f"Урок «{lesson.title}» сдан ✅"
        color = GREEN
        if now_complete:
            lines.append(f"\n🎉 Вы прошли весь курс «{course.title}»!")
            if not was_complete:
                lines.append(await give_completion_role(interaction, course))
            view = None
        else:
            view = NextLessonView(bot, course, "Следующий урок")
    else:
        title = f"Урок «{lesson.title}» не сдан"
        color = RED
        lines.append(f"\nНужно {round(course.pass_score * 100)}% правильных ответов. "
                     "Перечитайте урок и попробуйте ещё раз.")
        view = NextLessonView(bot, course, "Перечитать урок")

    embed = discord.Embed(title=title, description=clip("\n".join(l for l in lines if l)), color=color)
    await interaction.response.edit_message(embed=embed, view=view)
    log.info("user=%s course=%s lesson=%s %d/%d passed=%s",
             uid, course.id, lesson.id, result.correct, result.total, result.passed)


async def give_completion_role(interaction: discord.Interaction, course: Course) -> str:
    if not course.completion_role or not isinstance(interaction.user, discord.Member):
        return ""
    role = discord.utils.get(interaction.guild.roles, name=course.completion_role)
    if role is None:
        log.warning("Роль «%s» для курса %s не найдена на сервере", course.completion_role, course.id)
        return ""
    try:
        await interaction.user.add_roles(role, reason=f"Пройден курс {course.id}")
        return f"Вам выдана роль **{role.name}**."
    except discord.Forbidden:
        log.warning("Нет прав выдать роль «%s»: нужна «Управление ролями», "
                    "и роль бота должна стоять выше неё", role.name)
        return ""


# --- commands ----------------------------------------------------------------

def register_commands(bot: TrainingBot) -> None:
    tree = bot.tree

    async def course_autocomplete(_: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        cur = current.lower()
        return [app_commands.Choice(name=c.title[:100], value=c.id)
                for c in bot.courses.values()
                if cur in c.title.lower() or cur in c.id.lower()][:25]

    async def get_course(interaction: discord.Interaction, course_id: str) -> Course | None:
        course = bot.courses.get(course_id)
        if course is None:
            await interaction.response.send_message(
                "Такого курса нет. Выберите курс из подсказки или посмотрите `/курсы`.", ephemeral=True)
        return course

    @tree.command(name="курсы", description="Список учебных курсов и ваш прогресс")
    @app_commands.guild_only()
    async def courses_cmd(interaction: discord.Interaction) -> None:
        e = discord.Embed(title="Учебные курсы", color=COLOR,
                          description="Чтобы начать или продолжить курс: `/урок`.")
        for c in bot.courses.values():
            p = summarize(c, bot.storage.records(interaction.guild_id, c.id, interaction.user.id))
            status = p[interaction.user.id].line() if p else f"⬜ не начат · уроков: {len(c.lessons)}"
            e.add_field(name=c.title, value=f"{c.description}\n{status}".strip()[:1024], inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @tree.command(name="урок", description="Открыть следующий урок курса")
    @app_commands.guild_only()
    @app_commands.describe(курс="Какой курс проходить")
    @app_commands.autocomplete(курс=course_autocomplete)
    async def lesson_cmd(interaction: discord.Interaction, курс: str) -> None:
        if course := await get_course(interaction, курс):
            await show_next_lesson(bot, interaction, course)

    @tree.command(name="прогресс", description="Прогресс обучения: ваш или сотрудника")
    @app_commands.guild_only()
    @app_commands.describe(сотрудник="Чей прогресс посмотреть (для руководителей)")
    async def progress_cmd(interaction: discord.Interaction, сотрудник: discord.Member | None = None) -> None:
        target = сотрудник or interaction.user
        if target.id != interaction.user.id and not interaction.permissions.manage_guild:
            await interaction.response.send_message(
                "Чужой прогресс могут смотреть только руководители (право «Управление сервером»).",
                ephemeral=True)
            return
        records = bot.storage.records(interaction.guild_id, user_id=target.id)
        e = discord.Embed(title=f"Прогресс: {target.display_name}", color=COLOR)
        for c in bot.courses.values():
            p = summarize(c, records).get(target.id)
            passed = {r.lesson_id for r in records if r.course_id == c.id and r.passed}
            lessons = "\n".join(("✅ " if l.id in passed else "▫️ ") + l.title for l in c.lessons)
            head = p.line() if p else "⬜ не начат"
            e.add_field(name=c.title, value=f"{head}\n{lessons}"[:1024], inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @tree.command(name="отчет", description="Отчёт по курсу для руководителя, с выгрузкой в CSV")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(курс="По какому курсу отчёт")
    @app_commands.autocomplete(курс=course_autocomplete)
    async def report_cmd(interaction: discord.Interaction, курс: str) -> None:
        course = await get_course(interaction, курс)
        if course is None:
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        records = bot.storage.records(interaction.guild_id, course.id)
        progress = summarize(course, records)
        names: dict[int, str] = {}
        for uid in progress:
            member = interaction.guild.get_member(uid)
            if member is None:
                try:
                    member = await interaction.guild.fetch_member(uid)
                except discord.NotFound:
                    member = None
            names[uid] = member.display_name if member else f"(покинул сервер) {uid}"

        done = sum(p.complete for p in progress.values())
        rows = sorted(progress.values(), key=lambda p: (-p.passed, names[p.user_id].lower()))
        body = "\n".join(f"{p.line()} <@{p.user_id}>" for p in rows) or "Никто ещё не начинал этот курс."
        e = discord.Embed(
            title=f"Отчёт: {course.title}", color=COLOR,
            description=clip(f"Начали: **{len(progress)}**, завершили: **{done}**.\n\n{body}"))
        e.set_footer(text="Подробно по каждому уроку — в приложенном CSV (открывается в Excel).")
        file = discord.File(io.BytesIO(to_csv(course, records, names)), filename=f"report-{course.id}.csv")
        await interaction.followup.send(embed=e, file=file, ephemeral=True)

    @tree.command(name="сброс", description="Сбросить прогресс сотрудника, чтобы он прошёл курс заново")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(сотрудник="Чей прогресс сбросить", курс="Только этот курс (иначе все)")
    @app_commands.autocomplete(курс=course_autocomplete)
    async def reset_cmd(interaction: discord.Interaction, сотрудник: discord.Member,
                        курс: str | None = None) -> None:
        if курс and await get_course(interaction, курс) is None:
            return
        n = bot.storage.reset(interaction.guild_id, сотрудник.id, курс)
        scope = f"по курсу «{bot.courses[курс].title}»" if курс else "по всем курсам"
        await interaction.response.send_message(
            f"Прогресс {сотрудник.mention} {scope} сброшен (удалено записей: {n}).", ephemeral=True)

    @tree.command(name="обновить-курсы", description="Перечитать файлы курсов без перезапуска бота")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def reload_cmd(interaction: discord.Interaction) -> None:
        try:
            bot.courses = load_courses(bot.config.courses_dir)
        except CourseError as e:
            await interaction.response.send_message(
                f"Курсы не обновлены, в файлах ошибка:\n```{e}```", ephemeral=True)
            return
        await interaction.response.send_message(
            "Курсы обновлены: " + ", ".join(c.title for c in bot.courses.values()), ephemeral=True)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()
    try:
        bot = TrainingBot(config)
    except CourseError as e:
        raise SystemExit(f"Ошибка в курсах: {e}")
    bot.run(config.token, log_handler=None)


if __name__ == "__main__":
    main()
