#!/usr/bin/env python3
"""tree_to_obf.py — tree_json の 1 つの ply を Edax の obf の 1 行に変換する．

座標の対応（左右・上下の反転はしない．E3 は Edax でも E3 のまま）:
  tree_json  board[row][col]，row 0 = rank 1，col 0 = A（console.cpp boardToJson）
  obf        A1, B1, ..., H1, A2, ..., H8 の 64 文字（Edax util.c parse_board，const.h）
  よって obf の i 文字目 = board[i // 8][i % 8]，i は action_id と同じ番号．
  B → X，W → O，null → -．末尾の X / O は手番．

注意: MiniZero の初期配置は D4/E5 が黒で，Edax の標準の初期配置（D5/E4 が黒）とは
鏡像の関係にある．黒の初手の合法手は C5 D6 E3 F4 になる．

使い方: python3 xrl_viz/edax/tree_to_obf.py FILE.json [--ply N]
  --ply を省くと全 ply を 1 行ずつ出す．FILE.json は capture_opening.sh の出力
  （moves を持つ）か，単一の tree_json．
"""
import argparse
import json

SIZE = 8
COLS = "ABCDEFGH"
STONE = {"B": "X", "W": "O", None: "-"}
DIRS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def other(player):
    return {"B": "W", "W": "B"}[player]


def coord(row, col):
    """GUI の COLS[col]+(row+1) と同じ．"""
    return COLS[col] + str(row + 1)


def rowcol(move):
    """coord の逆．Edax の出力に合わせて小文字も受ける．"""
    return int(move[1]) - 1, COLS.index(move[0].upper())


def flips(board, player, row, col):
    """player が (row, col) に置いたときに返る石の一覧．空なら合法手ではない．"""
    if board[row][col] is not None:
        return []
    opp, out = other(player), []
    for dr, dc in DIRS:
        line, r, c = [], row + dr, col + dc
        while 0 <= r < SIZE and 0 <= c < SIZE and board[r][c] == opp:
            line.append((r, c))
            r, c = r + dr, c + dc
        if line and 0 <= r < SIZE and 0 <= c < SIZE and board[r][c] == player:
            out += line
    return out


def legal_moves(board, player):
    """合法手を A1, B1, ..., H8 の順の座標の一覧で返す．打てる手がなければ空（パスは含めない）．"""
    return [coord(r, c) for r in range(SIZE) for c in range(SIZE) if flips(board, player, r, c)]


def apply_move(board, player, move):
    """着手後の盤面を新しく作って返す．元の盤面は変えない．手番の交代は呼ぶ側で行う．"""
    row, col = rowcol(move)
    turned = flips(board, player, row, col)
    if not turned:
        raise ValueError(f"合法手ではない: {player} {move}")
    new = [line[:] for line in board]
    for r, c in turned + [(row, col)]:
        new[r][c] = player
    return new


def to_obf(board, player):
    """盤面と手番 → obf の 1 行（改行なし，正解の手と値なし）．"""
    if len(board) != SIZE or any(len(line) != SIZE for line in board):
        raise ValueError("8x8 の盤面ではない")
    return "".join(STONE[x] for line in board for x in line) + f" {STONE[player]};"


def load_plies(path):
    """(ply, board, to_play) の元になる dict の一覧を返す．"""
    with open(path) as f:
        data = json.load(f)
    return data["moves"] if "moves" in data else [dict(data, ply=0)]


def main():
    ap = argparse.ArgumentParser(description="tree_json の ply を Edax の obf に変換する")
    ap.add_argument("json")
    ap.add_argument("--ply", type=int)
    args = ap.parse_args()
    plies = load_plies(args.json)
    if args.ply is not None:
        plies = [m for m in plies if m["ply"] == args.ply]
        if not plies:
            ap.error(f"ply {args.ply} がない: {args.json}")
    for m in plies:
        print(to_obf(m["board"], m["to_play"]))


if __name__ == "__main__":
    main()
