"""Тексты сообщений. Всё, что видит клиент и администратор."""
from datetime import date
from html import escape

from bot.shop import Shop, min_to_hhmm
from bot.storage import Booking

WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]


def human_day(day: date, today: date | None = None) -> str:
    label = f"{day.day} {MONTHS[day.month - 1]}, {WEEKDAYS[day.weekday()]}"
    if today is not None:
        delta = (day - today).days
        if delta == 0:
            return f"сегодня, {label}"
        if delta == 1:
            return f"завтра, {label}"
    return label


def when(b: Booking, today: date | None = None) -> str:
    return f"{human_day(b.day, today)} в {min_to_hhmm(b.start_min)}"


def booking_card(shop: Shop, b: Booking, today: date | None = None) -> str:
    service, master = shop.service(b.service_id), shop.master(b.master_id)
    return (
        f"📅 <b>{when(b, today)}</b>\n"
        f"✂️ {escape(service.title if service else b.service_id)} · {b.duration} мин · {b.price} ₽\n"
        f"💈 Мастер: {escape(master.name if master else b.master_id)}"
    )


def greeting(shop: Shop, name: str) -> str:
    return (
        f"Привет, {escape(name)}! 👋\n\n"
        f"Это бот барбершопа <b>«{escape(shop.name)}»</b>. "
        "Здесь можно записаться к мастеру за полминуты, без звонков.\n\n"
        "Нажмите <b>«📅 Записаться»</b> внизу: выберите услугу, мастера и удобное время."
    )


def about(shop: Shop) -> str:
    lines = [f"<b>💈 {escape(shop.name)}</b> — {escape(shop.tagline)}", ""]
    if shop.address:
        lines.append(f"📍 {escape(shop.address)}")
    lines.append(f"🕙 Каждый день {shop.hours.open}–{shop.hours.close}")
    if shop.phone:
        lines.append(f"📞 {escape(shop.phone)}")
    lines += ["", "<b>Услуги и цены</b>"]
    lines += [f"• {escape(s.title)} — {s.price} ₽, {s.minutes} мин" for s in shop.services]
    return "\n".join(lines)


def confirmed(shop: Shop, b: Booking, today: date) -> str:
    return (
        "✅ <b>Вы записаны!</b>\n\n"
        f"{booking_card(shop, b, today)}\n\n"
        "Напомню за день и за 2 часа до визита. Если планы поменяются, "
        "отменить можно в «🗓 Мои записи»."
    )


def admin_new(shop: Shop, b: Booking, today: date) -> str:
    contact = " · ".join(x for x in [
        escape(b.client_name),
        f"@{escape(b.username)}" if b.username else "",
        escape(b.phone) if b.phone else "",
    ] if x)
    origin = " · 🌐 с сайта" if b.from_site else ""
    return f"🆕 <b>Новая запись #{b.id}</b>{origin}\n\n{booking_card(shop, b, today)}\n👤 {contact}"


def admin_line(shop: Shop, b: Booking) -> str:
    service, master = shop.service(b.service_id), shop.master(b.master_id)
    who = escape(b.client_name) + (f" (@{escape(b.username)})" if b.username else "")
    phone = f", {escape(b.phone)}" if b.phone else ""
    return (
        f"<b>{min_to_hhmm(b.start_min)}</b> #{b.id} · {escape(service.title if service else b.service_id)}"
        f" · {escape(master.name if master else b.master_id)}\n      {who}{phone}"
    )


def reminder(shop: Shop, b: Booking, today: date, soon: bool) -> str:
    head = "⏰ <b>Через 2 часа ждём вас!</b>" if soon else "👋 <b>Напоминаю о записи</b>"
    tail = f"\n\n📍 {escape(shop.address)}" if shop.address else ""
    return f"{head}\n\n{booking_card(shop, b, today)}{tail}"
