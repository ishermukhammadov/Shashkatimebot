"""Telegram bot: /start (referal bilan), kunlik bonus va balans.

Webhook server ishga tushganda o'zi o'rnatiladi (BOT_TOKEN va WEBAPP_URL muhit o'zgaruvchilaridan).
Webhook sirri BOT_TOKEN'dan hosil qilinadi.
"""
import hashlib
import hmac
import logging
import os

import httpx
from fastapi import HTTPException, Request

import db
from shashka_auth_va_realtime import BOT_TOKEN, app

log = logging.getLogger("shashka.bot")

WEBAPP_URL = os.environ.get("WEBAPP_URL", "https://shashkatimebot.onrender.com").rstrip("/")
API = f"https://api.telegram.org/bot{BOT_TOKEN}"
WEBHOOK_PATH = "/tg/webhook"
WEBHOOK_SECRET = hmac.new(b"shashka-webhook", BOT_TOKEN.encode(), hashlib.sha256).hexdigest()

WELCOME = (
    "Assalomu alaykum! Shashka o'yiniga xush kelibsiz.\n\n"
    "Rus shashkasi qoidalari bo'yicha o'ynang, olmos stavkasi bilan raqib toping.\n"
    "Boshlash uchun pastdagi tugmani bosing."
)


async def tg(method: str, **params) -> dict:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post(f"{API}/{method}", json=params)
        return r.json()


def main_keyboard() -> dict:
    return {"inline_keyboard": [
        [{"text": "♟ O'yinni boshlash", "web_app": {"url": WEBAPP_URL}}],
        [{"text": "🎁 Kunlik bonus", "callback_data": "bonus"},
         {"text": "💎 Balans", "callback_data": "balance"}],
    ]}


async def send_start(chat_id: int) -> None:
    await tg("sendMessage", chat_id=chat_id, text=WELCOME, reply_markup=main_keyboard())


def parse_referrer(payload: str, invitee_id: int):
    """/start ref_<id> dan taklif qilgan foydalanuvchi id'sini oladi."""
    if not payload.startswith("ref_"):
        return None
    try:
        inviter = int(payload[4:])
    except ValueError:
        return None
    return None if inviter == invitee_id else inviter


def sync_memory_balance(uid: int, balance: int) -> None:
    """O'yin serverida shu o'yinchi xotirada bo'lsa, balansni yangilaydi
    (aks holda o'yin tugaganda eski qiymat bazaga qaytarilib qolardi)."""
    from shashka_backend_skelet import players
    if uid in players:
        players[uid].diamonds = balance


async def handle_start(uid: int, chat_id: int, payload: str) -> None:
    is_new = not db.user_exists(uid)
    db.load_player(uid)  # yangi bo'lsa 30 olmos beriladi
    if is_new:
        inviter = parse_referrer(payload, uid)
        if inviter is not None and db.apply_referral(uid, inviter):
            sync_memory_balance(inviter, db.get_balance(inviter))
            await tg("sendMessage", chat_id=inviter,
                     text=f"🎉 Do'stingiz qo'shildi! Sizga {db.REFERRAL_INVITER_BONUS} olmos berildi.")
    await send_start(chat_id)


async def handle_callback(cb: dict) -> None:
    uid = cb["from"]["id"]
    chat_id = cb["message"]["chat"]["id"]
    data = cb.get("data", "")
    if data == "bonus":
        ok, bal = db.claim_daily_bonus(uid)
        sync_memory_balance(uid, bal)
        text = (f"🎁 Kunlik bonus: +{db.DAILY_BONUS} olmos.\n💎 Balans: {bal}" if ok
                else f"Bugungi bonus allaqachon olingan.\n💎 Balans: {bal}\nErtaga 00:00 (Toshkent) dan yana olishingiz mumkin.")
    elif data == "balance":
        text = f"💎 Balans: {db.get_balance(uid)} olmos"
    else:
        text = "Noma'lum buyruq"
    await tg("answerCallbackQuery", callback_query_id=cb["id"])
    await tg("sendMessage", chat_id=chat_id, text=text, reply_markup=main_keyboard())


@app.on_event("startup")
async def set_webhook() -> None:
    try:
        res = await tg("setWebhook", url=f"{WEBAPP_URL}{WEBHOOK_PATH}",
                       secret_token=WEBHOOK_SECRET, allowed_updates=["message", "callback_query"])
        log.info("setWebhook: %s", res)
    except Exception as e:  # tarmoq xatosi serverni to'xtatmasin
        log.error("setWebhook xato: %s", e)


@app.post(WEBHOOK_PATH)
async def telegram_webhook(request: Request):
    if request.headers.get("x-telegram-bot-api-secret-token", "") != WEBHOOK_SECRET:
        raise HTTPException(status_code=403)
    update = await request.json()
    if "callback_query" in update:
        await handle_callback(update["callback_query"])
        return {"ok": True}
    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat = msg.get("chat") or {}
    sender = msg.get("from") or {}
    parts = text.split(maxsplit=1)
    command = parts[0].split("@")[0] if parts else ""
    if chat.get("id") and sender.get("id") and command == "/start":
        payload = parts[1].strip() if len(parts) > 1 else ""
        await handle_start(sender["id"], chat["id"], payload)
    return {"ok": True}
