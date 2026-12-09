import base64
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from bot import texts
from bot.reminders import due
from bot.shop import Shop, load_shop
from bot.slots import earliest_for, free_starts, open_days
from bot.storage import NewBooking, Storage
from bot.webapp import BadChoice, Choice, build_payload, check_free, parse_choice, webapp_link

ROOT = Path(__file__).resolve().parent.parent
SHOP = load_shop(ROOT / "shop.yaml")
TZ = SHOP.tz
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=TZ)  # среда, 12:00


@pytest.fixture
def storage():
    s = Storage(":memory:")
    yield s
    s.close()


def book(storage, day=date(2026, 12, 10), start=600, master="artem", service="cut", user=1, **kw):
    svc = SHOP.service(service)
    return storage.add(NewBooking(user_id=user, client_name="Иван", username="ivan", phone=None,
                                  service_id=service, master_id=master, day=day, start_min=start,
                                  duration=svc.minutes, price=svc.price, **kw))


def choice_json(**over):
    data = {"s": "cut", "m": "artem", "d": "2026-12-10", "t": "10:00", "n": "Иван", "p": "+7 900 123-45-67"}
    return json.dumps({**data, **over})


# --- shop.yaml ---
def test_shop_yaml_is_valid_and_masters_have_known_services():
    assert SHOP.services and SHOP.masters
    assert SHOP.master("mark").does("cut") and not SHOP.master("mark").does("shave")


def test_shop_rejects_unknown_service_for_master():
    raw = {"name": "x", "hours": {"open": "10:00", "close": "20:00"},
           "services": [{"id": "a", "title": "A", "price": 1, "minutes": 30}],
           "masters": [{"id": "m", "name": "M", "services": ["nope"]}]}
    with pytest.raises(ValueError):
        Shop.model_validate(raw)


# --- slots ---
def test_free_starts_skips_busy_and_respects_closing_time():
    starts = free_starts(SHOP, 60, busy=[(600, 660)])
    assert 600 not in starts and 570 not in starts  # 9:30 вне часов, 10:00 занято
    assert 630 not in starts  # пересекается с 10:00–11:00
    assert 660 in starts
    assert starts[-1] == SHOP.hours.close_min - 60


def test_earliest_only_applies_today_and_adds_lead_time():
    assert earliest_for(SHOP, NOW.date(), NOW) == 12 * 60 + SHOP.hours.lead_minutes
    assert earliest_for(SHOP, NOW.date() + timedelta(days=1), NOW) is None


def test_open_days_skips_days_off():
    shop = SHOP.model_copy(update={"hours": SHOP.hours.model_copy(update={"days_off": [6]})})
    days = open_days(shop, NOW.date())
    assert all(d.weekday() != 6 for d in days)
    assert len(days) < SHOP.hours.horizon_days


# --- storage ---
def test_storage_busy_ignores_cancelled(storage):
    b = book(storage)
    assert storage.busy("artem", b.day) == [(600, 660)]
    assert storage.cancel(b.id) and not storage.cancel(b.id)
    assert storage.busy("artem", b.day) == []


def test_between_filters_by_user_and_sorts(storage):
    book(storage, start=720, user=1)
    book(storage, start=600, user=2, master="ilya")
    book(storage, start=660, user=1, master="mark")
    mine = storage.between(date(2026, 12, 10), date(2026, 12, 10), user_id=1)
    assert [b.start_min for b in mine] == [660, 720]


# --- Mini App ---
def test_payload_roundtrips_through_link(storage):
    book(storage)
    payload = build_payload(SHOP, storage, NOW, "Иван")
    link = webapp_link("https://example.com/app/", payload)
    raw = link.split("?d=", 1)[1]
    decoded = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    assert decoded["busy"]["artem"] == {"2026-12-10": [[600, 660]]}
    assert decoded["days"][0] == "2026-12-09" and decoded["tz"] == 180
    assert len(link) < 4000  # ссылка не должна раздуваться


def test_parse_choice_reads_valid_data():
    c = parse_choice(choice_json())
    assert c == Choice("cut", "artem", date(2026, 12, 10), 600, "Иван", "+7 900 123-45-67")


@pytest.mark.parametrize("raw", ["not json", choice_json(n=""), choice_json(p="call me"), choice_json(d="2026-13-40")])
def test_parse_choice_rejects_garbage(raw):
    with pytest.raises(BadChoice):
        parse_choice(raw)


def test_check_free_accepts_free_slot(storage):
    assert check_free(SHOP, storage, parse_choice(choice_json()), NOW) == 60


def test_check_free_rejects_taken_slot(storage):
    book(storage, start=630)
    with pytest.raises(BadChoice, match="заняли"):
        check_free(SHOP, storage, parse_choice(choice_json()), NOW)


def test_check_free_rejects_master_without_service(storage):
    with pytest.raises(BadChoice):
        check_free(SHOP, storage, parse_choice(choice_json(m="mark", s="shave")), NOW)


def test_check_free_rejects_past_time_today(storage):
    with pytest.raises(BadChoice):
        check_free(SHOP, storage, parse_choice(choice_json(d="2026-12-09", t="12:00")), NOW)


def test_check_free_rejects_day_outside_horizon(storage):
    far = (NOW.date() + timedelta(days=SHOP.hours.horizon_days + 1)).isoformat()
    with pytest.raises(BadChoice):
        check_free(SHOP, storage, parse_choice(choice_json(d=far)), NOW)


# --- reminders ---
def test_reminders_day_before_then_soon(storage):
    b = book(storage, day=date(2026, 12, 10), start=11 * 60)  # завтра в 11:00
    assert due(SHOP, [b], NOW) == [(b, False)]
    storage.mark_reminded(b.id, day=True)
    b = storage.get(b.id)
    assert due(SHOP, [b], NOW) == []
    later = datetime(2026, 12, 10, 9, 30, tzinfo=TZ)
    assert due(SHOP, [b], later) == [(b, True)]


def test_no_reminders_for_past_bookings(storage):
    b = book(storage, day=date(2026, 12, 9), start=10 * 60)
    assert due(SHOP, [b], NOW) == []


# --- texts ---
def test_texts_escape_client_input(storage):
    b = storage.add(NewBooking(user_id=1, client_name="<b>x</b>", username=None, phone=None,
                               service_id="cut", master_id="artem", day=date(2026, 12, 10),
                               start_min=600, duration=60, price=1500))
    assert "&lt;b&gt;" in texts.admin_new(SHOP, b, NOW.date())
    assert texts.human_day(date(2026, 12, 10), NOW.date()) == "завтра, 10 декабря, чт"
