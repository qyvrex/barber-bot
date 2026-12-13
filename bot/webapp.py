"""Связь с Mini App.

Туда: бот кладёт в ссылку (?d=...) услуги, мастеров, часы и занятое время.
Обратно: Mini App присылает выбор через Telegram.WebApp.sendData, бот всё перепроверяет.
"""
import base64
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from bot.shop import Shop, hhmm_to_min
from bot.slots import earliest_for, free_starts, open_days
from bot.storage import Booking, NewBooking, Storage

PHONE_RE = re.compile(r"^\+?[\d\s\-()]{7,20}$")


def build_payload(shop: Shop, storage: Storage, now: datetime, user_name: str) -> dict:
    days = open_days(shop, now.date())
    busy = {
        m.id: {k: v for k, v in ((d.isoformat(), storage.busy(m.id, d)) for d in days) if v}
        for m in shop.masters
    }
    offset = now.utcoffset()
    return {
        "v": 1,
        "shop": shop.name,
        "user": user_name,
        "services": [[s.id, s.title, s.price, s.minutes] for s in shop.services],
        "masters": [[m.id, m.name, m.role, m.services] for m in shop.masters],
        "hours": [shop.hours.open_min, shop.hours.close_min, shop.hours.step_minutes, shop.hours.lead_minutes],
        "days": [d.isoformat() for d in days],
        "busy": busy,
        "tz": int(offset.total_seconds() // 60) if offset else 0,
    }


def webapp_link(base_url: str, payload: dict) -> str:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    return f"{base_url}?d={base64.urlsafe_b64encode(raw).decode().rstrip('=')}"


@dataclass(frozen=True)
class Choice:
    service_id: str
    master_id: str
    day: date
    start_min: int
    name: str
    phone: str | None


class BadChoice(ValueError):
    """Текст ошибки показывается клиенту."""


def parse_choice(raw: str) -> Choice:
    try:
        data = json.loads(raw)
        name = str(data.get("n", "")).strip()
        phone = str(data.get("p", "")).strip() or None
        choice = Choice(
            service_id=str(data["s"]), master_id=str(data["m"]),
            day=date.fromisoformat(str(data["d"])), start_min=hhmm_to_min(str(data["t"])),
            name=name, phone=phone,
        )
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise BadChoice("Не получилось прочитать запись. Попробуйте ещё раз.") from e
    if not 1 <= len(choice.name) <= 64:
        raise BadChoice("Укажите имя, чтобы мастер знал, кого ждать.")
    if choice.phone is not None and not PHONE_RE.match(choice.phone):
        raise BadChoice("Телефон выглядит странно. Проверьте номер или оставьте поле пустым.")
    return choice


def check_free(shop: Shop, storage: Storage, choice: Choice, now: datetime) -> int:
    """Проверяет, что выбор ещё возможен. Возвращает длительность услуги."""
    service, master = shop.service(choice.service_id), shop.master(choice.master_id)
    if service is None or master is None or not master.does(service.id):
        raise BadChoice("Такой услуги или мастера уже нет. Откройте запись заново.")
    if choice.day not in open_days(shop, now.date()):
        raise BadChoice("На этот день запись закрыта. Выберите другой.")
    starts = free_starts(shop, service.minutes, storage.busy(master.id, choice.day),
                         earliest_for(shop, choice.day, now))
    if choice.start_min not in starts:
        raise BadChoice("Это время только что заняли 😔 Выберите другое — свободные окна уже обновлены.")
    return service.minutes


def create_booking(shop: Shop, storage: Storage, choice: Choice, now: datetime, *, user_id: int,
                   username: str | None, source: str = "bot", claim_token: str | None = None) -> Booking:
    """Проверяет время и сохраняет запись. Между проверкой и записью нет await — двойной брони не будет."""
    duration = check_free(shop, storage, choice, now)
    service = shop.service(choice.service_id)
    start = datetime.combine(choice.day, time(0), tzinfo=shop.tz) + timedelta(minutes=choice.start_min)
    left = start - now
    return storage.add(NewBooking(
        user_id=user_id, client_name=choice.name, username=username, phone=choice.phone,
        service_id=choice.service_id, master_id=choice.master_id, day=choice.day,
        start_min=choice.start_min, duration=duration, price=service.price,
        # не напоминаем о том, что человек только что сам выбрал
        reminded_day=left <= timedelta(hours=24), reminded_soon=left <= timedelta(hours=2),
        source=source, claim_token=claim_token,
    ))
