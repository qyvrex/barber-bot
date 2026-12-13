"""Точка входа: python -m bot"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from bot import api, reminders
from bot.config import Settings, load_settings
from bot.handlers import ROUTERS
from bot.shop import Shop, load_shop
from bot.storage import Storage


def build_dispatcher(settings: Settings, shop: Shop, db: Storage) -> Dispatcher:
    # имя "storage" aiogram занимает под FSM, поэтому база записей передаётся как db
    dp = Dispatcher(settings=settings, shop=shop, db=db)
    dp.include_routers(*ROUTERS)
    return dp


async def main() -> None:
    settings = load_settings()
    logging.basicConfig(level=settings.log_level,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    shop = load_shop(settings.shop_path)
    storage = Storage(settings.db_path)

    bot = Bot(settings.bot_token.get_secret_value(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(settings, shop, storage)

    await bot.set_my_commands([
        BotCommand(command="start", description="Записаться"),
        BotCommand(command="admin", description="Админка (в демо доступна всем)"),
    ])
    await bot.delete_webhook(drop_pending_updates=True)
    task = asyncio.create_task(reminders.run(bot, shop, storage))
    runner = None
    if settings.api_port:
        me = await bot.get_me()
        app = api.build_app(shop, storage, settings, bot, me.username or "")
        runner = await api.start(app, settings.api_host, settings.api_port)
    try:
        await dp.start_polling(bot)
    finally:
        task.cancel()
        if runner is not None:
            await runner.cleanup()
        storage.close()


if __name__ == "__main__":
    asyncio.run(main())
