"""
Shashka: Telegram autentifikatsiyasi va real vaqt ulanishi (birinchi qoralama).

1. Telegram Mini App initData'ni bot tokeni bilan tekshiradi (HMAC-SHA256).
2. WebSocket orqali o'yin xabarlari va uzilishni kuzatish.

Eslatma: bot tokeni hech qachon kodga yozilmaydi, muhit o'zgaruvchisida saqlanadi.
"""

import hashlib
import hmac
import json
import os
import time
from typing import Dict
from urllib.parse import parse_qsl

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect

BOT_TOKEN = os.environ["BOT_TOKEN"]
INIT_DATA_MAX_AGE = 24 * 60 * 60  # soniya

app = FastAPI()


def verify_init_data(init_data: str) -> dict:
    """Telegram initData imzosini tekshiradi va foydalanuvchi ma'lumotini qaytaradi."""
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise HTTPException(status_code=401, detail="hash yo'q")

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(expected, received_hash):
        raise HTTPException(status_code=401, detail="imzo noto'g'ri")

    auth_date = int(pairs.get("auth_date", "0"))
    if time.time() - auth_date > INIT_DATA_MAX_AGE:
        raise HTTPException(status_code=401, detail="ma'lumot eskirgan")

    user = json.loads(pairs.get("user", "{}"))
    if "id" not in user:
        raise HTTPException(status_code=401, detail="foydalanuvchi yo'q")
    return user


# Ulangan o'yinchilar: user_id -> WebSocket
connections: Dict[int, WebSocket] = {}


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket, init_data: str):
    """Mini App ulanganda initData yuboradi, server tekshirib ulanishni saqlaydi."""
    try:
        user = verify_init_data(init_data)
    except HTTPException:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    user_id = user["id"]
    connections[user_id] = websocket
    try:
        while True:
            message = await websocket.receive_text()
            # Bu yerda yurish, taslim, durang va chat xabarlari qayta ishlanadi
            # (backend skeletidagi funksiyalar orqali).
            await websocket.send_text(json.dumps({"ok": True, "echo": message}))
    except WebSocketDisconnect:
        connections.pop(user_id, None)
        # Uzilish qayd etiladi: o'yin holatida 1 daqiqalik qayta ulanish muhlati boshlanadi.


async def notify(user_id: int, payload: dict) -> None:
    """Foydalanuvchiga real vaqt xabari. Ulanmagan bo'lsa, u bildirishnoma sifatida saqlanadi."""
    ws = connections.get(user_id)
    if ws is None:
        return  # keyin notifications jadvaliga yoziladi
    await ws.send_text(json.dumps(payload))
