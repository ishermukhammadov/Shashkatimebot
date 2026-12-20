"""Mini App uchun HTTP API: balans va kunlik bonus. Har so'rov Telegram initData bilan tekshiriladi."""
from fastapi import HTTPException, Request

import db
from shashka_auth_va_realtime import app, verify_init_data
from shashka_backend_skelet import players


async def _user(request: Request) -> dict:
    body = await request.json()
    try:
        return verify_init_data(body.get("init_data", ""))
    except HTTPException:
        raise HTTPException(status_code=401, detail="ruxsat yo'q")


def _sync(uid: int, balance: int) -> None:
    if uid in players:
        players[uid].diamonds = balance


@app.post("/api/me")
async def api_me(request: Request):
    user = await _user(request)
    uid = user["id"]
    db.load_player(uid)  # foydalanuvchi yo'q bo'lsa yaratadi
    if not db.is_registered(uid):
        return {"registered": False}
    return {"registered": True, "balance": db.get_balance(uid),
            "bonus_amount": db.DAILY_BONUS,
            "bonus_available": not db.daily_bonus_claimed_today(uid)}


@app.post("/api/bonus")
async def api_bonus(request: Request):
    user = await _user(request)
    uid = user["id"]
    db.load_player(uid)
    if not db.is_registered(uid):
        return {"ok": False, "reason": "not_registered"}
    ok, bal = db.claim_daily_bonus(uid)
    _sync(uid, bal)
    return {"ok": ok, "balance": bal, "reason": None if ok else "already_claimed"}
