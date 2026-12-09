"""Расчёт свободного времени. Та же логика повторена в Mini App (barber/app/app.js)."""
from datetime import date, datetime, timedelta

from bot.shop import Shop

Interval = tuple[int, int]  # минуты от начала дня: [start, end)


def overlaps(a: Interval, b: Interval) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def free_starts(shop: Shop, duration: int, busy: list[Interval], earliest: int | None = None) -> list[int]:
    """Начала свободных окон длиной duration в один день. earliest — не раньше этой минуты (для «сегодня»)."""
    h = shop.hours
    starts = []
    for start in range(h.open_min, h.close_min - duration + 1, h.step_minutes):
        if earliest is not None and start < earliest:
            continue
        if not any(overlaps((start, start + duration), b) for b in busy):
            starts.append(start)
    return starts


def open_days(shop: Shop, today: date) -> list[date]:
    days = (today + timedelta(days=i) for i in range(shop.hours.horizon_days))
    return [d for d in days if d.weekday() not in shop.hours.days_off]


def earliest_for(shop: Shop, day: date, now: datetime) -> int | None:
    """Для сегодняшнего дня — ближайшая минута, на которую ещё можно записаться."""
    if day != now.date():
        return None
    return now.hour * 60 + now.minute + shop.hours.lead_minutes
