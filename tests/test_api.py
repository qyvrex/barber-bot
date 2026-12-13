"""API записи с сайта: настоящий aiohttp-сервер в тесте, Telegram подменён FakeSession."""
from datetime import datetime, timedelta

import pytest
from aiogram import Bot
from aiohttp.test_utils import TestClient, TestServer

from bot.api import RateLimiter, build_app
from bot.config import Settings
from bot.storage import SITE_USER, Storage
from tests.test_bot_wiring import ADMIN, SHOP, FakeSession, texts_to

ORIGIN = "https://qyvrex.github.io"
DAY = (datetime.now(SHOP.tz) + timedelta(days=3)).date().isoformat()


def body(**over):
    return {"s": "cut", "m": "ilya", "d": DAY, "t": "12:00", "n": "Анна", "p": "+375 29 123-45-67", **over}


@pytest.fixture
async def api():
    db, session = Storage(":memory:"), FakeSession()
    settings = Settings(bot_token="1:x", admin_ids=str(ADMIN), site_origins=ORIGIN)
    client = TestClient(TestServer(build_app(SHOP, db, settings, Bot("1:x", session=session), "demo_bot")))
    await client.start_server()
    yield client, db, session
    await client.close()
    db.close()


async def post(client, data, origin=ORIGIN):
    resp = await client.post("/api/book", json=data, headers={"Origin": origin})
    return resp.status, await resp.json()


async def test_slots_return_shop_data_for_allowed_origin(api):
    client, _, _ = api
    resp = await client.get("/api/slots", headers={"Origin": ORIGIN})
    data = (await resp.json())["data"]
    assert resp.status == 200
    assert resp.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert data["bot"] == "demo_bot" and data["services"][0][0] == "cut"


async def test_booking_from_site_saves_notifies_admin_and_gives_telegram_link(api):
    client, db, session = api
    status, resp = await post(client, body())
    assert status == 201, resp
    booking = db.get(resp["data"]["id"])
    assert booking.from_site and booking.user_id == SITE_USER and booking.phone
    assert resp["data"]["telegram"].startswith("https://t.me/demo_bot?start=w")
    assert any("с сайта" in t for t in texts_to(session, ADMIN))


async def test_same_slot_cannot_be_booked_twice(api):
    client, _, _ = api
    assert (await post(client, body()))[0] == 201
    status, resp = await post(client, body(n="Пётр"))
    assert status == 409 and "заняли" in resp["error"]


async def test_phone_is_required_on_site(api):
    client, db, _ = api
    status, resp = await post(client, body(p=""))
    assert status == 400 and "телефон" in resp["error"].lower()
    assert db.busy("ilya", datetime.fromisoformat(DAY).date()) == []


async def test_foreign_origin_and_honeypot_are_rejected(api):
    client, db, _ = api
    assert (await post(client, body(), origin="https://evil.example"))[0] == 403
    assert (await post(client, body(w="http://spam")))[0] == 400
    assert db.busy("ilya", datetime.fromisoformat(DAY).date()) == []


async def test_garbage_body_gets_clear_error(api):
    client, _, _ = api
    resp = await client.post("/api/book", data="{not json", headers={"Origin": ORIGIN})
    assert resp.status == 400 and not (await resp.json())["ok"]


def test_rate_limiter_blocks_after_limit_and_recovers():
    now = [0.0]
    limiter = RateLimiter(2, 60, clock=lambda: now[0])
    assert limiter.allow("ip") and limiter.allow("ip") and not limiter.allow("ip")
    assert limiter.allow("other")
    now[0] = 61
    assert limiter.allow("ip")


def test_claim_links_site_booking_to_telegram_once():
    from bot.storage import NewBooking
    db = Storage(":memory:")
    b = db.add(NewBooking(user_id=SITE_USER, client_name="Анна", username=None, phone="+375291234567",
                          service_id="cut", master_id="ilya", day=datetime.now().date(), start_min=720,
                          duration=60, price=1500, source="site", claim_token="tok"))
    claimed = db.claim("tok", 42, "anna")
    assert claimed.id == b.id and claimed.user_id == 42 and claimed.has_telegram
    assert db.claim("tok", 43, "other") is None  # второй раз токен не сработает
    db.close()


def test_no_reminders_for_site_booking_without_telegram():
    from datetime import time as dtime
    from bot.reminders import due
    from bot.storage import NewBooking
    db = Storage(":memory:")
    now = datetime.combine(datetime.now(SHOP.tz).date(), dtime(10, 0), tzinfo=SHOP.tz)
    common = dict(client_name="Анна", username=None, phone="+375291234567", service_id="cut", master_id="ilya",
                  day=now.date(), duration=60, price=1500)
    db.add(NewBooking(user_id=SITE_USER, start_min=11 * 60, source="site", claim_token="t1", **common))
    db.add(NewBooking(user_id=42, start_min=11 * 60 + 30, **common))
    assert [b.user_id for b, _ in due(SHOP, db.between(now.date(), now.date()), now)] == [42]
    db.close()
