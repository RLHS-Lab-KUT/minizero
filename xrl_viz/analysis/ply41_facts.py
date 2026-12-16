#!/usr/bin/env python3
"""ply41_facts.py — free_n128 の ply 41 の tree_json から，事実だけを取り出す．

入力は exact_values.py が free_n128_41.json を作るときに読んだファイルで，その記録
  （file，ply，obf）をたどって開く．盤面が記録と違えば止まる．
値の向き: tree_json の Q は MCTSNode::getMean() をそのまま出したもの（console.cpp appendNodeJson）で，
  手番によらず黒から見た値．白から見た値 = -(生の値)．N = 0 の子の Q = 0 は評価した値では
  ないので，白から見た値は null にする．
座標は GUI（index_az.html）と同じ 列 A-H + (row + 1)．

使い方: python3 xrl_viz/analysis/ply41_facts.py
出力（xrl_viz/data/ply41_facts/．txt は標準出力と同じ内容）:
  root.json / .txt     根の盤面と，根の子の N，P，Q
  corners.json / .txt  根の手ごとに，直後に黒が打てる角（盤面の事実）と，部分木の訪問済みノードの
    うち，そのノードの手そのものが角であるもの（木の事実）．深さは根が 0，根の子が 1．
    「最初に黒が角を取るノード」は，黒が角に打つノードのうち最も浅いもの．同じ深さに複数あれば
    全部挙げる．これとは別に，探索で最も早く訪れたもの（first_sim = q_trace の最初の番号が最小）も出す．
    tree_json は根の子を除いて N > 0 のノードだけを出す（console.cpp appendNodeJson）．
  lines.json / .txt    B8，B7，C8 について，黒の応手（訪問済みの子），N が最大の子をたどった主経路，
    白の手が黒に角を打たせるかの数え上げ（盤面の事実）
  stable.json / .txt   確定石の数（stable_stones．下限であり，数えられない確定石が残ることがある）
  summary.md           上の 4 つの数を表にまとめたもの（解釈は書かない）
"""
import hashlib
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "xrl_viz", "edax"))
from tree_to_obf import COLS, SIZE, STONE, apply_move, coord, legal_moves, other, to_obf  # noqa: E402

EDAX_JSON = "xrl_viz/data/edax/free_n128_41.json"
OUT_DIR = "xrl_viz/data/ply41_facts"
CORNERS = ["A1", "A8", "H1", "H8"]
LINE_MOVES = ["B8", "B7", "C8"]
# 白の手 → 黒の応手．None は訪問数が最大の応手．最後は以前の結果（角を許す手の数，白の合法手の数，許さない手）
GIVE_CORNER = [("B8", "C8", (8, 8, [])), ("B8", "G7", (9, 9, [])), ("C8", "B8", (6, 7, ["B2"])), ("B7", None, None)]
CONFIG_KEYS = ["nn_file_name", "nn_type_name", "nn_num_blocks", "nn_num_hidden_channels", "nn_use_corner_aux_head",
               "env_othello_use_corner_feature", "actor_num_simulation", "actor_mcts_puct_init",
               "actor_mcts_puct_base", "actor_mcts_value_rescale", "actor_use_gumbel",
               "actor_use_dirichlet_noise", "actor_use_random_rotation_features", "program_seed"]
# 依頼文の表: 手 → (N, P, 白から見た Q)
EXPECTED = {"B8": (81, .252, -.425), "G8": (4, .059, -.698), "B7": (23, .397, -.738), "A2": (4, .047, -.678),
            "C8": (11, .140, -.663), "H4": (0, .015, None), "H2": (2, .038, -.684), "A4": (2, .018, -.593),
            "G2": (0, .009, None), "B2": (1, .020, -.831)}


def name(node):
    return "PASS" if node["row"] is None else coord(node["row"], node["col"])


def white(node, key="Q"):
    return -node[key] if node["N"] else None


def num(x, digits=6):
    return "—" if x is None else f"{x:+.{digits}f}"


def load():
    with open(os.path.join(REPO, EDAX_JSON)) as f:
        edax = json.load(f)["positions"][0]
    with open(os.path.join(REPO, edax["file"]), "rb") as f:
        raw = f.read()
    game = json.loads(raw)
    found = [m for m in game["moves"] if m["ply"] == edax["ply"]]
    if len(found) != 1 or to_obf(found[0]["board"], found[0]["to_play"]) != edax["obf"]:
        sys.exit("exact_values.py の記録と局面が合わない")
    return edax, raw, game, found[0]


def root_facts(edax, raw, game, pos):
    board, player, root = pos["board"], pos["to_play"], pos["root"]
    moves, kids = legal_moves(board, player), {name(c): c for c in root["children"]}
    empties = sum(x is None for line in board for x in line)

    rows = []
    for move, (n, p, q) in EXPECTED.items():
        c = kids[move]
        got = (c["N"], round(c["P"], 3), None if white(c) is None else round(white(c), 3))
        rows.append({"move": move, "N": c["N"], "P": c["P"], "Q_raw": c["Q"], "Q_white": white(c),
                     "expected": {"N": n, "P": p, "Q_white": q}, "match": got == (n, p, q)})
    result = {
        "file": edax["file"], "sha256": hashlib.sha256(raw).hexdigest(), "ply": pos["ply"],
        "played": pos["played"], "config": {k: game["config"].get(k) for k in CONFIG_KEYS},
        "to_play": player, "empties": empties, "obf": edax["obf"], "legal_moves": moves,
        "legal_moves_equal_children": sorted(moves) == sorted(kids),
        "root": {"N": root["N"], "Q_raw": root["Q"], "Q_white": white(root)},
        "children": rows, "all_match": all(r["match"] for r in rows) and set(kids) == set(EXPECTED),
    }

    out = [f"ファイル {edax['file']}  ply {pos['ply']}  実際の着手 {pos['played']}",
           f"sha256 {result['sha256']}"]
    out += [f"  config {k} = {v}" for k, v in result["config"].items()]
    out += ["", f"手番 {player}  空き {empties}  （X = 黒，O = 白，1 段目が上）", "  " + " ".join(COLS)]
    out += [f"{r + 1} " + " ".join(STONE[x] for x in board[r]) for r in range(SIZE)]
    out += [f"合法手 {len(moves)}: " + " ".join(moves),
            f"合法手と根の子が同じ: {result['legal_moves_equal_children']}", "",
            f"根 N={root['N']}  Q 生 {num(root['Q'])}  Q 白から {num(white(root))}",
            "手   N    P         Q 生        Q 白から    表と一致"]
    out += [f"{r['move']}  {r['N']:3d}  {r['P']:.6f}  {num(r['Q_raw']):>9}  {num(r['Q_white']):>9}  {r['match']}"
            for r in rows]
    out.append(f"全部一致（根の子が 10 手だけであることを含む）: {result['all_match']}")
    return result, out


def walk(node, path):
    """node とその下のノードを (node, 根からのノードの列) で，親を先に返す．"""
    path = path + [node]
    yield node, path
    for child in node["children"]:
        yield from walk(child, path)


def corner_facts(pos):
    board, player = pos["board"], pos["to_play"]
    kids, rows, out = {name(c): c for c in pos["root"]["children"]}, [], []
    for move in EXPECTED:
        top = kids[move]
        after = apply_move(board, player, move)
        legal = [c for c in CORNERS if c in legal_moves(after, other(player))]
        visited = [(n, p) for n, p in walk(top, []) if n["N"] > 0]
        nodes = [{"path": [f"{x['player']} {name(x)}" for x in p], "move": name(n), "player": n["player"],
                  "depth": len(p), "N": n["N"], "first_sim": n["q_trace"][0][0], "v_raw": n["v"], "v_white": white(n, "v"),
                  "Q_raw": n["Q"], "Q_white": white(n)} for n, p in visited if name(n) in CORNERS]
        black = [x for x in nodes if x["player"] == "B"]
        depth = min((x["depth"] for x in black), default=None)
        first = [dict(path=x["path"], N=x["N"], share=x["N"] / top["N"]) for x in black if x["depth"] == depth]
        early = min(black, key=lambda x: x["first_sim"], default=None)
        early = early and dict(path=early["path"], N=early["N"], share=early["N"] / top["N"], first_sim=early["first_sim"])
        rows.append({"move": move, "N": top["N"], "black_legal_corners_after": legal,
                     "visited_nodes": len(visited), "max_depth": max((len(p) for _, p in visited), default=None),
                     "corner_nodes": nodes, "n_black": len(black), "n_white": len(nodes) - len(black),
                     "first_black_depth": depth, "first_black": first, "earliest_black": early})

    out.append("(1) 盤面の事実: 白が打った直後に黒が打てる角")
    out += [f"  {r['move']}  {' '.join(r['black_legal_corners_after']) or 'なし'}" for r in rows]
    out += ["", "(2) 木の事実: 手ごとのまとめ（深さは根の子が 1）",
            "手   N    ノード数 最大深さ 黒の角 白の角  最も浅い黒の角"]
    for r in rows:
        firsts = " / ".join(f"{' '.join(x['path'])} N={x['N']} 割合 {x['share']:.4f}" for x in r["first_black"])
        note = firsts or ("（N = 0）" if not r["N"] else "なし")
        out.append(f"{r['move']}  {r['N']:3d}  {r['visited_nodes']:4d}  {r['max_depth'] or '—':>4}  "
                   f"{r['n_black']:4d}  {r['n_white']:4d}   {note}")
    out += ["", "探索で最も早く訪れた黒の角（t = シミュレーション番号）"]
    out += [f"{r['move']}  t={e['first_sim']:3d}  {' '.join(e['path'])} N={e['N']} 割合 {e['share']:.4f}"
            for r in rows for e in [r["earliest_black"]] if e]
    for r in rows:
        if r["corner_nodes"]:
            out += ["", f"{r['move']} の部分木で，角に打つノード {len(r['corner_nodes'])} 個"]
            out += [f"  {x['player']} {x['move']} 深さ {x['depth']:2d} N={x['N']:2d} t={x['first_sim']:3d}  v 生 {num(x['v_raw'])} 白から "
                    f"{num(x['v_white'])}  Q 生 {num(x['Q_raw'])} 白から {num(x['Q_white'])}  | {' '.join(x['path'])}"
                    for x in r["corner_nodes"]]
    return {"file_ply": pos["ply"], "corners": CORNERS, "moves": rows}, out


def values(node):
    return {"N": node["N"], "P": node["P"], "v_raw": node["v"], "v_white": white(node, "v"),
            "Q_raw": node["Q"], "Q_white": white(node)}


def show(x):
    return (f"N={x['N']:2d} P={x['P']:.6f}  v 生 {num(x['v_raw'])} 白から {num(x['v_white'])}"
            f"  Q 生 {num(x['Q_raw'])} 白から {num(x['Q_white'])}")


def line_facts(pos):
    board, player = pos["board"], pos["to_play"]
    black = other(player)
    kids = {name(c): c for c in pos["root"]["children"]}
    replies, lines, gives, out = [], [], [], ["(1) 黒の応手（訪問済みの子．N の大きい順）"]
    for move in LINE_MOVES:
        legal = legal_moves(apply_move(board, player, move), black)
        order = sorted(kids[move]["children"], key=lambda c: (-c["N"], -c["P"]))
        rows = [dict(move=name(c), **values(c)) for c in order]
        replies.append({"move": move, "N": kids[move]["N"], "legal_replies": legal, "replies": rows,
                        "not_visited": [m for m in legal if m not in [r["move"] for r in rows]],
                        "P_sum_visited": sum(r["P"] for r in rows)})
        out.append(f"{move}  N={kids[move]['N']}  黒の合法手 {len(legal)}: {' '.join(legal)}")
        out += [f"  B {r['move']}  {show(r)}" for r in rows]
        out.append(f"  未訪問（ファイルに値がない）: {' '.join(replies[-1]['not_visited']) or 'なし'}"
                   f"  訪問済みの P の合計 {replies[-1]['P_sum_visited']:.6f}")

    out += ["", "(2) 主経路（N が最大の子．並んだら P が大きい方）"]
    for move in LINE_MOVES:
        node, steps = kids[move], []
        ties = []
        while True:
            steps.append(dict(depth=len(steps) + 1, move=name(node), player=node["player"],
                              corner=name(node) in CORNERS, tied_with=ties, **values(node)))
            order = sorted(node["children"], key=lambda c: (-c["N"], -c["P"]))
            if not order:
                break
            node = order[0]
            ties = [{"move": name(c), "N": c["N"], "P": c["P"]} for c in order[1:] if c["N"] == node["N"]]
        lines.append({"move": move, "steps": steps})
        out.append(f"{move}  長さ {len(steps)}")
        for x in steps:
            tie = " ".join(f"{t['move']}(P={t['P']:.6f})" for t in x["tied_with"])
            out.append(f"  深さ {x['depth']:2d} {x['player']} {x['move']} {'角' if x['corner'] else '  '} {show(x)}"
                       + (f"  N が同じ: {tie}" if tie else ""))

    out += ["", "(3) 盤面の事実: 白の合法手のうち，打つと黒が角を打てるようになる手"]
    for move, reply, before in GIVE_CORNER:
        info = next(r for r in replies if r["move"] == move)
        reply = reply or info["replies"][0]["move"]
        visited = next((r["N"] for r in info["replies"] if r["move"] == reply), 0)
        row = {"move": move, "reply": reply, "reply_legal": reply in info["legal_replies"], "reply_N": visited}
        gives.append(row)
        head = f"{move}→{reply}  応手の N={visited}"
        if not row["reply_legal"]:
            out.append(head + "  黒の合法手ではないので数えない")
            continue
        here = apply_move(apply_move(board, player, move), black, reply)
        opened = {}
        for m in legal_moves(here, player):
            opened[m] = [c for c in legal_moves(apply_move(here, player, m), black) if c in CORNERS]
        safe = [m for m in opened if not opened[m]]
        row.update(white_moves=opened, n_give=len(opened) - len(safe), n_white=len(opened), safe=safe,
                   black_corners_if_to_move=[c for c in legal_moves(here, black) if c in CORNERS])
        if before:
            row["previous"] = dict(zip(("n_give", "n_white", "safe"), before))
            row["match"] = (row["n_give"], row["n_white"], safe) == before
        out.append(f"{head}  {row['n_give']}/{row['n_white']}  許さない手: {' '.join(safe) or 'なし'}"
                   f"  以前の結果と一致: {row.get('match', '以前の結果なし')}")
        out.append("  " + "  ".join(f"{m}:{','.join(c) or 'なし'}" for m, c in opened.items()))
    return {"replies": replies, "main_lines": lines, "give_corner": gives}, out


def stable_stones(board):
    """確定石のマスの集合を返す．下限: 入っている石は必ず確定石だが，確定石のすべてとは限らない．

    4 方向（横，縦，2 本の斜め）のそれぞれで，(a) その方向の列が端から端まで埋まっているか，
    (b) 両隣のどちらかが盤の外か同じ色の確定石である石を，変わらなくなるまで加える．
    """
    def inside(r, c):
        return 0 <= r < SIZE and 0 <= c < SIZE

    def full(r, c, dr, dc):
        while inside(r - dr, c - dc):
            r, c = r - dr, c - dc
        while inside(r, c):
            if board[r][c] is None:
                return False
            r, c = r + dr, c + dc
        return True

    stable, grown = set(), True
    while grown:
        grown = False
        for r in range(SIZE):
            for c in range(SIZE):
                if board[r][c] is None or (r, c) in stable:
                    continue
                if all(full(r, c, dr, dc) or any(
                        not inside(y, x) or ((y, x) in stable and board[y][x] == board[r][c])
                        for y, x in ((r - dr, c - dc), (r + dr, c + dc)))
                       for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1))):
                    stable.add((r, c))
                    grown = True
    return stable


def count_stable(board):
    squares = {p: [coord(r, c) for r, c in sorted(stable_stones(board)) if board[r][c] == p] for p in "BW"}
    return {"black": len(squares["B"]), "white": len(squares["W"]), "squares": squares}


def test_stable():
    def fill(squares, player="B"):
        return [[player if (r, c) in squares else None for c in range(SIZE)] for r in range(SIZE)]

    last, every = SIZE - 1, [(r, c) for r in range(SIZE) for c in range(SIZE)]
    cases = [("空の盤", fill([]), 0), ("全部黒", fill(every), 64),
             ("全部埋まった市松模様", [["BW"[(r + c) % 2] for c in range(SIZE)] for r in range(SIZE)], 64),
             ("辺の途中の 1 石", fill([(0, 3)]), 0), ("中央の 1 石", fill([(3, 3)]), 0)]
    for player in "BW":
        for r in (0, last):
            for c in (0, last):
                for n in range(1, SIZE + 1):
                    cases.append((f"{player} {coord(r, c)} から横に {n}", fill([(r, abs(c - i)) for i in range(n)], player), n))
                    cases.append((f"{player} {coord(r, c)} から縦に {n}", fill([(abs(r - i), c) for i in range(n)], player), n))
    for label, board, want in cases:
        got = len(stable_stones(board))
        if got != want:
            sys.exit(f"確定石のテストに外れた: {label}: {got}（正しくは {want}）")
    return len(cases)


def stable_facts(pos):
    tests = test_stable()
    board, player, root = pos["board"], pos["to_play"], pos["root"]
    black, kids = other(player), {name(c): c for c in root["children"]}

    def entry(label, here, node):
        seen = node is not None and node["N"] > 0
        return dict(label=label, obf_board=to_obf(here, "B")[:64], **count_stable(here),
                    node=values(node) if seen else None)

    def line(x):
        tail = show(x["node"]) if x["node"] else "（N = 0．値はない）"
        return f"黒 {x['black']:2d}  白 {x['white']:2d}  {tail}"

    def squares(x):
        return "".join(f"  {k}: {' '.join(x['squares'][p])}" for k, p in (("黒", "B"), ("白", "W")) if x["squares"][p])

    start = entry("根", board, root)
    after = [entry(m, apply_move(board, player, m), kids[m]) for m in EXPECTED]
    replies = []
    for move in LINE_MOVES:
        order = sorted(kids[move]["children"], key=lambda c: (-c["N"], -c["P"]))
        for c in order:
            if c is order[0] or (move, name(c)) == ("B8", "G7"):
                here = apply_move(apply_move(board, player, move), black, name(c))
                replies.append(entry(f"{move}→{name(c)}", here, c))

    corners = []
    for move in EXPECTED:
        for node, path in walk(kids[move], []):
            if node["N"] == 0 or node["player"] != black or name(node) not in CORNERS:
                continue
            here = board
            for x in path[:-1]:
                here = here if name(x) == "PASS" else apply_move(here, x["player"], name(x))
            names = [name(x) for x in path]
            before = entry(" ".join(names[:-1]), here, path[-2])
            then = entry(" ".join(names), apply_move(here, black, names[-1]), node)
            corners.append({"path": names, "depth": len(path), "before": before, "after": then,
                            "gain_black": then["black"] - before["black"],
                            "gain_white": then["white"] - before["white"]})

    out = ["確定石の数は下限．数えた石は必ず確定石だが，数えられていない確定石が残ることがある．",
           f"テスト {tests} 件すべて合格", "", "根", f"  {line(start)}{squares(start)}", "", "白の手の直後"]
    out += [f"  {x['label']}  {line(x)}{squares(x)}" for x in after]
    out += ["", "黒の応手の後"] + [f"  {x['label']}  {line(x)}{squares(x)}" for x in replies]
    out += ["", f"黒が角に打つノード {len(corners)} 個（前 = 黒が角に打つ直前，後 = 打った直後）"]
    for x in corners:
        out += [f"  {' '.join(x['path'])}  黒 {x['before']['black']}→{x['after']['black']}（{x['gain_black']:+d}）"
                f"  白 {x['before']['white']}→{x['after']['white']}（{x['gain_white']:+d}）",
                f"    前 {line(x['before'])}{squares(x['before'])}", f"    後 {line(x['after'])}{squares(x['after'])}"]
    return {"note": out[0], "tests_passed": tests, "root": start, "after_white": after, "after_black": replies,
            "black_corner_nodes": corners}, out


VALUE_HEAD = ["v 生", "v 白から", "Q 生", "Q 白から"]


def cells(x):
    """v と Q の 4 列．x が None（N = 0）なら — にする．"""
    return [num(x[k]) if x else "—" for k in ("v_raw", "v_white", "Q_raw", "Q_white")]


def table(head, rows):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return lines + ["| " + " | ".join(str(x) for x in row) + " |" for row in rows] + [""]


def moves_of(path):
    return " ".join(x.split()[-1] for x in path)


def summary(root, corners, lines, stable):
    """4 つの結果から summary.md の中身を作る．"""
    def joined(xs):
        return " ".join(xs) or "なし"

    side, yes = {"B": "黒", "W": "白"}, {True: "○", False: ""}
    out = ["# free_n128 ply 41 の集計", "",
           f"- 入力: `{root['file']}`，ply {root['ply']}（sha256 `{root['sha256']}`）",
           f"- モデル: `{root['config']['nn_file_name']}`，シミュレーション {root['config']['actor_num_simulation']} 回",
           f"- 手番: {side[root['to_play']]}，空きマス {root['empties']}，実際の着手 {root['played']}",
           "- 「生」は tree_json の値で，手番によらず黒から見た値．「白から」は符号を反転した値．",
           "- N = 0 の手の v と Q は評価した値ではないので「—」とする．",
           "- 手順は白の手から始まり，白と黒が交互に打つ．深さは根が 0，根の子が 1．",
           "- このファイルは `xrl_viz/analysis/ply41_facts.py` が作る．", ""]

    out += ["## A. 根の子", "", f"根: N = {root['root']['N']}，Q 生 {num(root['root']['Q_raw'])}，"
            f"Q 白から {num(root['root']['Q_white'])}", ""]
    out += table(["手", "N", "P", "Q 生", "Q 白から"],
                 [[r["move"], r["N"], f"{r['P']:.6f}", num(r["Q_raw"]) if r["N"] else "—", num(r["Q_white"])]
                  for r in root["children"]])

    out += ["## B. 角", "", "### B-1. 白が打った直後に黒が打てる角（盤面の事実）", ""]
    out += table(["白の手", "黒が打てる角"], [[r["move"], joined(r["black_legal_corners_after"])] for r in corners["moves"]])
    out += ["### B-2. 手ごとの部分木", "",
            "ノード数は訪問済みのノードの数で，根の子自身を含む．割合は，そのノードの N ÷ 根の子の N．", ""]
    out += table(["白の手", "N", "ノード数", "最大の深さ", "黒が角に打つノード数", "白が角に打つノード数"],
                 [[r["move"], r["N"], r["visited_nodes"], r["max_depth"] or "—", r["n_black"], r["n_white"]]
                  for r in corners["moves"]])
    out += ["最も浅い「黒が角に打つノード」（同じ深さに複数あれば全部）:", ""]
    out += table(["白の手", "手順", "深さ", "N", "割合"],
                 [[r["move"], moves_of(x["path"]), r["first_black_depth"], x["N"], f"{x['share']:.4f}"]
                  for r in corners["moves"] for x in r["first_black"]])
    out += ["探索で最も早く訪れた「黒が角に打つノード」（t はシミュレーション番号）:", ""]
    out += table(["白の手", "手順", "t", "深さ", "N", "割合"],
                 [[r["move"], moves_of(x["path"]), x["first_sim"], len(x["path"]), x["N"], f"{x['share']:.4f}"]
                  for r in corners["moves"] for x in [r["earliest_black"]] if x])
    nodes = [x for r in corners["moves"] for x in r["corner_nodes"]]
    out += [f"### B-3. 角に打つノードの一覧（{len(nodes)} 個）", "", "手順の最後の手が角．", ""]
    out += table(["手順", "打った側", "深さ", "N"] + VALUE_HEAD,
                 [[moves_of(x["path"]), side[x["player"]], x["depth"], x["N"]] + cells(x) for x in nodes])

    out += ["## C. B8，B7，C8 の先", "", "### C-1. 黒の応手（訪問済み．N の大きい順）", ""]
    out += table(["白の手", "黒の応手", "N", "P"] + VALUE_HEAD,
                 [[r["move"], x["move"], x["N"], f"{x['P']:.6f}"] + cells(x) for r in lines["replies"] for x in r["replies"]])
    out += ["未訪問の応手は tree_json に値がない．", ""]
    out += table(["白の手", "黒の合法手の数", "未訪問の応手"],
                 [[r["move"], len(r["legal_replies"]), joined(r["not_visited"])] for r in lines["replies"]])
    out += ["### C-2. 主経路（各段で N が最大の子．並んだら P が大きい方）", ""]
    for x in lines["main_lines"]:
        ties = sum(bool(y["tied_with"]) for y in x["steps"])
        out += [f"**{x['move']}**（深さ {len(x['steps'])} まで．N が並んだ段の数: {ties}）", ""]
        out += table(["深さ", "打った側", "手", "角", "N", "P"] + VALUE_HEAD,
                     [[y["depth"], side[y["player"]], y["move"], yes[y["corner"]], y["N"], f"{y['P']:.6f}"] + cells(y)
                      for y in x["steps"]])
    out += ["### C-3. 角を打たせる白の手の数（盤面の事実）", "",
            "- 「直後に黒が角を打てる手」: 白がその手を打った直後に，黒が角を 1 つ以上打てる．",
            "- 「新しく角が増える手」: そのうち，白が打つ前（仮に黒の手番とした場合）には黒が打てなかった角を，"
            "黒が 1 つ以上打てるようになる．", ""]
    rows = []
    for g in lines["give_corner"]:
        old = g["black_corners_if_to_move"]
        new = [m for m, c in g["white_moves"].items() if set(c) - set(old)]
        rows.append([f"{g['move']}→黒{g['reply']}", g["reply_N"], g["n_white"], joined(old), g["n_give"], joined(g["safe"]),
                     len(new), joined([m for m in g["white_moves"] if m not in new])])
    out += table(["局面", "黒の応手の N", "白の合法手の数", "白が打つ前から黒が打てる角", "直後に黒が角を打てる手の数",
                  "直後に黒が角を打てない手", "新しく角が増える手の数", "新しく角が増えない手"], rows)

    out += ["## D. 確定石の数", "",
            "**この数は下限である．** 数えた石は必ず確定石だが，本当は確定石なのに数えられていない石が残ることがある．"
            "増えた数も下限どうしの差である．", "", "### D-1. 根，白の手の直後，黒の応手の後（15 局面）", ""]
    group = [("根", [stable["root"]]), ("白の手の直後", stable["after_white"]), ("黒の応手の後", stable["after_black"])]
    out += table(["種類", "局面", "黒の確定石", "白の確定石", "N"] + VALUE_HEAD,
                 [[kind, x["label"], x["black"], x["white"], x["node"]["N"] if x["node"] else 0] + cells(x["node"])
                  for kind, xs in group for x in xs])
    ends = stable["black_corner_nodes"]
    out += [f"### D-2. 黒が角に打つノードの前後（{len(ends)} 個）", "",
            "前は黒が角に打つ直前，後は直後の局面．番号は 3 つの表で共通．", ""]
    out += table(["番号", "手順（最後が黒の角）", "黒 前", "黒 後", "黒 増", "白 前", "白 後", "白 増"],
                 [[i, " ".join(x["path"]), x["before"]["black"], x["after"]["black"], f"{x['gain_black']:+d}",
                   x["before"]["white"], x["after"]["white"], f"{x['gain_white']:+d}"] for i, x in enumerate(ends, 1)])
    for label, key in (("前", "before"), ("後", "after")):
        out += [f"{label}の局面の値:", ""]
        out += table(["番号", "N"] + VALUE_HEAD, [[i, x[key]["node"]["N"]] + cells(x[key]["node"]) for i, x in enumerate(ends, 1)])
    return "\n".join(out).rstrip() + "\n"


def main():
    edax, raw, game, pos = load()
    os.makedirs(os.path.join(REPO, OUT_DIR), exist_ok=True)
    results = {"root": root_facts(edax, raw, game, pos), "corners": corner_facts(pos), "lines": line_facts(pos),
               "stable": stable_facts(pos)}
    for stem, (result, out) in results.items():
        with open(os.path.join(REPO, OUT_DIR, stem + ".json"), "w") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
            f.write("\n")
        with open(os.path.join(REPO, OUT_DIR, stem + ".txt"), "w") as f:
            f.write("\n".join(out) + "\n")
        print("\n".join(out) + "\n")
    with open(os.path.join(REPO, OUT_DIR, "summary.md"), "w") as f:
        f.write(summary(**{stem: result for stem, (result, _) in results.items()}))


if __name__ == "__main__":
    main()
