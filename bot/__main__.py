"""Точка входа: python -m bot"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from bot import reminders
from bot.config import load_settings
from bot.handlers import ROUTERS
from bot.shop import load_shop
from bot.storage import Storage


async def main() -> None:
    settings = load_settings()
    logging.basicConfig(level=settings.log_level,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    shop = load_shop(settings.shop_path)
    storage = Storage(settings.db_path)

    bot = Bot(settings.bot_token.get_secret_value(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(settings=settings, shop=shop, storage=storage)
    dp.include_routers(*ROUTERS)

    await bot.set_my_commands([
        BotCommand(command="start", description="Записаться"),
        BotCommand(command="admin", description="Админка (в демо доступна всем)"),
    ])
    await bot.delete_webhook(drop_pending_updates=True)
    task = asyncio.create_task(reminders.run(bot, shop, storage))
    try:
        await dp.start_polling(bot)
    finally:
        task.cancel()
        storage.close()


if __name__ == "__main__":
    asyncio.run(main())
