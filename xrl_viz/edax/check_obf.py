#!/usr/bin/env python3
"""check_obf.py — tree_to_obf.py の検査．

  [1] 自前の合法手の集合 = root の子の集合（パスだけの ply は，合法手が空 ⇔ 子が PASS だけ）
  [2] 記録された手を apply_move で進めた盤面 = 次の ply の盤面
  [3] 変換した行を Edax に読ませ，Edax が表示する盤面・手番・合法手（"." のマス，
      board.c board_print）が自前の計算と一致すること

[3] は Edax を別プロセスで呼ぶだけ（-solve，-level 0，-verbose 2）．読ませ方の検査なので
探索の値は使わない．

使い方: python3 xrl_viz/edax/check_obf.py EDAX_DIR FILE.json [FILE.json ...]
"""
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tree_to_obf import apply_move, coord, legal_moves, load_plies, to_obf  # noqa: E402

PASS_ID = 64


def edax_read(edax_dir, lines):
    """各行について (64 文字の盤面, 手番, 合法手の集合) を Edax の表示から読み取る．"""
    with tempfile.NamedTemporaryFile("w", suffix=".obf", delete=False) as f:
        f.write("".join(line + "\n" for line in lines))
    try:
        p = subprocess.run(["./Edax_mod2", "-solve", f.name, "-n-tasks", "1", "-level", "0", "-verbose", "2"],
                           cwd=edax_dir, capture_output=True, text=True)
    finally:
        os.unlink(f.name)
    if p.returncode != 0:
        sys.exit(f"Edax の終了コード {p.returncode}\n{p.stderr[-2000:]}")
    out = []
    for block in re.split(r"\*\*\* problem # \d+ \*\*\*", p.stdout)[1:]:
        rows = re.findall(r"^([1-8]) ((?:[*O.-] ){8})\1(.*)$", block, re.M)[:8]
        cells = "".join(r[1].replace(" ", "") for r in rows)
        turn = re.search(r"([*O]) to move", block).group(1)
        legal = {coord(i // 8, i % 8) for i, x in enumerate(cells) if x == "."}
        out.append((cells.replace(".", "-").replace("*", "X"), turn.replace("*", "X"), legal))
    return out, p.stderr


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    edax_dir, files = sys.argv[1], sys.argv[2:]
    items, bad = [], []
    n_pass = n_step = n_stay = n_resign = 0
    for path in files:
        plies, name = load_plies(path), os.path.basename(path)
        for i, m in enumerate(plies):
            tag, board, player = f"{name} ply {m['ply']}", m["board"], m["to_play"]
            legal = legal_moves(board, player)
            kids = m["root"]["children"]
            want = {"PASS" if k["action_id"] == PASS_ID else coord(k["row"], k["col"]) for k in kids}
            n_pass += want == {"PASS"}
            if (set(legal) or {"PASS"}) != want:
                bad.append(f"[1] {tag}: 自前 {sorted(legal)} / root の子 {sorted(want)}")
            items.append((tag, to_obf(board, player), set(legal)))
            if i + 1 == len(plies):
                continue
            nxt, played = plies[i + 1]["board"], m["played"].upper()
            if not legal:  # パスまたは終局後
                n_stay += 1
                ok = nxt == board
            elif played == "RESIGN":  # 手は盤面には反映されている．どれか 1 手で次の盤面になるはず
                n_resign += 1
                ok = sum(apply_move(board, player, x) == nxt for x in legal) == 1
            else:
                n_step += 1
                ok = played in legal and apply_move(board, player, played) == nxt
            if not ok:
                bad.append(f"[2] {tag}: {played} で次の ply の盤面にならない")
    print(f"対象 {len(files)} ファイル，{len(items)} ply（うち root の子が PASS だけ {n_pass}）")
    print(f"[2] の内訳: 記録の手で進めた {n_step}，Resign と記録 {n_resign}，盤面が動かない {n_stay}")

    read, err = edax_read(edax_dir, [line for _, line, _ in items])
    if len(read) != len(items):
        bad.append(f"[3] Edax が読んだ局面 {len(read)} 件，渡した行 {len(items)} 件")
    for (tag, line, legal), (cells, turn, elegal) in zip(items, read):
        if f"{cells} {turn};" != line or elegal != legal:
            bad.append(f"[3] {tag}: 渡した {line} {sorted(legal)} / Edax {cells} {turn} {sorted(elegal)}")
    print(f"[3] Edax が読んだ局面 {len(read)} 件，Edax の警告 {len(re.findall('WARNING', err, re.I))} 件")

    for n in "123":
        print(f"[{n}] 不一致 {sum(b.startswith(f'[{n}]') for b in bad)} 件")
    for b in bad[:20]:
        print("  " + b)
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
