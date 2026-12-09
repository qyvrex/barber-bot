"""Клиентская часть: приветствие, запись через Mini App, мои записи, отмена."""
import logging
from datetime import datetime, time, timedelta

from aiogram import Bot, F, Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import texts
from bot.common import is_admin, menu_for, shop_now
from bot.config import Settings
from bot.keyboards import ABOUT, MY, cancel_buttons
from bot.shop import Shop
from bot.storage import NewBooking, Storage
from bot.webapp import BadChoice, check_free, parse_choice

router = Router(name="client")
log = logging.getLogger(__name__)


async def notify_admins(bot: Bot, settings: Settings, text: str, *, demo_user: int | None = None) -> None:
    for admin_id in settings.admins:
        try:
            await bot.send_message(admin_id, text)
        except Exception:  # админ мог заблокировать бота — запись всё равно сохранена
            log.exception("Не удалось уведомить администратора %s", admin_id)
    if demo_user is not None and settings.demo_mode and not is_admin(demo_user, settings):
        await bot.send_message(demo_user, "👀 <i>Демо: так эту запись увидит администратор</i>\n\n" + text)


@router.message(CommandStart())
async def start(message: Message, shop: Shop, storage: Storage, settings: Settings) -> None:
    user = message.from_user
    storage.save_user(user.id, user.full_name, user.username)
    await message.answer(texts.greeting(shop, user.first_name),
                         reply_markup=menu_for(user, shop, storage, settings))


@router.message(F.web_app_data)
async def booked(message: Message, bot: Bot, shop: Shop, storage: Storage, settings: Settings) -> None:
    user, now = message.from_user, shop_now(shop)
    try:
        choice = parse_choice(message.web_app_data.data)
        duration = check_free(shop, storage, choice, now)
    except BadChoice as e:
        await message.answer(f"⚠️ {e}", reply_markup=menu_for(user, shop, storage, settings))
        return

    service = shop.service(choice.service_id)
    start = datetime.combine(choice.day, time(0), tzinfo=shop.tz) + timedelta(minutes=choice.start_min)
    left = start - now
    booking = storage.add(NewBooking(
        user_id=user.id, client_name=choice.name, username=user.username, phone=choice.phone,
        service_id=choice.service_id, master_id=choice.master_id, day=choice.day,
        start_min=choice.start_min, duration=duration, price=service.price,
        # не напоминаем о том, что человек только что сам выбрал
        reminded_day=left <= timedelta(hours=24), reminded_soon=left <= timedelta(hours=2),
    ))
    storage.save_user(user.id, user.full_name, user.username)
    await message.answer(texts.confirmed(shop, booking, now.date()),
                         reply_markup=menu_for(user, shop, storage, settings))
    await notify_admins(bot, settings, texts.admin_new(shop, booking, now.date()), demo_user=user.id)


@router.message(F.text == MY)
async def my_bookings(message: Message, shop: Shop, storage: Storage, settings: Settings) -> None:
    user, now = message.from_user, shop_now(shop)
    today = now.date()
    upcoming = [b for b in storage.between(today, today + timedelta(days=60), user_id=user.id)
                if b.day > today or b.start_min >= now.hour * 60 + now.minute]
    if not upcoming:
        await message.answer("Записей пока нет. Нажмите <b>«📅 Записаться»</b> внизу 👇",
                             reply_markup=menu_for(user, shop, storage, settings))
        return
    body = "\n\n".join(f"<b>#{b.id}</b>\n{texts.booking_card(shop, b, today)}" for b in upcoming)
    await message.answer(f"<b>🗓 Ваши записи</b>\n\n{body}", reply_markup=cancel_buttons(upcoming, "my"))


@router.callback_query(F.data.startswith("my:"))
async def cancel_mine(call: CallbackQuery, bot: Bot, shop: Shop, storage: Storage, settings: Settings) -> None:
    booking = storage.get(int(call.data.split(":")[1]))
    if booking is None or booking.user_id != call.from_user.id or not storage.cancel(booking.id):
        await call.answer("Эта запись уже отменена", show_alert=True)
        return
    today = shop_now(shop).date()
    await call.answer("Запись отменена")
    await call.message.answer(f"Запись #{booking.id} отменена. Будем ждать в другой раз!\n\n"
                              f"{texts.booking_card(shop, booking, today)}",
                              reply_markup=menu_for(call.from_user, shop, storage, settings))
    await notify_admins(bot, settings, f"🚫 <b>Клиент отменил запись #{booking.id}</b>\n\n"
                        f"{texts.admin_line(shop, booking)}\n{texts.when(booking, today)}",
                        demo_user=call.from_user.id)


@router.message(F.text == ABOUT)
async def about(message: Message, shop: Shop, storage: Storage, settings: Settings) -> None:
    markup = None
    if shop.site:
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🌐 Сайт", url=shop.site)]])
    await message.answer(texts.about(shop), reply_markup=markup, disable_web_page_preview=True)


@router.message()
async def fallback(message: Message, shop: Shop, storage: Storage, settings: Settings) -> None:
    await message.answer("Чтобы записаться, нажмите <b>«📅 Записаться»</b> внизу 👇",
                         reply_markup=menu_for(message.from_user, shop, storage, settings))
