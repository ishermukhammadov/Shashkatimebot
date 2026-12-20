"""Shashka ma'lumotlar bazasi: hozircha SQLite, keyin PostgreSQL'ga o'tkaziladi.

Olmos balansi: users.diamonds keshi; diamond_tx esa har bir o'zgarishning tarixi.
"""

import os
import sqlite3
import time

DB_PATH = os.environ.get("SHASHKA_DB", "shashka.db")
DEFAULT_DIAMONDS = 30
DEFAULT_ELO = 1200


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY,
            diamonds INTEGER NOT NULL,
            elo INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS games (
            id TEXT PRIMARY KEY,
            white_id INTEGER NOT NULL,
            black_id INTEGER NOT NULL,
            stake INTEGER NOT NULL,
            winner_id INTEGER,
            finished_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS diamond_tx (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            delta INTEGER NOT NULL,
            reason TEXT NOT NULL,
            game_id TEXT,
            created_at REAL NOT NULL
        );
        """)


def load_player(uid: int):
    """(olmos, elo) qaytaradi. Foydalanuvchi yo'q bo'lsa, ro'yxatdan o'tish bonusi bilan yaratadi."""
    with _conn() as c:
        row = c.execute("SELECT diamonds, elo FROM users WHERE telegram_id = ?", (uid,)).fetchone()
        if row:
            return row["diamonds"], row["elo"]
        c.execute("INSERT INTO users (telegram_id, diamonds, elo) VALUES (?, ?, ?)",
                  (uid, DEFAULT_DIAMONDS, DEFAULT_ELO))
        c.execute("INSERT INTO diamond_tx (user_id, delta, reason, game_id, created_at) VALUES (?, ?, ?, ?, ?)",
                  (uid, DEFAULT_DIAMONDS, "royxatdan_otish", None, time.time()))
        return DEFAULT_DIAMONDS, DEFAULT_ELO


def save_player(p) -> None:
    with _conn() as c:
        c.execute("UPDATE users SET diamonds = ?, elo = ? WHERE telegram_id = ?",
                  (p.diamonds, p.elo, p.user_id))


def record_game(game) -> None:
    """Tugagan o'yinni va olmos harakatlarini yozadi. Balans save_player orqali yangilanadi."""
    now = time.time()
    winner = game.winner
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO games (id, white_id, black_id, stake, winner_id, finished_at) "
                  "VALUES (?, ?, ?, ?, ?, ?)",
                  (game.id, game.white.user_id, game.black.user_id, game.stake, winner, now))
        if winner is None:
            for uid in (game.white.user_id, game.black.user_id):
                c.execute("INSERT INTO diamond_tx (user_id, delta, reason, game_id, created_at) "
                          "VALUES (?, 0, 'stavka_qaytarish', ?, ?)", (uid, game.id, now))
        else:
            loser = game.black.user_id if winner == game.white.user_id else game.white.user_id
            c.execute("INSERT INTO diamond_tx (user_id, delta, reason, game_id, created_at) "
                      "VALUES (?, ?, 'stavka_yutish', ?, ?)", (winner, game.stake, game.id, now))
            c.execute("INSERT INTO diamond_tx (user_id, delta, reason, game_id, created_at) "
                      "VALUES (?, ?, 'stavka_yutqazish', ?, ?)", (loser, -game.stake, game.id, now))


def balance_from_ledger(uid: int) -> int:
    with _conn() as c:
        row = c.execute("SELECT COALESCE(SUM(delta), 0) AS s FROM diamond_tx WHERE user_id = ?", (uid,)).fetchone()
        return row["s"]


# ---------------- Iqtisod: kunlik bonus va referal ----------------
from datetime import datetime, timedelta, timezone

TASHKENT = timezone(timedelta(hours=5))  # Toshkent: UTC+05:00
DAILY_BONUS = 10
REFERRAL_INVITER_BONUS = 15


def _tashkent_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, TASHKENT).strftime("%Y-%m-%d")


def init_economy() -> None:
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS daily_bonus_claims (
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            amount INTEGER NOT NULL,
            PRIMARY KEY (user_id, day)
        );
        CREATE TABLE IF NOT EXISTS referrals (
            invitee_id INTEGER PRIMARY KEY,
            inviter_id INTEGER NOT NULL,
            created_at REAL NOT NULL
        );
        """)


def _add_diamonds(c, uid: int, delta: int, reason: str, now: float) -> int:
    c.execute("UPDATE users SET diamonds = diamonds + ? WHERE telegram_id = ?", (delta, uid))
    c.execute("INSERT INTO diamond_tx (user_id, delta, reason, game_id, created_at) VALUES (?, ?, ?, NULL, ?)",
              (uid, delta, reason, now))
    row = c.execute("SELECT diamonds FROM users WHERE telegram_id = ?", (uid,)).fetchone()
    return row["diamonds"]


def claim_daily_bonus(uid: int, now: float | None = None):
    """Kuniga bir marta 10 olmos. Toshkent vaqti bilan 00:00 da yangilanadi, to'planmaydi.
    (ok, balans) qaytaradi."""
    now = time.time() if now is None else now
    day = _tashkent_day(now)
    with _conn() as c:
        exists = c.execute("SELECT 1 FROM users WHERE telegram_id = ?", (uid,)).fetchone()
        if not exists:
            return False, 0
        claimed = c.execute("SELECT 1 FROM daily_bonus_claims WHERE user_id = ? AND day = ?",
                            (uid, day)).fetchone()
        if claimed:
            bal = c.execute("SELECT diamonds FROM users WHERE telegram_id = ?", (uid,)).fetchone()["diamonds"]
            return False, bal
        c.execute("INSERT INTO daily_bonus_claims (user_id, day, amount) VALUES (?, ?, ?)",
                  (uid, day, DAILY_BONUS))
        bal = _add_diamonds(c, uid, DAILY_BONUS, "kunlik_bonus", now)
        return True, bal


def apply_referral(invitee_id: int, inviter_id: int, now: float | None = None) -> bool:
    """Har bir Telegram akkaunt uchun bir marta. Taklif qilgan 15 olmos oladi.
    Yangi foydalanuvchining 30 olmosi ro'yxatdan o'tish bonusi sifatida load_player'da beriladi.
    Muvaffaqiyatli bo'lsa True."""
    now = time.time() if now is None else now
    if invitee_id == inviter_id:
        return False
    with _conn() as c:
        if c.execute("SELECT 1 FROM referrals WHERE invitee_id = ?", (invitee_id,)).fetchone():
            return False
        if not c.execute("SELECT 1 FROM users WHERE telegram_id = ?", (inviter_id,)).fetchone():
            return False
        if not c.execute("SELECT 1 FROM users WHERE telegram_id = ?", (invitee_id,)).fetchone():
            return False
        c.execute("INSERT INTO referrals (invitee_id, inviter_id, created_at) VALUES (?, ?, ?)",
                  (invitee_id, inviter_id, now))
        _add_diamonds(c, inviter_id, REFERRAL_INVITER_BONUS, "referal_taklif", now)
        return True


def user_exists(uid: int) -> bool:
    with _conn() as c:
        return c.execute("SELECT 1 FROM users WHERE telegram_id = ?", (uid,)).fetchone() is not None


def get_balance(uid: int) -> int:
    with _conn() as c:
        row = c.execute("SELECT diamonds FROM users WHERE telegram_id = ?", (uid,)).fetchone()
        return row["diamonds"] if row else 0


# ---------------- Ro'yxatdan o'tish (profil) ----------------
import re as _re

REGIONS = [
    "Toshkent shahri", "Toshkent viloyati", "Andijon", "Buxoro", "Farg'ona", "Jizzax",
    "Xorazm", "Namangan", "Navoiy", "Qashqadaryo", "Samarqand", "Sirdaryo", "Surxondaryo",
    "Qoraqalpog'iston Respublikasi",
]
REG_FIELDS = ["first_name", "last_name", "nick", "region", "birth_date"]
MIN_AGE = 18


def init_profiles() -> None:
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS profiles (
            user_id INTEGER PRIMARY KEY,
            step TEXT NOT NULL,
            first_name TEXT, last_name TEXT, nick TEXT UNIQUE,
            region TEXT, birth_date TEXT,
            verified INTEGER NOT NULL DEFAULT 0
        );
        """)


def get_profile(uid: int):
    with _conn() as c:
        row = c.execute("SELECT * FROM profiles WHERE user_id = ?", (uid,)).fetchone()
        return dict(row) if row else None


def is_registered(uid: int) -> bool:
    p = get_profile(uid)
    return bool(p and p["step"] == "done" and p["verified"])


def start_registration(uid: int) -> None:
    with _conn() as c:
        c.execute("INSERT OR IGNORE INTO profiles (user_id, step) VALUES (?, 'first_name')", (uid,))


def set_step(uid: int, field: str, value) -> None:
    """Maydonni yozadi va keyingi qadamga o'tadi."""
    idx = REG_FIELDS.index(field)
    nxt = REG_FIELDS[idx + 1] if idx + 1 < len(REG_FIELDS) else "done"
    with _conn() as c:
        c.execute(f"UPDATE profiles SET {field} = ?, step = ? WHERE user_id = ?", (value, nxt, uid))
        if nxt == "done":
            c.execute("UPDATE profiles SET verified = 1 WHERE user_id = ?", (uid,))


def validate_name(text: str):
    t = text.strip()
    return t.title() if _re.fullmatch(r"[A-Za-zА-Яа-яЁёʻʼ'’`\- ]{2,30}", t) else None


def validate_nick(text: str):
    t = text.strip()
    if not _re.fullmatch(r"[A-Za-z0-9_]{3,20}", t):
        return None
    with _conn() as c:
        taken = c.execute("SELECT 1 FROM profiles WHERE nick = ?", (t,)).fetchone()
    return None if taken else t


def parse_birth(text: str):
    """DD.MM.YYYY -> (iso_sana, yosh). Noto'g'ri bo'lsa (None, None)."""
    from datetime import date
    m = _re.fullmatch(r"\s*(\d{2})\.(\d{2})\.(\d{4})\s*", text)
    if not m:
        return None, None
    try:
        d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None, None
    today = date.today()
    age = today.year - d.year - ((today.month, today.day) < (d.month, d.day))
    return d.isoformat(), age


def daily_bonus_claimed_today(uid: int, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    with _conn() as c:
        return c.execute("SELECT 1 FROM daily_bonus_claims WHERE user_id = ? AND day = ?",
                         (uid, _tashkent_day(now))).fetchone() is not None


def save_profile(uid: int, first: str, last: str, nick: str, region: str, birth_iso: str) -> None:
    """Ro'yxatdan o'tishni bir qadamda saqlaydi (Mini App formasi uchun)."""
    with _conn() as c:
        c.execute("INSERT OR IGNORE INTO profiles (user_id, step) VALUES (?, 'done')", (uid,))
        c.execute("UPDATE profiles SET first_name=?, last_name=?, nick=?, region=?, birth_date=?, "
                  "step='done', verified=1 WHERE user_id=?",
                  (first, last, nick, region, birth_iso, uid))


def birth_age(iso: str):
    from datetime import date
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return None
    today = date.today()
    return today.year - d.year - ((today.month, today.day) < (d.month, d.day))


# ---------------- Reyting va profil statistikasi ----------------
def top_players(limit: int = 100):
    """Olmos bo'yicha reyting (ro'yxatdan o'tganlar orasida)."""
    with _conn() as c:
        rows = c.execute(
            "SELECT u.telegram_id AS uid, u.diamonds AS diamonds, u.elo AS elo, "
            "p.nick AS nick, p.first_name AS first_name "
            "FROM users u JOIN profiles p ON p.user_id = u.telegram_id "
            "WHERE p.step = 'done' ORDER BY u.diamonds DESC, u.elo DESC, u.telegram_id ASC LIMIT ?",
            (limit,)).fetchall()
        return [dict(r) for r in rows]


def my_rank(uid: int):
    """Foydalanuvchining olmos bo'yicha o'rni (1 dan boshlab). Ro'yxatda bo'lmasa None."""
    with _conn() as c:
        me = c.execute("SELECT diamonds FROM users WHERE telegram_id = ?", (uid,)).fetchone()
        if not me:
            return None
        ahead = c.execute(
            "SELECT COUNT(*) AS n FROM users u JOIN profiles p ON p.user_id = u.telegram_id "
            "WHERE p.step = 'done' AND u.diamonds > ?", (me["diamonds"],)).fetchone()["n"]
        return ahead + 1


def game_stats(uid: int) -> dict:
    with _conn() as c:
        total = c.execute("SELECT COUNT(*) AS n FROM games WHERE white_id = ? OR black_id = ?",
                          (uid, uid)).fetchone()["n"]
        wins = c.execute("SELECT COUNT(*) AS n FROM games WHERE winner_id = ?", (uid,)).fetchone()["n"]
        draws = c.execute("SELECT COUNT(*) AS n FROM games WHERE winner_id IS NULL AND "
                          "(white_id = ? OR black_id = ?)", (uid, uid)).fetchone()["n"]
    return {"games": total, "wins": wins, "draws": draws, "losses": total - wins - draws}
