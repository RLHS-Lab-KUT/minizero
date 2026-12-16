#!/usr/bin/env python3
"""solve_range.py — 空きマスの数ごとに，局面を読み切るノード数と時間を測る（1E の測定 A）．

対象: 渡した記録の局面から重複を除き，盤面で数えた空きマスが --empties の範囲のもの．手番側が
  パスの局面と終局した局面は除く．空き --all-upto 以下は全部，それより多い空きは，記録の名前順に
  並べて等間隔に --sample 局面を取る．
進め方: 空きの少ない順に，1 局面につき Edax を 1 回起動する．--cpus の各 CPU に taskset で固定し，
  CPU の数だけ同時に動かす．どれかが空いたら次の局面を始める（空きの数ごとの待ち合わせはしない）．
止まる条件:
  - 1 局面が --limit 秒を超えたら打ち切る（status = timeout）
  - ある空きの数で対象の半分以上が打ち切りになったら，それより多い空きは始めない．すでに
    動いていたものは止める（status = stopped）
  - 全体が --total 秒を超えるか，SIGTERM / SIGINT を受けたら，動いているものを止めて終わる
出力: 1 局面が終わるたびに --out の JSON 全体を書き直す（別名に書いてから置き換えるので，
  途中で止めても壊れない）．同じ --out でもう一度動かすと，solved と timeout の局面は飛ばす．

記録する時間: wall_sec は起動から終了まで（Edax の初期化を含む），edax_sec は Edax が表示した探索の時間．
どちらも，ほかの CPU で別の局面を同時に解いている状態での値．

使い方: python3 xrl_viz/edax/solve_range.py EDAX_DIR FILE.json [...] --out OUT.json [--dry-run]
"""
import argparse
import collections
import datetime
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from exact_values import OPTIONS, count_empties, parse_row  # noqa: E402
from tree_to_obf import legal_moves, load_plies, to_obf  # noqa: E402


def now():
    return datetime.datetime.now().strftime("%F %T")


def say(text):
    print(f"[{now()}] {text}", flush=True)


def collect(paths, low, high, all_upto, sample):
    """対象の局面を，空きの少ない順に並べて返す．"""
    seen, groups = set(), collections.defaultdict(list)
    for path in sorted(paths):
        name = os.path.splitext(os.path.basename(path))[0]
        for m in load_plies(path):
            board, player = m["board"], m["to_play"]
            empties, obf = count_empties(board), to_obf(board, player)
            if not low <= empties <= high or obf in seen or not legal_moves(board, player):
                continue
            seen.add(obf)
            groups[empties].append({"id": f"{name}:{m['ply']}", "file": path, "ply": m["ply"],
                                    "empties": empties, "to_play": player, "obf": obf})
    out = []
    for empties in sorted(groups):
        g = groups[empties]
        if empties > all_upto and len(g) > sample:
            g = [g[round(i * (len(g) - 1) / (sample - 1))] for i in range(sample)]
        out += g
    return out


class Job:
    """1 局面を解いている Edax のプロセス．"""

    def __init__(self, edax_dir, pos, cpu):
        self.pos, self.cpu, self.started = pos, cpu, now()
        with tempfile.NamedTemporaryFile("w", suffix=".obf", delete=False) as f:
            f.write(pos["obf"] + "\n")
        self.obf, self.out, self.start = f.name, tempfile.TemporaryFile("w+"), time.monotonic()
        # 自分の SIGINT / SIGTERM に巻き込まれないよう，別のセッションにする．止めるのは finish が行う
        self.proc = subprocess.Popen(["taskset", "-c", str(cpu), "./Edax_mod2", "-solve", f.name] + OPTIONS,
                                     cwd=edax_dir, stdout=self.out, stderr=subprocess.DEVNULL,
                                     start_new_session=True)

    def elapsed(self):
        return time.monotonic() - self.start

    def finish(self, status=None):
        """終わったプロセスの結果を読む．status を渡すと，動いていれば止めてその status で記録する．"""
        if status:
            self.proc.kill()
        self.proc.wait()
        rec = dict(self.pos, status=status or "solved", timed_out=status == "timeout", value=None,
                   value_black=None, best_move=None, nodes=None, edax_sec=None,
                   wall_sec=round(self.elapsed(), 3), cpu=self.cpu, started=self.started)
        if not status:
            self.out.seek(0)
            rows = [x for x in self.out.read().splitlines() if re.match(r" *\d+\|", x)]
            try:
                if self.proc.returncode != 0 or len(rows) != 1:
                    raise RuntimeError(f"終了コード {self.proc.returncode}，結果 {len(rows)} 行")
                r = parse_row(rows[0], self.pos["empties"])
                black = 1 if self.pos["to_play"] == "B" else -1
                rec.update(value=r["score"], value_black=black * r["score"], best_move=r["move"],
                           nodes=r["nodes"], edax_sec=r["sec"])
            except RuntimeError as e:
                rec.update(status="error", error=str(e))
        self.out.close()
        os.unlink(self.obf)
        return rec


def save(path, meta, records):
    tmp = path + ".tmp.json"
    with open(tmp, "w") as f:
        json.dump({"meta": meta, "positions": records}, f, ensure_ascii=False, indent=1)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser(description="空きマスの数ごとに，読み切りのノード数と時間を測る")
    ap.add_argument("edax_dir")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--empties", type=int, nargs=2, default=[20, 36], metavar=("LOW", "HIGH"))
    ap.add_argument("--all-upto", type=int, default=26)
    ap.add_argument("--sample", type=int, default=6)
    ap.add_argument("--cpus", default="0,2,4,6,8,10")
    ap.add_argument("--limit", type=float, default=1800)
    ap.add_argument("--total", type=float, default=21600)
    ap.add_argument("--only", help="この識別子の局面だけを解く（動作確認用）")
    ap.add_argument("--dry-run", action="store_true", help="対象の件数だけを出す")
    args = ap.parse_args()

    targets = collect(args.files, *args.empties, args.all_upto, args.sample)
    if args.only:
        targets = [p for p in targets if p["id"] == args.only]
    size = collections.Counter(p["empties"] for p in targets)
    if args.dry_run or not targets:
        for e in sorted(size):
            print(e, size[e], " ".join(p["id"] for p in targets if p["empties"] == e))
        print("合計", len(targets))
        return

    records, history = [], []
    if os.path.exists(args.out):
        with open(args.out) as f:
            old = json.load(f)
        history = old["meta"]["runs"]
        records = [r for r in old["positions"] if r["status"] in ("solved", "timeout")]
    done = {r["id"] for r in records}
    queue = collections.deque(p for p in targets if p["id"] not in done)
    cpus = [int(c) for c in args.cpus.split(",")]
    run = {"pid": os.getpid(), "started": now(), "ended": None, "end_reason": None, "cpus": cpus}
    meta = {"edax_options": OPTIONS, "limit_sec": args.limit, "total_sec": args.total,
            "targets": {str(e): size[e] for e in sorted(size)},
            "value_unit": "最終石差．value は to_play から，value_black は黒から見た値", "runs": history + [run]}
    save(args.out, meta, records)
    say(f"開始 pid={os.getpid()} 対象 {len(targets)} 局面（済み {len(targets) - len(queue)}）CPU {cpus}")

    signals = []
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda number, frame: signals.append(number))
    begin, cutoff, jobs, reason = time.monotonic(), None, {}, None

    def record(job, status=None):
        rec = job.finish(status)
        records.append(rec)
        save(args.out, meta, records)
        say(f"空き {rec['empties']} {rec['id']} {rec['status']} 値 {rec['value']} 手 {rec['best_move']} "
            f"ノード {rec['nodes']} {rec['wall_sec']} 秒 CPU {rec['cpu']}（{len(records)}/{len(targets)}）")

    try:
        while True:
            if signals:
                reason = f"signal {signals[0]}"
            elif time.monotonic() - begin > args.total:
                reason = "全体の上限時間"
            if reason:
                break
            for cpu, job in list(jobs.items()):
                if job.proc.poll() is not None:
                    record(jobs.pop(cpu))
                elif job.elapsed() > args.limit:
                    record(jobs.pop(cpu), "timeout")
            timeouts = collections.Counter(r["empties"] for r in records if r["timed_out"])
            over = [e for e in timeouts if 2 * timeouts[e] >= size[e]]
            if over and (cutoff is None or min(over) < cutoff):
                cutoff = min(over)
                say(f"空き {cutoff} で半分以上が打ち切り（{timeouts[cutoff]}/{size[cutoff]}）．これより多い空きは測らない")
                queue = collections.deque(p for p in queue if p["empties"] <= cutoff)
                for cpu, job in list(jobs.items()):
                    if job.pos["empties"] > cutoff:
                        record(jobs.pop(cpu), "stopped")
            for cpu in cpus:
                if cpu not in jobs and queue:
                    jobs[cpu] = Job(args.edax_dir, queue.popleft(), cpu)
            if not jobs:
                reason = "対象をすべて処理した" if cutoff is None else f"空き {cutoff} までで終了（半分以上が打ち切り）"
                break
            time.sleep(0.02)
    finally:
        for job in jobs.values():
            record(job, "stopped")
        run.update(ended=now(), end_reason=reason or "例外", cutoff_empties=cutoff)
        save(args.out, meta, records)
        say(f"終了: {run['end_reason']}")


if __name__ == "__main__":
    main()
