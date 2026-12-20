"""
Shashka backend skeleti (birinchi qoralama).

Bu fayl asosiy o'yin mantig'ini tasvirlaydi: stavka navbati, juftlash,
yurish vaqti (60 soniya), uzilishdan qayta ulanish (1 daqiqa), taslim,
durang taklifi va stavka hisobi. Ma'lumotlar hozircha xotirada saqlanadi,
keyin PostgreSQL bilan almashtiriladi.

Ishga tushirish (keyin): pip install fastapi uvicorn
"""

import asyncio
import random
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from shashka_qoidalar import legal_moves, new_board

MOVE_TIMEOUT = 60          # har bir yurish uchun soniya
RECONNECT_GRACE = 60       # uzilishdan keyin qayta ulanish muhlati
NO_CAPTURE_DRAW = 15       # ketma-ket shuncha yurish urishsiz bo'lsa durang
SEARCH_TIMEOUT = 60        # raqib qidirish muddati
STAKE_LEVELS = {1: 0, 5: 0, 10: 0, 20: 200, 50: 500}  # stavka: minimal olmos


@dataclass
class Player:
    user_id: int
    diamonds: int
    elo: int = 1200


@dataclass
class Game:
    white: Player
    black: Player
    stake: int
    board: dict = field(default_factory=new_board)
    turn: str = "white"
    no_capture_moves: int = 0
    draw_offer_by: Optional[int] = None
    draw_refused_by: List[int] = field(default_factory=list)
    move_deadline: float = 0.0
    disconnected: Dict[int, float] = field(default_factory=dict)
    finished: bool = False
    winner: Optional[int] = None
    seen: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


queues: Dict[int, List[Player]] = {stake: [] for stake in STAKE_LEVELS}
games: Dict[str, Game] = {}
players: Dict[int, Player] = {}


def can_play_stake(player: Player, stake: int) -> bool:
    """Stavka ochiqmi: minimal olmos talabiga javob beradimi."""
    return player.diamonds >= STAKE_LEVELS[stake] and player.diamonds >= stake


def hold_stake(game: Game) -> None:
    """O'yin boshida ikkala tomondan stavka ushlanadi."""
    game.white.diamonds -= game.stake
    game.black.diamonds -= game.stake


ELO_K = 32


def update_elo(game: Game, winner: Optional[Player]) -> None:
    """Standart ELO formulasi (K=32). Durangda ikkala tomon 0.5 ball oladi."""
    a, b = game.white, game.black
    ea = 1 / (1 + 10 ** ((b.elo - a.elo) / 400))
    if winner is None:
        sa = 0.5
    else:
        sa = 1.0 if winner is a else 0.0
    a.elo = round(a.elo + ELO_K * (sa - ea))
    b.elo = round(b.elo + ELO_K * ((1 - sa) - (1 - ea)))


def position_key(game: Game) -> tuple:
    return (tuple(sorted(game.board.items())), game.turn)


def check_threefold(game: Game) -> None:
    """Bir xil pozitsiya uch marta takrorlansa, o'yin durang bo'ladi."""
    if game.finished:
        return
    key = position_key(game)
    game.seen[key] = game.seen.get(key, 0) + 1
    if game.seen[key] >= 3:
        settle(game, None)


ON_FINISH = None  # server o'rnatadi: o'yin tugaganda saqlash uchun


def settle(game: Game, winner: Optional[Player]) -> None:
    """Natija: g'olib stavkani oladi, durangda stavka qaytariladi, ELO yangilanadi."""
    if game.finished:
        return
    update_elo(game, winner)
    if winner is None:
        game.white.diamonds += game.stake
        game.black.diamonds += game.stake
    else:
        winner.diamonds += 2 * game.stake
    game.winner = winner.user_id if winner else None
    game.finished = True
    if ON_FINISH is not None:
        ON_FINISH(game)


def finish_if_blocked(game: Game, mover: Player) -> None:
    """Navbatdagi o'yinchida qonuniy yurish qolmasa, harakat qilgan o'yinchi g'olib."""
    if game.finished:
        return
    next_color = "white" if game.turn == "white" else "black"
    if not legal_moves(game.board, next_color):
        settle(game, mover)


def join_queue(player: Player, stake: int) -> Optional[Game]:
    """Navbatga kirish. Bir xil stavkadagi raqib topilsa, o'yin yaratiladi."""
    if not can_play_stake(player, stake):
        raise ValueError(f"Minimal olmos talabi bajarilmagan: stavka {stake}")
    queue = queues[stake]
    if queue:
        opponent = queue.pop(random.randrange(len(queue)))
        game = Game(white=opponent, black=player, stake=stake)
        game.move_deadline = time.time() + MOVE_TIMEOUT
        game.seen[position_key(game)] = 1
        hold_stake(game)
        games[game.id] = game
        return game
    queue.append(player)
    return None


def leave_queue(player: Player, stake: int) -> None:
    """Qidiruvni to'xtatish."""
    queues[stake] = [p for p in queues[stake] if p.user_id != player.user_id]


def make_move(game: Game, player: Player, valid: bool, capture: bool) -> None:
    """Yurishni qayd etish. Taymer va durang shartini yangilaydi."""
    if game.finished:
        raise ValueError("O'yin tugagan")
    if player.user_id != (game.white if game.turn == "white" else game.black).user_id:
        raise ValueError("Hozir sizning navbatingiz emas")
    if not valid:
        raise ValueError("Ruxsat etilmagan yurish")
    game.no_capture_moves = 0 if capture else game.no_capture_moves + 1
    game.turn = "black" if game.turn == "white" else "white"
    game.move_deadline = time.time() + MOVE_TIMEOUT
    game.draw_offer_by = None
    if game.no_capture_moves >= NO_CAPTURE_DRAW:
        settle(game, None)


def offer_draw(game: Game, player: Player) -> None:
    """Durang taklifi. Rad etilgan o'yinchi qayta taklif qila olmaydi."""
    if player.user_id in game.draw_refused_by:
        raise ValueError("Siz avval rad etilgansiz, qayta taklif qilib bo'lmaydi")
    game.draw_offer_by = player.user_id


def respond_draw(game: Game, accept: bool, responder: Player) -> None:
    """Raqib qabul qilsa durang, rad etsa taklif yopiladi va cheklov qo'yiladi."""
    if game.draw_offer_by is None:
        raise ValueError("Taklif yo'q")
    if accept:
        settle(game, None)
    else:
        game.draw_refused_by.append(game.draw_offer_by)
        game.draw_offer_by = None


def surrender(game: Game, player: Player) -> None:
    """Taslim: raqib g'olib."""
    winner = game.black if player.user_id == game.white.user_id else game.white
    settle(game, winner)


def check_timeouts(game: Game, now: float) -> None:
    """Yurish vaqti tugasa, navbatdagi o'yinchi yutqazadi."""
    if game.finished:
        return
    if now >= game.move_deadline:
        loser = game.white if game.turn == "white" else game.black
        winner = game.black if loser is game.white else game.white
        settle(game, winner)


def on_disconnect(game: Game, player: Player, now: float) -> None:
    game.disconnected[player.user_id] = now


def check_reconnect(game: Game, now: float) -> None:
    """Uzilgan o'yinchi muhlat ichida qaytmasa, u yutqazadi."""
    for uid, since in list(game.disconnected.items()):
        if now - since >= RECONNECT_GRACE:
            loser = game.white if game.white.user_id == uid else game.black
            winner = game.black if loser is game.white else game.white
            settle(game, winner)
            return


async def timeout_watcher() -> None:
    """Fon vazifasi: taymerlarni va uzilishlarni tekshiradi."""
    while True:
        now = time.time()
        for game in list(games.values()):
            check_timeouts(game, now)
            check_reconnect(game, now)
        await asyncio.sleep(1)
