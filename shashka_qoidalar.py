"""
Shashka qoidalari: yurishlarni server tomonida tekshirish (birinchi qoralama).

Doska: 8x8, faqat qora katakchalar ((r+c) % 2 == 1) ishlatiladi.
Toshlar: 'w' oddiy oq, 'b' oddiy qora, 'W' oq damka, 'B' qora damka.
Oq yuqoriga (r kamayadi), qora pastga (r ko'payadi) yuradi.

Asosiy qoidalar:
- Majburiy urush: urish imkoni bo'lsa, boshqa yurish taqiqlanadi.
- Eng ko'p tosh urish: eng ko'p toshni uradigan zanjir tanlanishi shart.
- Urilgan toshlar zanjir tugagunga qadar doskada qoladi va ikki marta urilmaydi.
- Oddiy tosh oxirgi qatorga yetsa damkaga aylanadi.
- Damka diagonal bo'ylab masofaga yuradi va uzoq masofada uradi.
"""

from typing import Dict, List, Optional, Tuple

Square = Tuple[int, int]
Board = Dict[Square, str]


def new_board() -> Board:
    """Boshlang'ich pozitsiya: qora yuqorida (0-2), oq pastda (5-7)."""
    board: Board = {}
    for r in range(8):
        for c in range(8):
            if (r + c) % 2 == 1:
                if r < 3:
                    board[(r, c)] = "b"
                elif r > 4:
                    board[(r, c)] = "w"
    return board


def owner(piece: str) -> str:
    return "white" if piece.lower() == "w" else "black"


def is_king(piece: str) -> bool:
    return piece.isupper()


def promotion_row(color: str) -> int:
    return 0 if color == "white" else 7


def _capture_paths(board: Board, pos: Square, piece: str, captured: List[Square], path: List[Square]) -> List[Tuple[List[Square], List[Square]]]:
    """Ruxsat etilgan urish zanjirlarini qaytaradi: (yo'l, urilgan toshlar)."""
    color = owner(piece)
    results: List[Tuple[List[Square], List[Square]]] = []
    dirs = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    found = False
    for dr, dc in dirs:
        r, c = pos
        if is_king(piece):
            # Damka: yo'lda bo'sh katakdan keyin bitta raqib toshi bo'lsin
            r, c = r + dr, c + dc
            while 0 <= r < 8 and 0 <= c < 8 and (r, c) not in board:
                r, c = r + dr, c + dc
            if not (0 <= r < 8 and 0 <= c < 8):
                continue
            target = (r, c)
            if target not in board or owner(board[target]) == color or target in captured:
                continue
            # Urilgan toshdan keyin bo'sh katak(lar) bo'lishi kerak
            lr, lc = r + dr, c + dc
            while 0 <= lr < 8 and 0 <= lc < 8 and (lr, lc) not in board:
                found = True
                sub = _capture_paths(board, (lr, lc), piece, captured + [target], path + [(lr, lc)])
                if sub:
                    results.extend(sub)
                else:
                    results.append((path + [(lr, lc)], captured + [target]))
                lr, lc = lr + dr, lc + dc
        else:
            mr, mc = r + dr, c + dc
            lr, lc = r + 2 * dr, c + 2 * dc
            if not (0 <= lr < 8 and 0 <= lc < 8):
                continue
            if (mr, mc) in board and owner(board[(mr, mc)]) != color and (mr, mc) not in captured \
               and (lr, lc) not in board:
                found = True
                sub = _capture_paths(board, (lr, lc), piece, captured + [(mr, mc)], path + [(lr, lc)])
                if sub:
                    results.extend(sub)
                else:
                    results.append((path + [(lr, lc)], captured + [(mr, mc)]))
    return results


def legal_moves(board: Board, color: str) -> List[Tuple[List[Square], List[Square]]]:
    """Rangdagi o'yinchining qonuniy yurishlari: (yo'l, urilgan toshlar)."""
    captures: List[Tuple[List[Square], List[Square]]] = []
    for pos, piece in board.items():
        if owner(piece) != color:
            continue
        captures.extend(_capture_paths(board, pos, piece, [], [pos]))

    if captures:
        # Majburiy urush: faqat eng ko'p toshni uradigan zanjirlar
        most = max(len(c) for _, c in captures)
        return [(p, c) for p, c in captures if len(c) == most]

    simple: List[Tuple[List[Square], List[Square]]] = []
    for pos, piece in board.items():
        if owner(piece) != color:
            continue
        dirs = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
        if not is_king(piece):
            dirs = [d for d in dirs if d[0] == (-1 if color == "white" else 1)]
        for dr, dc in dirs:
            r, c = pos[0] + dr, pos[1] + dc
            while 0 <= r < 8 and 0 <= c < 8 and (r, c) not in board:
                simple.append(([pos, (r, c)], []))
                if not is_king(piece):
                    break
                r, c = r + dr, c + dc
    return simple


def apply_move(board: Board, path: List[Square], captured: List[Square]) -> Board:
    """Yurishni doskaga qo'llaydi: urilgan toshlarni olib tashlaydi va damkaga aylantiradi."""
    new = dict(board)
    start, end = path[0], path[-1]
    piece = new.pop(start)
    for sq in captured:
        new.pop(sq, None)
    color = owner(piece)
    if end[0] == promotion_row(color) and not is_king(piece):
        piece = piece.upper()
    new[end] = piece
    return new


def validate_move(board: Board, color: str, path: List[Square]) -> Optional[List[Square]]:
    """Yurish qonuniymi: qonuniy bo'lsa urilgan toshlar ro'yxatini, aks holda None."""
    for legal_path, captured in legal_moves(board, color):
        if legal_path == path:
            return captured
    return None
