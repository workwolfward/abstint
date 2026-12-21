"""Benchmark runner: compares abstract-only verdicts with SMT-refined ones."""
from __future__ import annotations

import glob
import os
import re
from .runner import analyze_file

_ANNOT_RE = re.compile(r"//\s*@\s*expect\s*:\s*(safe|bug)\b")


def parse_annotations(src: str) -> dict[int, str]:
    """line -> 'safe' | 'bug'"""
    out = {}
    for i, line in enumerate(src.splitlines(), 1):
        m = _ANNOT_RE.search(line)
        if m:
            out[i] = m.group(1)
    return out


def _bump(stats: dict, key: str):
    stats[key] = stats.get(key, 0) + 1


def run_bench(bench_dir: str, smt: bool = True, unroll: int = 8,
              verbose: bool = True, max_unroll: int = 64):
    """Returns (rows, summary, problems).

    rows: list of dicts describing each check.
    summary: {'abstract': counters, 'refined': counters}
    """
    files = sorted(glob.glob(os.path.join(bench_dir, "*.c")))
    rows = []
    problems = []
    for path in files:
        with open(path, encoding="utf-8") as f:
            src = f.read()
        annots = parse_annotations(src)
        fr = analyze_file(path, smt=smt, unroll=unroll, max_unroll=max_unroll)
        name = os.path.basename(path)
        if fr.error:
            problems.append("%s: %s" % (name, fr.error))
            continue
        res = fr.res
        seen_lines = set()
        for c in res.checks:
            expect = annots.get(c.line)
            seen_lines.add(c.line)
            plain = c.verdict()
            pred_abs = "bug" if c.status in ("WARNING", "ERROR") else "safe"
            rows.append(dict(prog=name, line=c.line, kind=c.kind, desc=c.desc,
                             status=c.status, evidence=c.evidence,
                             refine=c.refine, witness=c.witness,
                             validated=c.validated, verdict=plain,
                             pred_abs=pred_abs, expect=expect))
        for ln, e in annots.items():
            if ln not in seen_lines:
                problems.append("%s:%d: annotated `%s` but no check was reported"
                                % (name, ln, e))

    summary = {"abstract": {"TP": 0, "FP": 0, "FN": 0, "TN": 0, "unknown": 0},
               "refined": {"TP": 0, "FP": 0, "FN": 0, "TN": 0, "unknown": 0}}
    for r in rows:
        exp = r["expect"]
        if exp is None:
            problems.append("%s:%d: check without annotation (%s %s)"
                            % (r["prog"], r["line"], r["kind"], r["desc"]))
            continue
        pa = r["pred_abs"]
        s = summary["abstract"]
        if pa == "bug" and exp == "bug":
            _bump(s, "TP")
        elif pa == "bug" and exp == "safe":
            _bump(s, "FP")
        elif pa == "safe" and exp == "bug":
            _bump(s, "FN")
        else:
            _bump(s, "TN")
        pr = r["verdict"]
        s = summary["refined"]
        if pr == "bug" and exp == "bug":
            _bump(s, "TP")
        elif pr == "bug" and exp == "safe":
            _bump(s, "FP")
        elif pr == "safe" and exp == "bug":
            _bump(s, "FN")
        elif pr == "safe" and exp == "safe":
            _bump(s, "TN")
        else:
            _bump(s, "unknown")

    if verbose:
        width = max([len(r["prog"]) for r in rows] + [7]) + 2
        print("%-*s %5s %-7s %-9s %-11s %-6s %s" % (
            width, "program", "line", "kind", "abstract", "refined", "truth", "ok"))
        for r in rows:
            ok = ""
            if r["expect"] is not None:
                ok = "OK" if r["verdict"] == r["expect"] else "MISS"
            print("%-*s %5d %-7s %-9s %-11s %-6s %s" % (
                width, r["prog"], r["line"], r["kind"], r["status"],
                r["refine"] or "-", r["expect"] or "?", ok))
        print()
        for mode, label in (("abstract", "abstract only  "), ("refined", "with SMT refine")):
            s = summary[mode]
            tp, fp, fn, tn, unk = (s.get(k, 0) for k in ("TP", "FP", "FN", "TN", "unknown"))
            prec = tp / (tp + fp) if tp + fp else float("nan")
            rec = tp / (tp + fn) if tp + fn else float("nan")
            print("%s TP=%d FP=%d FN=%d TN=%d unknown=%d  precision=%.3f recall=%.3f"
                  % (label, tp, fp, fn, tn, unk, prec, rec))
        for p in problems:
            print("!! " + p)
    return rows, summary, problems


def format_markdown(rows, summary, problems) -> str:
    out = []
    out.append("| 程序 | 行 | 类型 | 检查 | 抽象解释 | 精化 | 最终判定 | 真值 | |")
    out.append("|---|---:|---|---|---|---|---|---|---|")
    for r in rows:
        exp = r["expect"] or "?"
        ok = ""
        if r["expect"] is not None:
            ok = "✓" if r["verdict"] == r["expect"] else "✗"
        desc = (r["desc"] or "").replace("|", "\\|")
        witness = ""
        if r["witness"] is not None:
            if r["witness"]:
                pairs = ", ".join("%s=%d" % (k, v) for k, v in r["witness"].items())
                witness = "  witness: " + pairs
            else:
                witness = "  witness: (无输入参数)"
            if r["validated"]:
                witness += " (复现 ✓)"
        out.append("| %s | %d | %s | `%s` | %s | %s%s | %s | %s | %s |" % (
            r["prog"], r["line"], r["kind"], desc, r["status"],
            r["refine"] or "-", witness, r["verdict"], exp, ok))
    out.append("")
    out.append("| 配置 | TP | FP | FN | TN | Unknown | 精确率 | 召回率 |")
    out.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for mode, label in (("abstract", "仅抽象解释（不做 SMT 精化）"),
                        ("refined", "抽象解释 + SMT 精化")):
        s = summary[mode]
        tp, fp, fn, tn, unk = (s.get(k, 0) for k in ("TP", "FP", "FN", "TN", "unknown"))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        out.append("| %s | %d | %d | %d | %d | %d | %.3f | %.3f |" % (
            label, tp, fp, fn, tn, unk, prec, rec))
    if problems:
        out.append("")
        out.append("**问题：**")
        for p in problems:
            out.append("- " + p)
    return "\n".join(out) + "\n"
