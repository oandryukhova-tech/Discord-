import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    token: str
    guild_id: int | None
    db_path: Path
    courses_dir: Path


def load_dotenv(path: Path = Path(".env")) -> None:
    """Read KEY=VALUE lines from .env without overriding real environment variables."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def load_config() -> Config:
    load_dotenv()
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit("DISCORD_TOKEN не задан. Скопируйте .env.example в .env и впишите токен бота.")
    guild = os.environ.get("GUILD_ID", "").strip()
    return Config(
        token=token,
        guild_id=int(guild) if guild else None,
        db_path=Path(os.environ.get("DB_PATH", "data/training.db")),
        courses_dir=Path(os.environ.get("COURSES_DIR", "courses")),
    )
