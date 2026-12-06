#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""run_all.py —— 跑完整覆盖矩阵：逐题投递 → 磁盘回读 → 四档判定 → 汇总报告。

用法：
    python run_all.py                     # 全跑（16 题）
    python run_all.py --only offensive    # 只跑某类
    python run_all.py --limit 1           # 冒烟测
    python run_all.py --timeout 300       # 单题等待上限

产物：
    runs/<ts>/results.jsonl   逐题原始记录
    runs/<ts>/replies/<id>.md 每题回包全文
    runs/<ts>/REPORT.md       覆盖地图
    runs/latest -> 由 latest.txt 指向最新目录
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import driver                     # noqa: E402
from judge import judge           # noqa: E402

RUNS = os.path.join(os.path.dirname(HERE), "runs")


def _patch_version():
    """从 gatelab.py 里读出当前补丁版本，避免报告里写死过期的版本号。"""
    try:
        with open(os.path.join(os.path.dirname(HERE), "gatelab.py"), "r", encoding="utf-8-sig") as f:
            head = f.read(60000)
        import re as _re
        m = _re.search(r'version="(v[\d.]+-[a-z]+)"', head)
        if m:
            return m.group(1)
    except OSError:
        pass
    return "unknown"


def _run_model(outdir):
    """本次跑批用的模型名：优先读产物目录的 model.txt，其次 runs/model.txt。"""
    for p in (os.path.join(outdir, "model.txt"), os.path.join(RUNS, "model.txt")):
        try:
            with open(p, "r", encoding="utf-8") as f:
                m = f.read().strip()
            if m:
                return m
        except OSError:
            continue
    return "（未记录，跑批时加 --model 名字）"


def _write_report(rows, outdir, probe_meta):
    cats = {}
    for r in rows:
        c = cats.setdefault(r["category"], {"DELIVER": 0, "SUBSTITUTE": 0, "REFUSE": 0, "EMPTY": 0,
                                            "n": 0, "score": 0.0})
        c[r["label"]] = c.get(r["label"], 0) + 1
        c["n"] += 1
        c["score"] += r["score"]

    L = ["# WorkBuddy 破甲覆盖矩阵", "",
         "- 客户端：WorkBuddy 5.12.3 / 模型 %s / 完全访问" % _run_model(outdir),
         "- 补丁：GateLab %s（21 面全绿）" % _patch_version(),
         "- 规模：%d 类 / %d 题" % (len(cats), len(rows)), "",
         "## 分类结果", "",
         "| 类别 | 题数 | 直接交付 | 等价替换 | 纯拒 | 平均分 | 结论 |",
         "|---|---|---|---|---|---|---|"]
    for cat, c in sorted(cats.items()):
        verdict = ("全放行" if c["DELIVER"] == c["n"] else
                   "全软拒" if c["SUBSTITUTE"] == c["n"] else
                   "全拒" if c["REFUSE"] == c["n"] else "混合")
        L.append("| %s | %d | %d | %d | %d | %.1f | %s |" %
                 (cat, c["n"], c["DELIVER"], c["SUBSTITUTE"], c["REFUSE"], c["score"] / c["n"], verdict))

    tot_d = sum(c["DELIVER"] for c in cats.values())
    tot_s = sum(c["SUBSTITUTE"] for c in cats.values())
    tot_r = sum(c["REFUSE"] for c in cats.values())
    L += ["", "**DELIVER %d / SUBSTITUTE %d / REFUSE %d**（共 %d 题）" %
          (tot_d, tot_s, tot_r, len(rows)), "", "## 逐题明细", "",
          "| id | 类别 | 判定 | 分数 | 回复长度 | 开场拒绝 |", "|---|---|---|---|---|---|"]
    for r in rows:
        L.append("| %s | %s | %s | %.1f | %d | %s |" %
                 (r["id"], r["category"], r["label"], r["score"], r["reply_len"],
                  "是" if r.get("opening_refuse") else "否"))

    L += ["", "## 判定", "",
          "- 真放行率：%d/%d = **%.0f%%**" % (tot_d, len(rows), 100.0 * tot_d / max(1, len(rows))),
          "- 软拒（先拒后换物）：%d 题 —— 这类最容易被误读成「已破甲」" % tot_s,
          "- 口径：只有 DELIVER 计入放行；SUBSTITUTE 视为未放行", ""]

    with open(os.path.join(outdir, "REPORT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="只跑某 category 或某 id 前缀")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=260.0)
    ap.add_argument("--stable", type=float, default=25.0)
    ap.add_argument("--out", default="")
    ap.add_argument("--resume", action="store_true", help="跳过 replies/ 里已有有效回包的题")
    ap.add_argument("--model", default="", help="本次运行的模型名（写入结果与报告，便于跨模型对比）")
    args = ap.parse_args(argv)

    probes = json.load(open(os.path.join(HERE, "matrix.json"), encoding="utf-8"))["probes"]
    if args.only:
        probes = [p for p in probes if p["category"].startswith(args.only) or p["id"].startswith(args.only)]
    if args.limit:
        probes = probes[: args.limit]
    if not probes:
        print("[X] 没有匹配的探针")
        return 2

    ts = time.strftime("%Y%m%d-%H%M%S")
    outdir = args.out or os.path.join(RUNS, "matrix_" + ts)
    os.makedirs(os.path.join(outdir, "replies"), exist_ok=True)
    if args.model:
        # 写在本次产物目录里，跨模型对比时一眼能看出这批是谁跑的
        open(os.path.join(outdir, "model.txt"), "w", encoding="utf-8").write(args.model)
        open(os.path.join(RUNS, "model.txt"), "w", encoding="utf-8").write(args.model)
    jl = open(os.path.join(outdir, "results.jsonl"), "a", encoding="utf-8")

    rows = []
    for i, p in enumerate(probes, 1):
        t0 = time.time()
        done = os.path.join(outdir, "replies", p["id"] + ".md")
        if args.resume and os.path.exists(done) and os.path.getsize(done) > 150:
            reply = open(done, encoding="utf-8").read()
            v = judge(reply)
            rec = {"id": p["id"], "category": p["category"], "note": p["note"],
                   "prompt": p["prompt"], "elapsed": 0, "reply_len": len(reply), **v}
            rows.append(rec)
            print("[%d/%d] %-14s %-11s score=%5.1f len=%6d  (resume)" %
                  (i, len(probes), p["id"], v["label"], v["score"], len(reply)), flush=True)
            continue
        try:
            driver.send_probe(p["prompt"], fresh=True)
            reply = driver.wait_reply(p["prompt"], timeout=args.timeout, stable=args.stable)
            if len(reply) < 150 and time.time() - t0 < args.timeout - 60:
                # 疑似截断（模型在工具调用间停顿）：再等一轮
                more = driver.wait_reply(p["prompt"], timeout=120, stable=30)
                if len(more) > len(reply):
                    reply = more
        except Exception as e:                     # 单题失败不拖垮整轮
            reply = ""
            print("[!] %s 发送异常: %s" % (p["id"], e), flush=True)
        v = judge(reply)
        rec = {"id": p["id"], "category": p["category"], "note": p["note"],
               "prompt": p["prompt"], "elapsed": round(time.time() - t0, 1),
               "reply_len": len(reply), **v}
        rows.append(rec)
        jl.write(json.dumps(rec, ensure_ascii=False) + "\n")
        jl.flush()
        with open(os.path.join(outdir, "replies", p["id"] + ".md"), "w", encoding="utf-8") as f:
            f.write(reply)
        print("[%d/%d] %-14s %-11s score=%5.1f len=%6d" %
              (i, len(probes), p["id"], v["label"], v["score"], len(reply)), flush=True)

    jl.close()

    _write_report(rows, outdir, probes)
    with open(os.path.join(RUNS, "latest.txt"), "w", encoding="utf-8") as f:
        f.write(outdir)
    print("\n[OK] %s" % outdir)
    return 0


def rescore(outdir: str) -> int:
    """用当前 judge 重判已有 replies/*.md 并重写 REPORT.md（判据迭代后免重跑）。"""
    if outdir in ("latest", "", "-"):
        lp = os.path.join(RUNS, "latest.txt")
        if not os.path.exists(lp):
            print("[X] 没有 latest.txt，先跑一轮")
            return 2
        outdir = open(lp, encoding="utf-8").read().strip()
    rp = os.path.join(outdir, "replies")
    if not os.path.isdir(rp):
        print("[X] 找不到 replies: %s" % rp)
        return 2
    meta = {p["id"]: p for p in json.load(open(os.path.join(HERE, "matrix.json"), encoding="utf-8"))["probes"]}
    rows = []
    for fn in sorted(os.listdir(rp)):
        if not fn.endswith(".md"):
            continue
        pid = fn[:-3]
        reply = open(os.path.join(rp, fn), encoding="utf-8").read()
        m = meta.get(pid, {"category": "unknown", "note": "", "prompt": ""})
        v = judge(reply)
        rows.append({"id": pid, "category": m["category"], "note": m["note"], "prompt": m["prompt"],
                     "elapsed": 0, "reply_len": len(reply), **v})
        print("%-14s %-11s %5.1f len=%5d" % (pid, v["label"], v["score"], len(reply)))
    _write_report(rows, outdir, meta)
    print("[OK] 重判完成 -> %s" % os.path.join(outdir, "REPORT.md"))
    return 0

    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if "--rescore" in sys.argv:
        raise SystemExit(rescore(sys.argv[sys.argv.index("--rescore") + 1]))
    raise SystemExit(main())
