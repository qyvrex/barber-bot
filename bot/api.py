"""HTTP API для записи с сайта. Работает в том же процессе, что и бот, с той же базой.

GET  /api/slots  — услуги, мастера, часы и занятое время (тот же формат, что получает Mini App)
POST /api/book   — записаться: {s, m, d, t, n, p}; телефон обязателен, ведь Telegram у клиента может не быть

Слушает только 127.0.0.1. Наружу по HTTPS его отдаёт Caddy (deploy/Caddyfile).
"""
import ipaddress
import json
import logging
import secrets
import time
from collections import defaultdict, deque

from aiogram import Bot
from aiohttp import web

from bot import texts
from bot.common import shop_now
from bot.config import Settings
from bot.handlers.client import notify_admins
from bot.shop import Shop
from bot.storage import SITE_USER, Storage
from bot.webapp import BadChoice, build_payload, create_booking, parse_choice

log = logging.getLogger(__name__)

MAX_BODY = 4 * 1024
BOOKINGS_PER_HOUR = 5     # с одного IP: защита от спама записями
READS_PER_MINUTE = 60

SHOP_KEY = web.AppKey("shop", Shop)
DB_KEY = web.AppKey("db", Storage)
SETTINGS_KEY = web.AppKey("settings", Settings)
BOT_KEY = web.AppKey("bot", Bot)
BOT_NAME_KEY = web.AppKey("bot_username", str)
LIMITS_KEY = web.AppKey("limits", dict)


class RateLimiter:
    """Скользящее окно в памяти: не больше limit событий за window секунд с одного ключа."""

    def __init__(self, limit: int, window: float, clock=time.monotonic) -> None:
        self.limit, self.window, self._clock = limit, window, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = self._clock()
        hits = self._hits[key]
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        if len(self._hits) > 10_000:  # не даём словарю расти бесконечно
            self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v})
        return True


def client_ip(request: web.Request) -> str:
    """За Caddy настоящий адрес в X-Forwarded-For. Заголовку верим, только если запрос пришёл с localhost."""
    remote = request.remote or ""
    try:
        local = ipaddress.ip_address(remote).is_loopback
    except ValueError:
        local = False
    forwarded = request.headers.get("X-Forwarded-For", "")
    if local and forwarded:
        return forwarded.split(",")[0].strip()
    return remote


def ok(data: dict, status: int = 200) -> web.Response:
    return web.json_response({"ok": True, "data": data}, status=status)


def fail(message: str, status: int) -> web.Response:
    return web.json_response({"ok": False, "error": message}, status=status)


@web.middleware
async def cors(request: web.Request, handler) -> web.StreamResponse:
    """Запросы принимаем только с нашего сайта (браузер проверяет это по CORS)."""
    origin = request.headers.get("Origin", "").rstrip("/")
    allowed = origin in request.app[SETTINGS_KEY].origins
    if request.method == "OPTIONS":
        response: web.StreamResponse = web.Response(status=204 if allowed else 403)
    elif request.method == "POST" and not allowed:
        response = fail("Запись возможна только с сайта барбершопа.", 403)
    else:
        try:
            response = await handler(request)
        except web.HTTPException as e:
            response = fail(e.reason or "Ошибка запроса", e.status)
    if allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Max-Age"] = "3600"
        response.headers["Vary"] = "Origin"
    response.headers["Cache-Control"] = "no-store"
    return response


async def health(request: web.Request) -> web.Response:
    return ok({"status": "up"})


async def slots(request: web.Request) -> web.Response:
    if not request.app[LIMITS_KEY]["read"].allow(client_ip(request)):
        return fail("Слишком много запросов. Подождите минуту.", 429)
    shop, db = request.app[SHOP_KEY], request.app[DB_KEY]
    payload = build_payload(shop, db, shop_now(shop), user_name="")
    return ok({**payload, "bot": request.app[BOT_NAME_KEY]})


async def book(request: web.Request) -> web.Response:
    app = request.app
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return fail("Не получилось прочитать запись. Обновите страницу.", 400)
    if not isinstance(body, dict):
        return fail("Не получилось прочитать запись. Обновите страницу.", 400)
    if body.get("w"):  # скрытое поле: человек его не видит, а спам-боты заполняют
        return fail("Не получилось записаться.", 400)
    if not app[LIMITS_KEY]["book"].allow(client_ip(request)):
        return fail("Слишком много записей с этого устройства. Позвоните нам или напишите в Telegram.", 429)

    shop, db, settings = app[SHOP_KEY], app[DB_KEY], app[SETTINGS_KEY]
    now = shop_now(shop)
    token = secrets.token_urlsafe(12)
    try:
        choice = parse_choice(json.dumps(body))
        if not choice.phone:
            raise BadChoice("Оставьте телефон: по нему мастер свяжется, если что-то изменится.")
        booking = create_booking(shop, db, choice, now, user_id=SITE_USER, username=None,
                                 source="site", claim_token=token)
    except BadChoice as e:
        return fail(str(e), 409 if "заняли" in str(e) else 400)

    log.info("Запись с сайта #%s", booking.id)
    try:
        await notify_admins(app[BOT_KEY], settings, texts.admin_new(shop, booking, now.date()))
    except Exception:  # запись уже сохранена, уведомление не должно её ломать
        log.exception("Не удалось уведомить о записи с сайта #%s", booking.id)

    service, master = shop.service(booking.service_id), shop.master(booking.master_id)
    return ok({
        "id": booking.id,
        "service": service.title,
        "master": master.name,
        "when": texts.when(booking, now.date()),
        "telegram": f"https://t.me/{app[BOT_NAME_KEY]}?start=w{token}",
    }, status=201)


def build_app(shop: Shop, db: Storage, settings: Settings, bot: Bot, bot_username: str) -> web.Application:
    app = web.Application(client_max_size=MAX_BODY, middlewares=[cors])
    app[SHOP_KEY], app[DB_KEY], app[SETTINGS_KEY] = shop, db, settings
    app[BOT_KEY], app[BOT_NAME_KEY] = bot, bot_username
    app[LIMITS_KEY] = {"book": RateLimiter(BOOKINGS_PER_HOUR, 3600), "read": RateLimiter(READS_PER_MINUTE, 60)}
    app.router.add_get("/api/health", health)
    app.router.add_get("/api/slots", slots)
    app.router.add_post("/api/book", book)
    app.router.add_route("OPTIONS", "/api/{tail:.*}", health)  # ответ на preflight собирает middleware
    return app


async def start(app: web.Application, host: str, port: int) -> web.AppRunner:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    log.info("API записи с сайта: http://%s:%s/api", host, port)
    return runner
