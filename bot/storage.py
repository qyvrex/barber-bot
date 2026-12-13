"""Записи и клиенты в SQLite. Один процесс бота — одно соединение."""
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from bot.slots import Interval

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    username   TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bookings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    client_name   TEXT NOT NULL,
    username      TEXT,
    phone         TEXT,
    service_id    TEXT NOT NULL,
    master_id     TEXT NOT NULL,
    day           TEXT NOT NULL,
    start_min     INTEGER NOT NULL,
    duration      INTEGER NOT NULL,
    price         INTEGER NOT NULL,
    status        TEXT NOT NULL DEFAULT 'active',
    reminded_day  INTEGER NOT NULL DEFAULT 0,
    reminded_soon INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bookings_day ON bookings(day, status);
CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id, status);
"""
# Колонки, добавленные позже: в старой базе на сервере их создаёт _migrate.
LATER_COLUMNS = {
    "source": "TEXT NOT NULL DEFAULT 'bot'",   # bot — из Telegram, site — с сайта
    "claim_token": "TEXT",                     # ссылка «напоминать в Telegram» для записи с сайта
}
SITE_USER = 0  # user_id записи с сайта, пока клиент не привязал её к Telegram


@dataclass(frozen=True)
class Booking:
    id: int
    user_id: int
    client_name: str
    username: str | None
    phone: str | None
    service_id: str
    master_id: str
    day: date
    start_min: int
    duration: int
    price: int
    status: str
    reminded_day: bool
    reminded_soon: bool
    source: str = "bot"

    @property
    def from_site(self) -> bool:
        return self.source == "site"

    @property
    def has_telegram(self) -> bool:
        return self.user_id != SITE_USER

    @property
    def interval(self) -> Interval:
        return (self.start_min, self.start_min + self.duration)


@dataclass(frozen=True)
class NewBooking:
    user_id: int
    client_name: str
    username: str | None
    phone: str | None
    service_id: str
    master_id: str
    day: date
    start_min: int
    duration: int
    price: int
    reminded_day: bool = False
    reminded_soon: bool = False
    source: str = "bot"
    claim_token: str | None = None


def _row(r: sqlite3.Row) -> Booking:
    return Booking(
        id=r["id"], user_id=r["user_id"], client_name=r["client_name"], username=r["username"],
        phone=r["phone"], service_id=r["service_id"], master_id=r["master_id"],
        day=date.fromisoformat(r["day"]), start_min=r["start_min"], duration=r["duration"],
        price=r["price"], status=r["status"],
        reminded_day=bool(r["reminded_day"]), reminded_soon=bool(r["reminded_soon"]),
        source=r["source"],
    )


class Storage:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path))
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        have = {r["name"] for r in self._db.execute("PRAGMA table_info(bookings)")}
        for name, ddl in LATER_COLUMNS.items():
            if name not in have:
                self._db.execute(f"ALTER TABLE bookings ADD COLUMN {name} {ddl}")
        self._db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_claim ON bookings(claim_token)")
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    # --- клиенты ---
    def save_user(self, user_id: int, name: str, username: str | None) -> None:
        self._db.execute(
            "INSERT INTO users(user_id, name, username, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET name = excluded.name, username = excluded.username",
            (user_id, name, username, datetime.now().isoformat(timespec="seconds")),
        )
        self._db.commit()

    def user_ids(self) -> list[int]:
        return [r[0] for r in self._db.execute("SELECT user_id FROM users")]

    # --- записи ---
    def add(self, b: NewBooking) -> Booking:
        cur = self._db.execute(
            "INSERT INTO bookings(user_id, client_name, username, phone, service_id, master_id, day, "
            "start_min, duration, price, reminded_day, reminded_soon, source, claim_token, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (b.user_id, b.client_name, b.username, b.phone, b.service_id, b.master_id,
             b.day.isoformat(), b.start_min, b.duration, b.price, int(b.reminded_day),
             int(b.reminded_soon), b.source, b.claim_token, datetime.now().isoformat(timespec="seconds")),
        )
        self._db.commit()
        booking = self.get(cur.lastrowid)
        assert booking is not None
        return booking

    def get(self, booking_id: int) -> Booking | None:
        r = self._db.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        return _row(r) if r else None

    def claim(self, token: str, user_id: int, username: str | None) -> Booking | None:
        """Привязывает запись с сайта к Telegram-аккаунту. Токен одноразовый."""
        row = self._db.execute(
            "SELECT id FROM bookings WHERE claim_token = ? AND user_id = ? AND status = 'active'",
            (token, SITE_USER),
        ).fetchone()
        if row is None:
            return None
        self._db.execute(
            "UPDATE bookings SET user_id = ?, username = ?, claim_token = NULL WHERE id = ?",
            (user_id, username, row["id"]),
        )
        self._db.commit()
        return self.get(row["id"])

    def cancel(self, booking_id: int) -> bool:
        cur = self._db.execute(
            "UPDATE bookings SET status = 'cancelled' WHERE id = ? AND status = 'active'", (booking_id,)
        )
        self._db.commit()
        return cur.rowcount == 1

    def busy(self, master_id: str, day: date) -> list[Interval]:
        rows = self._db.execute(
            "SELECT start_min, duration FROM bookings WHERE master_id = ? AND day = ? AND status = 'active'",
            (master_id, day.isoformat()),
        )
        return [(r[0], r[0] + r[1]) for r in rows]

    def between(self, first: date, last: date, user_id: int | None = None) -> list[Booking]:
        """Активные записи с first по last включительно, по времени. user_id — только записи клиента."""
        sql = "SELECT * FROM bookings WHERE status = 'active' AND day BETWEEN ? AND ?"
        args: list = [first.isoformat(), last.isoformat()]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        rows = self._db.execute(sql + " ORDER BY day, start_min", args)
        return [_row(r) for r in rows]

    def mark_reminded(self, booking_id: int, *, day: bool = False, soon: bool = False) -> None:
        if day:
            self._db.execute("UPDATE bookings SET reminded_day = 1 WHERE id = ?", (booking_id,))
        if soon:
            self._db.execute("UPDATE bookings SET reminded_soon = 1 WHERE id = ?", (booking_id,))
        self._db.commit()
