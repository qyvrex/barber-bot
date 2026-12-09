"""Общие помощники для хендлеров."""
from datetime import datetime

from aiogram.filters import Filter
from aiogram.types import CallbackQuery, Message, User

from bot.config import Settings
from bot.keyboards import main_menu
from bot.shop import Shop
from bot.storage import Storage
from bot.webapp import build_payload, webapp_link


def shop_now(shop: Shop) -> datetime:
    return datetime.now(shop.tz).replace(second=0, microsecond=0)


def menu_for(user: User, shop: Shop, storage: Storage, settings: Settings):
    """Нижнее меню со свежей ссылкой на Mini App (в ссылке — актуальное занятое время)."""
    payload = build_payload(shop, storage, shop_now(shop), user.first_name)
    return main_menu(webapp_link(settings.webapp_url, payload))


def is_admin(user_id: int, settings: Settings) -> bool:
    return user_id in settings.admins


def scope(user_id: int, settings: Settings) -> int | None:
    """Чьи записи видно в админке: все — настоящему админу, только свои — гостю в демо-режиме."""
    return None if is_admin(user_id, settings) else user_id


class AdminAccess(Filter):
    async def __call__(self, event: Message | CallbackQuery, settings: Settings) -> bool:
        return event.from_user is not None and (is_admin(event.from_user.id, settings) or settings.demo_mode)
