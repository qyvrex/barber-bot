"""Собираем бота целиком и прогоняем через него настоящие апдейты (без сети)."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import Chat, Message, Update, User, WebAppData

from bot.config import Settings
from bot.__main__ import build_dispatcher
from bot.shop import load_shop
from bot.storage import Storage

SHOP = load_shop(Path(__file__).resolve().parent.parent / "shop.yaml")
USER = User(id=42, is_bot=False, first_name="Иван", username="ivan")
ADMIN = 7


class FakeSession(BaseSession):
    """Вместо Telegram API: запоминает вызовы и отвечает правдоподобным сообщением."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod] = []

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        chat_id = getattr(method, "chat_id", USER.id)
        return Message(message_id=len(self.calls), date=datetime.now(), chat=Chat(id=chat_id, type="private"),
                       text=getattr(method, "text", None))

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def close(self) -> None:
        pass


@pytest.fixture(scope="module")
def dispatcher():
    # роутеры — модульные объекты, их можно подключить к диспетчеру только один раз
    settings = Settings(bot_token="1:x", admin_ids=str(ADMIN), demo_mode=True)
    return build_dispatcher(settings, SHOP, Storage(":memory:"))  # тот же код, что в боте


@pytest.fixture
def env(dispatcher):
    db = Storage(":memory:")
    dispatcher["db"] = db
    session = FakeSession()
    yield Bot("1:x", session=session), dispatcher, db, session
    db.close()


def update(**message_fields) -> Update:
    msg = Message(message_id=1, date=datetime.now(), chat=Chat(id=USER.id, type="private"),
                  from_user=USER, **message_fields)
    return Update(update_id=1, message=msg)


def texts_to(session: FakeSession, chat_id: int) -> list[str]:
    return [c.text for c in session.calls if getattr(c, "chat_id", None) == chat_id and getattr(c, "text", None)]


def test_settings_reject_username_instead_of_id():
    with pytest.raises(ValueError, match="userinfobot"):
        Settings(bot_token="1:x", admin_ids="@someone")


async def test_start_replies_with_greeting_and_menu(env):
    bot, dp, db, session = env
    await dp.feed_update(bot, update(text="/start"))
    assert "Записаться" in texts_to(session, USER.id)[0]
    assert db.user_ids() == [USER.id]


async def test_booking_via_mini_app_saves_and_notifies_admin(env):
    bot, dp, db, session = env
    day = (datetime.now(SHOP.tz) + timedelta(days=2)).date()
    data = json.dumps({"s": "cut", "m": "ilya", "d": day.isoformat(), "t": "12:00", "n": "Иван", "p": ""})
    await dp.feed_update(bot, update(web_app_data=WebAppData(data=data, button_text="📅 Записаться")))
    assert db.busy("ilya", day) == [(720, 780)]
    assert "Вы записаны" in texts_to(session, USER.id)[0]
    assert any("Новая запись" in t for t in texts_to(session, ADMIN))


async def test_my_bookings_and_admin_panel_open_in_demo(env):
    bot, dp, db, session = env
    await dp.feed_update(bot, update(text="🗓 Мои записи"))
    await dp.feed_update(bot, update(text="/admin"))
    sent = texts_to(session, USER.id)
    assert "Записей пока нет" in sent[0]
    assert "Админка (демо)" in sent[1]


async def test_start_link_from_site_attaches_booking_to_telegram(env):
    from bot.storage import SITE_USER, NewBooking
    bot, dp, db, session = env
    day = (datetime.now(SHOP.tz) + timedelta(days=2)).date()
    db.add(NewBooking(user_id=SITE_USER, client_name="Иван", username=None, phone="+375291234567",
                      service_id="cut", master_id="ilya", day=day, start_min=720, duration=60, price=1500,
                      source="site", claim_token="abc123"))
    await dp.feed_update(bot, update(text="/start wabc123"))
    assert "привязана" in texts_to(session, USER.id)[0]
    assert [b.user_id for b in db.between(day, day)] == [USER.id]


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)  # база в том виде, в каком она лежит на сервере сейчас
    con.executescript("CREATE TABLE bookings (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                      "client_name TEXT NOT NULL, username TEXT, phone TEXT, service_id TEXT NOT NULL, "
                      "master_id TEXT NOT NULL, day TEXT NOT NULL, start_min INTEGER NOT NULL, "
                      "duration INTEGER NOT NULL, price INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'active', "
                      "reminded_day INTEGER NOT NULL DEFAULT 0, reminded_soon INTEGER NOT NULL DEFAULT 0, "
                      "created_at TEXT NOT NULL);"
                      "INSERT INTO bookings(user_id, client_name, service_id, master_id, day, start_min, duration, "
                      "price, created_at) VALUES (5, 'Старый', 'cut', 'ilya', '2026-12-20', 600, 60, 1500, 'x');")
    con.close()
    db = Storage(path)
    old = db.get(1)
    assert old.source == "bot" and old.has_telegram
    db.close()
