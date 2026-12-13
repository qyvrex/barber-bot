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
    # API для записи с сайта. 0 — выключено. Слушает только локально, наружу его отдаёт Caddy с HTTPS.
    api_port: int = 0
    api_host: str = "127.0.0.1"
    site_origins: str = "https://qyvrex.github.io"  # с каких сайтов можно записываться, через запятую

    @field_validator("webapp_url")
    @classmethod
    def _https_only(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("WEBAPP_URL должен начинаться с https:// — иначе Telegram не откроет Mini App")
        return v

    @field_validator("admin_ids")
    @classmethod
    def _numeric_ids(cls, v: str) -> str:
        bad = [x for x in v.replace(" ", "").split(",") if x and not x.isdigit()]
        if bad:
            raise ValueError(f"ADMIN_IDS — это числовые Telegram id через запятую, а не {bad[0]}. "
                             "Узнать свой id можно у @userinfobot")
        return v

    @property
    def origins(self) -> frozenset[str]:
        return frozenset(x.strip().rstrip("/") for x in self.site_origins.split(",") if x.strip())

    @property
    def admins(self) -> frozenset[int]:
        return frozenset(int(x) for x in self.admin_ids.replace(" ", "").split(",") if x)


def load_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
