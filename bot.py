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
    # Balans va kunlik bonus o'yin ichida (Mini App) ko'rsatiladi
    return {"inline_keyboard": [
        [{"text": "♟ O'yinni boshlash", "web_app": {"url": WEBAPP_URL}}],
    ]}


PROMPTS = {
    "first_name": "Ismingizni kiriting (2–30 harf):",
    "last_name": "Familiyangizni kiriting (2–30 harf):",
    "nick": "Taxallus kiriting (3–20 ta harf, raqam yoki _). Taxallus boshqalarda bo'lmasligi kerak:",
    "birth_date": "Tug'ilgan sanangizni kiriting (KK.OO.YYYY, masalan 15.03.2000):",
}


def region_keyboard() -> dict:
    rows = []
    for i in range(0, len(db.REGIONS), 2):
        rows.append([{"text": db.REGIONS[j], "callback_data": f"reg_r:{j}"}
                     for j in range(i, min(i + 2, len(db.REGIONS)))])
    return {"inline_keyboard": rows}


async def ask_step(chat_id: int, step: str) -> None:
    if step == "region":
        await tg("sendMessage", chat_id=chat_id, text="Viloyat yoki shaharingizni tanlang:",
                 reply_markup=region_keyboard())
    else:
        await tg("sendMessage", chat_id=chat_id, text=PROMPTS[step])


async def handle_registration_text(uid: int, chat_id: int, text: str) -> bool:
    """Ro'yxatdan o'tish jarayonidagi matnni qayta ishlaydi. Jarayonda bo'lmasa False."""
    prof = db.get_profile(uid)
    if not prof or prof["step"] in ("done", "region"):
        return False
    step = prof["step"]
    if step == "first_name" or step == "last_name":
        value = db.validate_name(text)
        if not value:
            await tg("sendMessage", chat_id=chat_id, text="Noto'g'ri kiritildi. " + PROMPTS[step])
            return True
    elif step == "nick":
        value = db.validate_nick(text)
        if not value:
            await tg("sendMessage", chat_id=chat_id,
                     text="Bu taxallus yaroqsiz yoki band. Boshqasini kiriting:")
            return True
    elif step == "birth_date":
        iso, age = db.parse_birth(text)
        if iso is None:
            await tg("sendMessage", chat_id=chat_id, text="Sana noto'g'ri. " + PROMPTS[step])
            return True
        if age < db.MIN_AGE:
            await tg("sendMessage", chat_id=chat_id,
                     text=f"Kechirasiz, o'yinda qatnashish uchun {db.MIN_AGE} yoshdan katta bo'lishingiz kerak.")
            return True
        value = iso
    else:
        return False
    db.set_step(uid, step, value)
    await after_step(uid, chat_id)
    return True


async def after_step(uid: int, chat_id: int) -> None:
    prof = db.get_profile(uid)
    if prof["step"] == "done":
        await tg("sendMessage", chat_id=chat_id,
                 text=f"✅ Ro'yxatdan o'tdingiz, {prof['first_name']}! Endi o'ynashingiz mumkin.",
                 reply_markup=main_keyboard())
    else:
        await ask_step(chat_id, prof["step"])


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
    if db.is_registered(uid):
        await send_start(chat_id)
        return
    if not db.get_profile(uid):
        db.start_registration(uid)
    await tg("sendMessage", chat_id=chat_id, text=WELCOME)
    await ask_step(chat_id, db.get_profile(uid)["step"])


async def handle_callback(cb: dict) -> None:
    uid = cb["from"]["id"]
    chat_id = cb["message"]["chat"]["id"]
    data = cb.get("data", "")
    if data.startswith("reg_r:"):
        await tg("answerCallbackQuery", callback_query_id=cb["id"])
        prof = db.get_profile(uid)
        if prof and prof["step"] == "region":
            idx = int(data.split(":")[1])
            db.set_step(uid, "region", db.REGIONS[idx])
            await after_step(uid, chat_id)
        return
    if not db.is_registered(uid):
        await tg("answerCallbackQuery", callback_query_id=cb["id"])
        await tg("sendMessage", chat_id=chat_id, text="Avval ro'yxatdan o'ting: /start")
        return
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


db.init_profiles()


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
    elif chat.get("id") and sender.get("id") and text and not text.startswith("/"):
        await handle_registration_text(sender["id"], chat["id"], text)
    return {"ok": True}
