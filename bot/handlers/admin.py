"""Админка: записи на день и неделю, отмена, статистика, рассылка.

В демо-режиме её может открыть любой, но гость видит только свои записи,
а рассылка уходит только ему самому.
"""
import asyncio
import logging
from datetime import timedelta
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import texts
from bot.common import AdminAccess, is_admin, scope, shop_now
from bot.config import Settings
from bot.keyboards import admin_menu, cancel_buttons, confirm_broadcast
from bot.shop import Shop
from bot.storage import Booking, Storage

router = Router(name="admin")
router.message.filter(AdminAccess())
router.callback_query.filter(AdminAccess())
log = logging.getLogger(__name__)

BROADCAST_PAUSE = 0.05  # Telegram пропускает ~30 сообщений в секунду


class Broadcast(StatesGroup):
    text = State()


def _title(user_id: int, settings: Settings) -> str:
    if is_admin(user_id, settings):
        return "<b>🛠 Админка</b>"
    return "<b>🛠 Админка (демо)</b>\n<i>Вы видите только свои записи, рассылка придёт только вам.</i>"


@router.message(Command("admin"))
async def open_admin(message: Message, settings: Settings) -> None:
    await message.answer(_title(message.from_user.id, settings), reply_markup=admin_menu())


def _listing(shop: Shop, bookings: list[Booking], today) -> str:
    if not bookings:
        return "Записей нет."
    parts, current = [], None
    for b in bookings:
        if b.day != current:
            current = b.day
            parts.append(f"\n<b>{texts.human_day(b.day, today).capitalize()}</b>")
        parts.append(texts.admin_line(shop, b))
    return "\n".join(parts).strip()


@router.callback_query(F.data.startswith("adm:day:") | (F.data == "adm:week"))
async def show_bookings(call: CallbackQuery, shop: Shop, db: Storage, settings: Settings) -> None:
    today = shop_now(shop).date()
    if call.data == "adm:week":
        first, last, head = today, today + timedelta(days=6), "🗓 Записи на неделю"
    else:
        first = last = today + timedelta(days=int(call.data.rsplit(":", 1)[1]))
        head = f"📋 {texts.human_day(first, today).capitalize()}"
    bookings = db.between(first, last, user_id=scope(call.from_user.id, settings))
    revenue = sum(b.price for b in bookings)
    summary = f"\n\nИтого: {len(bookings)} зап., {revenue} ₽" if bookings else ""
    await call.message.answer(f"<b>{head}</b>\n\n{_listing(shop, bookings, today)}{summary}",
                              reply_markup=cancel_buttons(bookings, "adm:x"))
    await call.answer()


@router.callback_query(F.data.startswith("adm:x:"))
async def cancel_booking(call: CallbackQuery, bot: Bot, shop: Shop, db: Storage, settings: Settings) -> None:
    booking = db.get(int(call.data.rsplit(":", 1)[1]))
    owner = scope(call.from_user.id, settings)
    if booking is None or (owner is not None and booking.user_id != owner) or not db.cancel(booking.id):
        await call.answer("Запись уже отменена", show_alert=True)
        return
    today = shop_now(shop).date()
    await call.answer(f"Запись #{booking.id} отменена")
    await call.message.answer(f"🚫 Отменена #{booking.id}\n{texts.admin_line(shop, booking)}")
    if not booking.has_telegram:
        return  # запись с сайта без Telegram: клиенту звонят по телефону
    try:
        await bot.send_message(booking.user_id, "😔 <b>Ваша запись отменена барбершопом</b>\n\n"
                               f"{texts.booking_card(shop, booking, today)}\n\n"
                               "Выберите другое время через «📅 Записаться».")
    except TelegramAPIError:
        log.warning("Клиент %s не получил уведомление об отмене", booking.user_id)


@router.callback_query(F.data == "adm:stats")
async def stats(call: CallbackQuery, shop: Shop, db: Storage) -> None:
    today = shop_now(shop).date()
    week = db.between(today, today + timedelta(days=6))
    past = db.between(today - timedelta(days=30), today - timedelta(days=1))
    by_master = {m.name: sum(1 for b in week if b.master_id == m.id) for m in shop.masters}
    load = "\n".join(f"• {escape(name)}: {count}" for name, count in by_master.items())
    await call.message.answer(
        "<b>📊 Статистика</b>\n\n"
        f"Записей на 7 дней вперёд: <b>{len(week)}</b> на {sum(b.price for b in week)} ₽\n"
        f"За последние 30 дней: <b>{len(past)}</b> на {sum(b.price for b in past)} ₽\n"
        f"Клиентов в боте: <b>{len(db.user_ids())}</b>\n\n"
        f"<b>Загрузка мастеров на неделю</b>\n{load}"
    )
    await call.answer()


@router.callback_query(F.data == "adm:broadcast")
async def ask_broadcast(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Broadcast.text)
    await call.message.answer("📣 Пришлите текст рассылки одним сообщением. "
                              "Например: «В субботу скидка 20% на бороду».")
    await call.answer()


@router.message(Broadcast.text, F.text)
async def preview_broadcast(message: Message, state: FSMContext, db: Storage, settings: Settings) -> None:
    await state.update_data(html=message.html_text)
    count = len(db.user_ids()) if is_admin(message.from_user.id, settings) else 1
    await message.answer(f"<b>Так будет выглядеть рассылка</b> (получателей: {count}):\n\n{message.html_text}",
                         reply_markup=confirm_broadcast())


@router.callback_query(F.data == "adm:send")
async def send_broadcast(call: CallbackQuery, bot: Bot, state: FSMContext, db: Storage,
                         settings: Settings) -> None:
    html = (await state.get_data()).get("html")
    await state.clear()
    if not html:
        await call.answer("Текст не найден, начните заново", show_alert=True)
        return
    recipients = db.user_ids() if is_admin(call.from_user.id, settings) else [call.from_user.id]
    await call.answer("Отправляю…")
    sent = 0
    for user_id in recipients:
        try:
            await bot.send_message(user_id, html)
            sent += 1
        except TelegramAPIError:
            log.info("Рассылка не дошла до %s", user_id)
        await asyncio.sleep(BROADCAST_PAUSE)
    await call.message.answer(f"✅ Рассылка отправлена: {sent} из {len(recipients)}")


@router.callback_query(F.data == "adm:drop")
async def drop_broadcast(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.message.answer("Рассылка отменена.")
    await call.answer()
