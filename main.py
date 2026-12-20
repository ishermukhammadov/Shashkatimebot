"""Render uchun kirish nuqtasi: o'yin sahifasi va WebSocket server."""
import os
from pathlib import Path

from fastapi.responses import FileResponse, JSONResponse

from shashka_server import app  # noqa: F401  (WebSocket /game va /ws shu yerda)
import bot  # noqa: F401  (Telegram /start va webhook)
import api  # noqa: F401  (Mini App: balans va kunlik bonus)

STATIC = Path(__file__).parent


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", media_type="text/html")


@app.get("/health")
def health():
    return JSONResponse({"ok": True})
