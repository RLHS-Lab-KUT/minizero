#!/usr/bin/env python3
"""exact_values.py — 局面 P の全合法手の正確な値（最終石差）を Edax で求める．

値の向き:
  Edax の score は，渡した局面の手番から見た最終石差．着手後の局面は相手の手番で渡すので，
  P の手番から見た手 m の値 = -(着手後の局面の score)．
  着手後に相手がパスになるときは，P の手番のまま渡し，符号は反転しない．パスは石を
  動かさないので値は同じ．相手の手番で渡さないのは，渡した局面の手番側がパスだと Edax が
  異常終了することがあるため（root.c PVS_root が手のリストの終端を初期化しないまま
  movelist_sort に渡す）．探索の途中で現れるパスはこの経路を通らない．
  終局した局面では，空きマスは勝った側に加えられる（Edax endgame.c board_solve）．

Edax の出力:
  -verbose 1 を使う．1 問につき最終結果の 1 行だけが出る（-verbose 2 の最終行と同じ値．
  -verbose 2 は終局した局面で行を出さない）．行に @ が付くか，depth が空きマス数と違うか，
  値が上下限で確定していないときは，正確な値ではないのでエラーにする．

検査（局面ごと．外れたら止まり，JSON は出さない）:
  (a) P そのものを解いた値 = 各手の値の最大
  (b) P を解いたときの Edax の最善手が，(a) の最大を取る手のいずれかである
  P が終局した局面のときは手がなく，P の手番側がパスのときは P を解けない（上の理由）ので，
  (a)(b) は行わず check を null にする．パスのときの値は PASS の値をそのまま使う．

使い方: python3 xrl_viz/edax/exact_values.py EDAX_DIR FILE.json:PLY [FILE.json:PLY ...] > out.json
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tree_to_obf import apply_move, legal_moves, load_plies, other, to_obf  # noqa: E402

OPTIONS = ["-n-tasks", "1", "-level", "60", "-hash-table-size", "23", "-verbose", "1"]
ROW = re.compile(r"^ *\d+\| *(\d+)(@ ?\d+%)? +([<>?]?)([+-]\d+) +([\d:]+\.\d+) +(\d+)(?: +\d+)? *([A-Ha-h][1-8])?")


def seconds(text):
    """Edax の時間表示（[時:]分:秒.ミリ秒）→ 秒．"""
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return round(total, 3)


def must_pass(board, player):
    """player に合法手がなく，相手にはある（終局ではない）．"""
    return not legal_moves(board, player) and bool(legal_moves(board, other(player)))


def solve(edax_dir, positions):
    """(board, player) の一覧を 1 回の起動で解き，局面ごとの結果を返す．

    player がパスになる局面は受け付けない（冒頭の説明を参照）．
    Edax は問題ごとにハッシュ表を空にする（obftest.c obf_search）ので，互いに影響しない．
    """
    for board, player in positions:
        if must_pass(board, player):
            raise ValueError("手番側がパスの局面は Edax に渡せない: " + to_obf(board, player))
    with tempfile.NamedTemporaryFile("w", suffix=".obf", delete=False) as f:
        f.write("".join(to_obf(b, p) + "\n" for b, p in positions))
    try:
        run = subprocess.run(["./Edax_mod2", "-solve", f.name] + OPTIONS,
                             cwd=edax_dir, capture_output=True, text=True)
    finally:
        os.unlink(f.name)
    if run.returncode != 0:
        raise RuntimeError(f"Edax の終了コード {run.returncode}: {run.stderr[-1000:]}")
    lines = [x for x in run.stdout.splitlines() if re.match(r" *\d+\|", x)]
    if len(lines) != len(positions):
        raise RuntimeError(f"Edax の結果 {len(lines)} 行，渡した局面 {len(positions)} 件")
    out = []
    for line, (board, _) in zip(lines, positions):
        m = ROW.match(line)
        empties = sum(x is None for row in board for x in row)
        if not m or m[2] or m[3] or int(m[1]) != empties:
            raise RuntimeError(f"完全読みの結果ではない（空き {empties}）: {line.rstrip()}")
        move = m[7].upper() if m[7] else None  # 終局した局面では手が出ない
        out.append({"score": int(m[4]), "move": move, "sec": seconds(m[5]), "nodes": int(m[6])})
    return out


def evaluate(edax_dir, board, player):
    """局面 P を評価して dict を返す．検査 (a)(b) の結果は check に入る．"""
    start = time.perf_counter()
    opp, p_passes = other(player), must_pass(board, player)
    if p_passes:
        after = [("PASS", board)]
    else:
        after = [(m, apply_move(board, player, m)) for m in legal_moves(board, player)]
    # (手, 着手後の盤面, Edax に渡す手番, P の手番から見た値にするための符号)
    children = [(m, b, player, 1) if must_pass(b, opp) else (m, b, opp, -1) for m, b in after]
    results = solve(edax_dir, ([] if p_passes else [(board, player)]) + [(b, t) for _, b, t, _ in children])
    root, black = None if p_passes else results.pop(0), 1 if player == "B" else -1

    moves = []
    for (name, _, _, sign), r in zip(children, results):
        value = sign * r["score"]
        moves.append({"move": name, "value": value, "value_black": black * value,
                      "edax_sec": r["sec"], "edax_nodes": r["nodes"]})
    best = max((m["value"] for m in moves), default=None)
    best_moves = [m["move"] for m in moves if m["value"] == best]
    check = None
    if root and moves:
        check = {"a_root_equals_max": root["score"] == best, "b_edax_move_is_best": root["move"] in best_moves}
    value = root["score"] if root else best
    return {
        "to_play": player,
        "empties": sum(x is None for row in board for x in row),
        "obf": to_obf(board, player),
        "value": value,
        "value_black": black * value,
        "best_moves": best_moves,
        "moves": moves,
        "edax_root": root,
        "check": check,
        "wall_sec": round(time.perf_counter() - start, 3),
    }


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    edax_dir, out = sys.argv[1], []
    for spec in sys.argv[2:]:
        path, _, ply = spec.rpartition(":")
        found = [m for m in load_plies(path) if m["ply"] == int(ply)]
        if not found:
            sys.exit(f"ply {ply} がない: {path}")
        name = os.path.splitext(os.path.basename(path))[0]
        rec = {"id": f"{name}:{ply}", "file": path, "ply": int(ply)}
        rec.update(evaluate(edax_dir, found[0]["board"], found[0]["to_play"]))
        if rec["check"] and not all(rec["check"].values()):
            sys.exit("検査に外れたので止める:\n" + json.dumps(rec, ensure_ascii=False, indent=1))
        out.append(rec)
    json.dump({"edax_options": OPTIONS, "value_unit": "最終石差．value は to_play から，value_black は黒から見た値",
               "positions": out}, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == "__main__":
    main()
