"""Клиентская часть: приветствие, запись через Mini App, мои записи, отмена."""
import logging
from datetime import timedelta

from aiogram import Bot, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import texts
from bot.common import is_admin, menu_for, shop_now
from bot.config import Settings
from bot.keyboards import ABOUT, MY, cancel_buttons
from bot.shop import Shop
from bot.storage import Storage
from bot.webapp import BadChoice, create_booking, parse_choice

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


@router.message(CommandStart(deep_link=True))
async def start_from_site(message: Message, command: CommandObject, shop: Shop, db: Storage,
                          settings: Settings) -> None:
    """Клиент записался на сайте и нажал «Напоминать в Telegram»: /start w<токен>."""
    user = message.from_user
    db.save_user(user.id, user.full_name, user.username)
    token = (command.args or "")[1:] if (command.args or "").startswith("w") else ""
    booking = db.claim(token, user.id, user.username) if token else None
    menu = menu_for(user, shop, db, settings)
    if booking is None:
        await message.answer(texts.greeting(shop, user.first_name), reply_markup=menu)
        return
    await message.answer("🔔 <b>Запись с сайта привязана</b>\n\n"
                         f"{texts.booking_card(shop, booking, shop_now(shop).date())}\n\n"
                         "Напомню за день и за 2 часа до визита. Отменить можно в «🗓 Мои записи».",
                         reply_markup=menu)


@router.message(CommandStart())
async def start(message: Message, shop: Shop, db: Storage, settings: Settings) -> None:
    user = message.from_user
    db.save_user(user.id, user.full_name, user.username)
    await message.answer(texts.greeting(shop, user.first_name),
                         reply_markup=menu_for(user, shop, db, settings))


@router.message(F.web_app_data)
async def booked(message: Message, bot: Bot, shop: Shop, db: Storage, settings: Settings) -> None:
    user, now = message.from_user, shop_now(shop)
    try:
        booking = create_booking(shop, db, parse_choice(message.web_app_data.data), now,
                                 user_id=user.id, username=user.username)
    except BadChoice as e:
        await message.answer(f"⚠️ {e}", reply_markup=menu_for(user, shop, db, settings))
        return
    db.save_user(user.id, user.full_name, user.username)
    await message.answer(texts.confirmed(shop, booking, now.date()),
                         reply_markup=menu_for(user, shop, db, settings))
    await notify_admins(bot, settings, texts.admin_new(shop, booking, now.date()), demo_user=user.id)


@router.message(F.text == MY)
async def my_bookings(message: Message, shop: Shop, db: Storage, settings: Settings) -> None:
    user, now = message.from_user, shop_now(shop)
    today = now.date()
    upcoming = [b for b in db.between(today, today + timedelta(days=60), user_id=user.id)
                if b.day > today or b.start_min >= now.hour * 60 + now.minute]
    if not upcoming:
        await message.answer("Записей пока нет. Нажмите <b>«📅 Записаться»</b> внизу 👇",
                             reply_markup=menu_for(user, shop, db, settings))
        return
    body = "\n\n".join(f"<b>#{b.id}</b>\n{texts.booking_card(shop, b, today)}" for b in upcoming)
    await message.answer(f"<b>🗓 Ваши записи</b>\n\n{body}", reply_markup=cancel_buttons(upcoming, "my"))


@router.callback_query(F.data.startswith("my:"))
async def cancel_mine(call: CallbackQuery, bot: Bot, shop: Shop, db: Storage, settings: Settings) -> None:
    booking = db.get(int(call.data.split(":")[1]))
    if booking is None or booking.user_id != call.from_user.id or not db.cancel(booking.id):
        await call.answer("Эта запись уже отменена", show_alert=True)
        return
    today = shop_now(shop).date()
    await call.answer("Запись отменена")
    await call.message.answer(f"Запись #{booking.id} отменена. Будем ждать в другой раз!\n\n"
                              f"{texts.booking_card(shop, booking, today)}",
                              reply_markup=menu_for(call.from_user, shop, db, settings))
    await notify_admins(bot, settings, f"🚫 <b>Клиент отменил запись #{booking.id}</b>\n\n"
                        f"{texts.admin_line(shop, booking)}\n{texts.when(booking, today)}",
                        demo_user=call.from_user.id)


@router.message(F.text == ABOUT)
async def about(message: Message, shop: Shop, db: Storage, settings: Settings) -> None:
    markup = None
    if shop.site:
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🌐 Сайт", url=shop.site)]])
    await message.answer(texts.about(shop), reply_markup=markup, disable_web_page_preview=True)


@router.message()
async def fallback(message: Message, shop: Shop, db: Storage, settings: Settings) -> None:
    await message.answer("Чтобы записаться, нажмите <b>«📅 Записаться»</b> внизу 👇",
                         reply_markup=menu_for(message.from_user, shop, db, settings))
