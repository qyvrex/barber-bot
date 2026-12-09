from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
                           ReplyKeyboardMarkup, WebAppInfo)

from bot.storage import Booking

BOOK = "📅 Записаться"
MY = "🗓 Мои записи"
ABOUT = "💈 О барбершопе"


def main_menu(webapp_link: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BOOK, web_app=WebAppInfo(url=webapp_link))],
            [KeyboardButton(text=MY), KeyboardButton(text=ABOUT)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def cancel_buttons(bookings: list[Booking], prefix: str) -> InlineKeyboardMarkup | None:
    if not bookings:
        return None
    rows = [[InlineKeyboardButton(text=f"❌ Отменить #{b.id}", callback_data=f"{prefix}:{b.id}")]
            for b in bookings[:10]]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_menu() -> InlineKeyboardMarkup:
    b = InlineKeyboardButton
    return InlineKeyboardMarkup(inline_keyboard=[
        [b(text="📋 Сегодня", callback_data="adm:day:0"), b(text="📋 Завтра", callback_data="adm:day:1")],
        [b(text="🗓 Неделя", callback_data="adm:week"), b(text="📊 Статистика", callback_data="adm:stats")],
        [b(text="📣 Рассылка", callback_data="adm:broadcast")],
    ])


def confirm_broadcast() -> InlineKeyboardMarkup:
    b = InlineKeyboardButton
    return InlineKeyboardMarkup(inline_keyboard=[
        [b(text="✅ Отправить", callback_data="adm:send"), b(text="Отмена", callback_data="adm:drop")],
    ])
