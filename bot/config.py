"""Настройки бота из переменных окружения / файла .env."""
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    bot_token: SecretStr
    webapp_url: str = "https://qyvrex.github.io/barber/app/"
    admin_ids: str = ""          # "123,456"
    demo_mode: bool = False
    db_path: Path = Path("data/bot.db")
    shop_path: Path = Path("shop.yaml")
    log_level: str = "INFO"

    @field_validator("webapp_url")
    @classmethod
    def _https_only(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("WEBAPP_URL должен начинаться с https:// — иначе Telegram не откроет Mini App")
        return v

    @property
    def admins(self) -> frozenset[int]:
        return frozenset(int(x) for x in self.admin_ids.replace(" ", "").split(",") if x)


def load_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
