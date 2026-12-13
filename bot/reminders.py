"""Напоминания клиентам: за сутки и за 2 часа до визита."""
import asyncio
import logging
from datetime import datetime, time, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from bot import texts
from bot.shop import Shop
from bot.storage import Booking, Storage

log = logging.getLogger(__name__)
CHECK_EVERY = 60  # секунд
DAY_BEFORE = timedelta(hours=24)
SOON = timedelta(hours=2)


def due(shop: Shop, bookings: list[Booking], now: datetime) -> list[tuple[Booking, bool]]:
    """Какие напоминания пора отправить: (запись, это «скоро»?)."""
    out = []
    for b in bookings:
        if not b.has_telegram:
            continue  # запись с сайта: напомнить некуда, пока клиент не привязал Telegram
        start = datetime.combine(b.day, time(0), tzinfo=shop.tz) + timedelta(minutes=b.start_min)
        left = start - now
        if left <= timedelta(0):
            continue
        if left <= SOON and not b.reminded_soon:
            out.append((b, True))
        elif left <= DAY_BEFORE and not b.reminded_day and left > SOON:
            out.append((b, False))
    return out


async def run(bot: Bot, shop: Shop, storage: Storage) -> None:
    while True:
        try:
            now = datetime.now(shop.tz)
            today = now.date()
            for booking, soon in due(shop, storage.between(today, today + timedelta(days=1)), now):
                storage.mark_reminded(booking.id, day=True, soon=soon)
                try:
                    await bot.send_message(booking.user_id, texts.reminder(shop, booking, today, soon))
                except TelegramAPIError:
                    log.info("Напоминание не дошло до %s", booking.user_id)
        except Exception:  # цикл не должен умирать из-за одной ошибки
            log.exception("Ошибка в цикле напоминаний")
        await asyncio.sleep(CHECK_EVERY)
