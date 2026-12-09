"""Описание барбершопа (shop.yaml): услуги, мастера, часы работы."""
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field, model_validator


def hhmm_to_min(value: str) -> int:
    h, m = value.split(":")
    return int(h) * 60 + int(m)


def min_to_hhmm(value: int) -> str:
    return f"{value // 60:02d}:{value % 60:02d}"


class Service(BaseModel):
    id: str
    title: str
    price: int = Field(ge=0)
    minutes: int = Field(gt=0)


class Master(BaseModel):
    id: str
    name: str
    role: str = ""
    services: list[str] | None = None  # None — делает все услуги

    def does(self, service_id: str) -> bool:
        return self.services is None or service_id in self.services


class Hours(BaseModel):
    open: str
    close: str
    step_minutes: int = Field(default=30, gt=0)
    lead_minutes: int = Field(default=30, ge=0)
    horizon_days: int = Field(default=14, gt=0, le=60)
    days_off: list[int] = []

    @property
    def open_min(self) -> int:
        return hhmm_to_min(self.open)

    @property
    def close_min(self) -> int:
        return hhmm_to_min(self.close)


class Shop(BaseModel):
    name: str
    tagline: str = ""
    address: str = ""
    phone: str = ""
    site: str = ""
    timezone: str = "Europe/Moscow"
    hours: Hours
    services: list[Service]
    masters: list[Master]

    @model_validator(mode="after")
    def _check(self) -> "Shop":
        ZoneInfo(self.timezone)  # падает сразу, если часовой пояс с опечаткой
        if self.hours.open_min >= self.hours.close_min:
            raise ValueError("hours.open должно быть раньше hours.close")
        ids = {s.id for s in self.services}
        for m in self.masters:
            unknown = set(m.services or []) - ids
            if unknown:
                raise ValueError(f"У мастера {m.name} неизвестные услуги: {sorted(unknown)}")
        return self

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def service(self, service_id: str) -> Service | None:
        return next((s for s in self.services if s.id == service_id), None)

    def master(self, master_id: str) -> Master | None:
        return next((m for m in self.masters if m.id == master_id), None)


def load_shop(path: Path) -> Shop:
    with path.open(encoding="utf-8") as f:
        return Shop.model_validate(yaml.safe_load(f))
