"""Mini App uchun HTTP API: ro'yxatdan o'tish, balans va kunlik bonus.
Har so'rov Telegram initData bilan tekshiriladi."""
from fastapi import HTTPException, Request

import db
from shashka_auth_va_realtime import app, verify_init_data
from shashka_backend_skelet import players


async def _user(request: Request) -> tuple[dict, dict]:
    body = await request.json()
    try:
        return verify_init_data(body.get("init_data", "")), body
    except HTTPException:
        raise HTTPException(status_code=401, detail="ruxsat yo'q")


def _sync(uid: int, balance: int) -> None:
    if uid in players:
        players[uid].diamonds = balance


@app.post("/api/me")
async def api_me(request: Request):
    user, _ = await _user(request)
    uid = user["id"]
    db.load_player(uid)
    if not db.is_registered(uid):
        return {"registered": False, "regions": db.REGIONS, "min_age": db.MIN_AGE}
    return {"registered": True, "balance": db.get_balance(uid),
            "bonus_amount": db.DAILY_BONUS,
            "bonus_available": not db.daily_bonus_claimed_today(uid)}


@app.post("/api/register")
async def api_register(request: Request):
    user, body = await _user(request)
    uid = user["id"]
    db.load_player(uid)
    if db.is_registered(uid):
        return {"ok": True}
    first = db.validate_name(body.get("first_name", ""))
    last = db.validate_name(body.get("last_name", ""))
    if not first:
        return {"ok": False, "error": "Ismingizni to'g'ri kiriting (2–30 harf)"}
    if not last:
        return {"ok": False, "error": "Familiyangizni to'g'ri kiriting (2–30 harf)"}
    nick = db.validate_nick(body.get("nick", ""))
    if not nick:
        return {"ok": False, "error": "Taxallus yaroqsiz yoki band (3–20 ta harf, raqam yoki _)"}
    region = body.get("region", "")
    if region not in db.REGIONS:
        return {"ok": False, "error": "Viloyatni tanlang"}
    birth = body.get("birth_date", "")
    age = db.birth_age(birth)
    if age is None:
        return {"ok": False, "error": "Tug'ilgan sanani to'g'ri kiriting"}
    if age < db.MIN_AGE:
        return {"ok": False, "error": f"Kechirasiz, {db.MIN_AGE} yoshdan katta bo'lishingiz kerak"}
    db.save_profile(uid, first, last, nick, region, birth)
    return {"ok": True}


@app.post("/api/bonus")
async def api_bonus(request: Request):
    user, _ = await _user(request)
    uid = user["id"]
    db.load_player(uid)
    if not db.is_registered(uid):
        return {"ok": False, "reason": "not_registered"}
    ok, bal = db.claim_daily_bonus(uid)
    _sync(uid, bal)
    return {"ok": ok, "balance": bal, "reason": None if ok else "already_claimed"}


@app.post("/api/ranking")
async def api_ranking(request: Request):
    user, _ = await _user(request)
    uid = user["id"]
    db.load_player(uid)
    top = []
    for i, r in enumerate(db.top_players(100), start=1):
        top.append({"rank": i, "name": r["first_name"], "nick": r["nick"],
                    "diamonds": r["diamonds"], "elo": r["elo"], "me": r["uid"] == uid})
    p = db.get_profile(uid) or {}
    mine = db.get_balance(uid)
    stats = db.game_stats(uid)
    row = next((x for x in db.top_players(100) if x["uid"] == uid), None)
    return {
        "top": top,
        "me": {"rank": db.my_rank(uid), "diamonds": mine,
               "elo": row["elo"] if row else db.DEFAULT_ELO,
               "nick": p.get("nick") or "", "first_name": p.get("first_name") or "",
               **stats},
    }
