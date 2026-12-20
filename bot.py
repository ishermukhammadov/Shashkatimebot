"""Telegram bot: /start buyrug'i va Mini App tugmasi.

Webhook server ishga tushganda o'zi o'rnatiladi (BOT_TOKEN va WEBAPP_URL muhit o'zgaruvchilaridan).
Webhook sirri BOT_TOKEN'dan hosil qilinadi, alohida sozlash kerak emas.
"""
import hashlib
import hmac
import logging
import os

import httpx
from fastapi import HTTPException, Request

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


async def send_start(chat_id: int) -> None:
    await tg("sendMessage", chat_id=chat_id, text=WELCOME, reply_markup={
        "inline_keyboard": [[{"text": "♟ O'yinni boshlash", "web_app": {"url": WEBAPP_URL}}]]
    })


@app.on_event("startup")
async def set_webhook() -> None:
    try:
        res = await tg("setWebhook", url=f"{WEBAPP_URL}{WEBHOOK_PATH}",
                       secret_token=WEBHOOK_SECRET, allowed_updates=["message"])
        log.info("setWebhook: %s", res)
    except Exception as e:  # tarmoq xatosi serverni to'xtatmasin
        log.error("setWebhook xato: %s", e)


@app.post(WEBHOOK_PATH)
async def telegram_webhook(request: Request):
    if request.headers.get("x-telegram-bot-api-secret-token", "") != WEBHOOK_SECRET:
        raise HTTPException(status_code=403)
    update = await request.json()
    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat_id = (msg.get("chat") or {}).get("id")
    command = text.split(" ")[0].split("@")[0] if text else ""
    if chat_id and command == "/start":
        await send_start(chat_id)
    return {"ok": True}
