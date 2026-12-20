"""
Shashka server: autentifikatsiya, WebSocket va o'yin mantig'ini ulash (birinchi qoralama).

Ishga tushirish (keyin):
  pip install fastapi uvicorn
  BOT_TOKEN=... uvicorn shashka_server:app --host 0.0.0.0 --port 8000

Bu fayl ikkala skeletni birlashtiradi: shashka_backend_skelet.py va
shashka_auth_va_realtime.py. Ikkalasi bir papkada turishi kerak.
"""

import asyncio
import json
import time

from fastapi import WebSocket, WebSocketDisconnect

from shashka_auth_va_realtime import app, connections, notify, verify_init_data
import db
import shashka_backend_skelet as core
from shashka_qoidalar import apply_move, validate_move
from shashka_backend_skelet import (
    Player,
    check_reconnect,
    check_timeouts,
    join_queue,
    leave_queue,
    make_move,
    offer_draw,
    players,
    respond_draw,
    surrender,
    finish_if_blocked,
    check_threefold,
    timeout_watcher,
    games,
    on_disconnect,
)

# Har bir o'yinchi qaysi o'yinda: user_id -> game_id
active_game: dict = {}


def get_or_create_player(user: dict) -> Player:
    uid = user["id"]
    if uid not in players:
        diamonds, elo = db.load_player(uid)
        players[uid] = Player(user_id=uid, diamonds=diamonds, elo=elo)
    return players[uid]


def opponent_of(game, uid: int):
    return game.black if game.white.user_id == uid else game.white


notified_games: set = set()


@app.on_event("startup")
async def start_watcher() -> None:
    asyncio.create_task(watch_timers())


async def watch_timers() -> None:
    """Taymer yoki uzilish tufayli tugagan o'yinlarni ikkala o'yinchiga xabar qiladi."""
    while True:
        now = time.time()
        for game in list(games.values()):
            if not game.finished:
                check_timeouts(game, now)
                check_reconnect(game, now)
            if game.finished and game.id not in notified_games:
                await finish_game(game)
        await asyncio.sleep(1)


@app.websocket("/game")
async def game_ws(websocket: WebSocket, init_data: str):
    try:
        user = verify_init_data(init_data)
    except Exception:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    uid = user["id"]
    connections[uid] = websocket
    player = get_or_create_player(user)

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            kind = msg.get("type")

            # O'yinda bo'lmagan foydalanuvchi o'yin buyrug'ini yuborsa, ulanish uzilmasin
            if kind in ("move", "surrender", "draw_offer", "draw_response") and uid not in active_game:
                await websocket.send_text(json.dumps({"type": "error", "text": "Hozir o'yin yo'q"}))
                continue

            if kind == "join":
                stake = int(msg["stake"])
                if not db.is_registered(uid):
                    await websocket.send_text(json.dumps({"type": "error",
                        "text": "Avval ro'yxatdan o'ting: botda /start yozing"}))
                    continue
                try:
                    game = join_queue(player, stake)
                except ValueError as e:
                    await websocket.send_text(json.dumps({"type": "error", "text": str(e)}))
                    continue
                if game:
                    db.save_player(game.white)
                    db.save_player(game.black)
                    for p in (game.white, game.black):
                        active_game[p.user_id] = game.id
                        await notify(p.user_id, {"type": "matched", "game_id": game.id,
                                                  "stake": game.stake,
                                                  "color": "w" if p is game.white else "b"})
                else:
                    await websocket.send_text(json.dumps({"type": "searching"}))

            elif kind == "cancel_search":
                leave_queue(player, int(msg["stake"]))
                await websocket.send_text(json.dumps({"type": "search_cancelled"}))

            elif kind == "move":
                game = games[active_game[uid]]
                color = "white" if game.turn == "white" else "black"
                path = [tuple(sq) for sq in msg["path"]]
                captured = validate_move(game.board, color, path)
                if captured is None:
                    await websocket.send_text(json.dumps({"type": "error", "text": "Ruxsat etilmagan yurish"}))
                    continue
                try:
                    make_move(game, player, valid=True, capture=bool(captured))
                except ValueError as e:
                    await websocket.send_text(json.dumps({"type": "error", "text": str(e)}))
                    continue
                game.board = apply_move(game.board, path, captured)
                finish_if_blocked(game, player)
                check_threefold(game)
                payload = {"type": "moved", "by": uid, "path": path,
                           "captured": captured, "board": [[sq, p] for sq, p in game.board.items()],
                           "turn": "w" if game.turn == "white" else "b", "deadline": game.move_deadline}
                await notify(game.white.user_id, payload)
                await notify(game.black.user_id, payload)
                if game.finished:
                    await finish_game(game)

            elif kind == "surrender":
                game = games[active_game[uid]]
                surrender(game, player)
                await finish_game(game)

            elif kind == "draw_offer":
                game = games[active_game[uid]]
                try:
                    offer_draw(game, player)
                except ValueError as e:
                    await websocket.send_text(json.dumps({"type": "error", "text": str(e)}))
                    continue
                await notify(opponent_of(game, uid).user_id,
                             {"type": "draw_offered", "by": uid})

            elif kind == "draw_response":
                game = games[active_game[uid]]
                respond_draw(game, accept=bool(msg["accept"]), responder=player)
                if game.finished:
                    await finish_game(game)
                else:
                    await notify(opponent_of(game, uid).user_id,
                                 {"type": "draw_refused"})

    except WebSocketDisconnect:
        connections.pop(uid, None)
        gid = active_game.get(uid)
        if gid and gid in games and not games[gid].finished:
            on_disconnect(games[gid], player, time.time())
            await notify(opponent_of(games[gid], uid).user_id,
                         {"type": "opponent_disconnected", "seconds": 60})


async def finish_game(game) -> None:
    """O'yin tugaganda ikkala o'yinchiga natija yuboriladi."""
    notified_games.add(game.id)
    result = {"type": "game_over", "winner": game.winner, "stake": game.stake}
    for p in (game.white, game.black):
        await notify(p.user_id, result)
        active_game.pop(p.user_id, None)


def persist_game(game) -> None:
    """Har qanday sabab bilan (taslim, vaqt, durang, blok) o'yin tugasa, saqlanadi."""
    db.record_game(game)
    db.save_player(game.white)
    db.save_player(game.black)


core.ON_FINISH = persist_game
db.init_db()
db.init_economy()
db.init_profiles()
