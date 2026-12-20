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
