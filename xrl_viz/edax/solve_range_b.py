#!/usr/bin/env python3
"""solve_range_b.py — 全合法手の正確な値を出す時間を，空きマスの数ごとに測る（1E の測定 B）．

対象: 測定 A（solve_range.py）の結果のうち，解けた局面．空きマスの数ごとに，A の wall_sec が
  その数の中央値に近い順に --per 局面を取る（差が同じなら識別子の順）．
進め方: 空きの少ない順に 1 局面ずつ，exact_values.evaluate で全合法手の値を出す．1 局面の中では
  子の局面を CPU の数だけ並べて解く．P そのものは解き直さず，A で得た値と手を検査 (a)(b) に使う．
  検査に外れたら，その局面を記録して止まる．子の局面が --limit 秒を超えたら打ち切りと記録して続ける．
出力: 1 局面が終わるたびに --out の JSON 全体を書き直す．同じ --out でもう一度動かすと，
  記録のある局面は飛ばす．SIGTERM / SIGINT を受けると，動いている Edax を止めて終わる
  （途中の局面は記録しない）．

使い方: python3 xrl_viz/edax/solve_range_b.py EDAX_DIR SOLVE_RANGE.json --out OUT.json [--dry-run]
"""
import argparse
import json
import os
import signal
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from exact_values import CPUS, OPTIONS, evaluate  # noqa: E402
from solve_range import now, save, say  # noqa: E402
from tree_to_obf import legal_moves, load_plies, to_obf  # noqa: E402


def choose(records, low, high, per):
    out = []
    for empties in range(low, high + 1):
        group = [r for r in records if r["empties"] == empties and r["status"] == "solved"]
        if len(group) < per:
            sys.exit(f"空き {empties} の解けた局面が {len(group)} 件しかない")
        median = statistics.median(r["wall_sec"] for r in group)
        out += sorted(group, key=lambda r: (round(abs(r["wall_sec"] - median), 6), r["id"]))[:per]
    return out


def load(record):
    """A の記録が指す局面を元の記録から読む．盤面が A と違えば止める．"""
    found = [m for m in load_plies(record["file"]) if m["ply"] == record["ply"]]
    if len(found) != 1 or to_obf(found[0]["board"], found[0]["to_play"]) != record["obf"]:
        sys.exit("A の記録と局面が合わない: " + record["id"])
    return found[0]["board"], found[0]["to_play"]


def main():
    ap = argparse.ArgumentParser(description="全合法手の値を出す時間を，空きマスの数ごとに測る")
    ap.add_argument("edax_dir")
    ap.add_argument("solve_range")
    ap.add_argument("--out", required=True)
    ap.add_argument("--empties", type=int, nargs=2, default=[20, 30], metavar=("LOW", "HIGH"))
    ap.add_argument("--per", type=int, default=2)
    ap.add_argument("--limit", type=float, default=1800)
    ap.add_argument("--dry-run", action="store_true", help="対象の局面だけを出す")
    args = ap.parse_args()

    with open(args.solve_range) as f:
        targets = choose(json.load(f)["positions"], *args.empties, args.per)
    positions = [load(r) for r in targets]
    if args.dry_run:
        for r, (board, player) in zip(targets, positions):
            print(r["empties"], r["id"], "合法手", len(legal_moves(board, player)), "A", r["wall_sec"], "秒")
        print("合計", len(targets))
        return

    records, history = [], []
    if os.path.exists(args.out):
        with open(args.out) as f:
            old = json.load(f)
        records, history = old["positions"], old["meta"]["runs"]
    done = {r["id"] for r in records}
    run = {"pid": os.getpid(), "started": now(), "ended": None, "end_reason": None, "cpus": CPUS}
    meta = {"edax_options": OPTIONS, "limit_sec": args.limit, "source": args.solve_range,
            "value_unit": "最終石差．value は to_play から，value_black は黒から見た値", "runs": history + [run]}

    def stop(number, frame):
        raise SystemExit(f"signal {number}")

    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, stop)
    save(args.out, meta, records)
    say(f"開始 pid={os.getpid()} 対象 {len(targets)} 局面（済み {len(done)}）CPU {CPUS}")
    reason = "例外"
    try:
        for a, (board, player) in zip(targets, positions):
            if a["id"] in done:
                continue
            rec = {"id": a["id"], "file": a["file"], "ply": a["ply"], "started": now()}
            rec.update(evaluate(args.edax_dir, board, player, args.limit,
                                {"score": a["value"], "move": a["best_move"]}))
            single, total = a["wall_sec"], round(sum(m["wall_sec"] for m in rec["moves"]), 3)
            rec.update(n_moves=len(rec["moves"]), n_timed_out=sum(m["timed_out"] for m in rec["moves"]),
                       a_wall_sec=single, a_edax_sec=a["edax_sec"], children_wall_sum=total,
                       ratio=round(rec["moves_wall_sec"] / single, 3))
            records.append(rec)
            save(args.out, meta, records)
            say(f"空き {rec['empties']} {rec['id']} 合法手 {rec['n_moves']} A {single} 秒 "
                f"全合法手 {rec['moves_wall_sec']} 秒 子の合計 {total} 秒 比 {rec['ratio']} "
                f"打ち切り {rec['n_timed_out']} 検査 {rec['check']}（{len(records)}/{len(targets)}）")
            if rec["check"] and not all(rec["check"].values()):
                reason = "検査に外れたので止めた: " + rec["id"]
                break
        else:
            reason = "対象をすべて処理した"
    except SystemExit as e:
        reason = str(e)
    finally:
        run.update(ended=now(), end_reason=reason)
        save(args.out, meta, records)
        say(f"終了: {reason}")


if __name__ == "__main__":
    main()
