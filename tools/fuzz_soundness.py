#!/usr/bin/env python3
"""Soundness fuzzing for AbstInt.

Generates random programs (with small bounded loops), runs the analysis and
then *concretely* executes the program for every input in a small grid.
Any verdict conflict is reported:

* abstract status SAFE   but a concrete run violates the check  -> UNSOUND (safe)
* refinement REFUTED       but a concrete run violates the check  -> UNSOUND (refuted)
* refinement CONFIRMED     but the witness does not reproduce     -> bad witness

Usage:  python tools/fuzz_soundness.py [--n 100] [--seed 1]
"""
import argparse
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from abstint.runner import analyze_source   # noqa: E402
from abstint.interp import run_cfg         # noqa: E402

CMP = ["<", "<=", ">", ">=", "==", "!="]


def gen_program(rng: random.Random) -> str:
    lines = ["int main(int x, int y) {", "  int a[4];", "  int v;", "  int d;",
             "  int k;"]
    if rng.random() < 0.2:
        lines.append("  if (y > 0) { v = x; }")   # v may stay uninitialized
    else:
        lines.append("  v = x;")
    for _ in range(rng.randint(2, 4)):
        t = rng.random()
        if t < 0.25:
            lines.append("  k = 0;")
            op = rng.choice(["<", "<=", ">", ">="])
            bound = rng.randint(-2, 4)
            step = rng.choice(["+", "-"])
            lines.append("  while (v %s %d && k < 12) { v = v %s 1; k = k + 1; }"
                         % (op, bound, step))
        elif t < 0.55:
            lines.append("  if (v %s %d) { v = v %s %d; } else { v = v %s %d; }"
                         % (rng.choice(CMP), rng.randint(-3, 3),
                            rng.choice(["+", "-"]), rng.randint(1, 3),
                            rng.choice(["+", "-"]), rng.randint(1, 2)))
        elif t < 0.75:
            lines.append("  if (y != 0) { v = v + 1; }")
        else:
            lines.append("  v = v + %d;" % rng.randint(-2, 2))
    r = rng.random()
    if r < 0.3:
        lines.append("  return 100 / (v - 1);")
    elif r < 0.55:
        lines.append("  d = v - 2;")
        lines.append("  return 100 / d;")
    elif r < 0.8:
        lines.append("  a[v] = 1;")
        lines.append("  return v;")
    else:
        lines.append("  assert(v != 3);")
        lines.append("  return v;")
    lines.append("}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--grid", type=int, default=4, help="inputs in [-grid, grid]")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    n_checks = n_conf = n_ref = 0
    issues = []
    for i in range(args.n):
        src = gen_program(rng)
        fr = analyze_source(src, "fuzz%d.c" % i)
        if fr.error:
            continue
        checks = fr.res.checks
        n_checks += len(checks)
        if not checks:
            continue
        # concrete runs over the input grid
        violated = set()   # (kind, line) pairs violated by some concrete run
        for x in range(-args.grid, args.grid + 1):
            for y in range(-args.grid, args.grid + 1):
                events, how = run_cfg(fr.cfg, {"x": x, "y": y}, max_steps=50000)
                if how == "step-limit":
                    continue
                for ev in events:
                    violated.add((ev.kind, ev.line))
        for c in checks:
            hit = (c.kind, c.line) in violated
            if c.status == "SAFE" and hit:
                issues.append(("UNSOUND-SAFE", i, c.line, c.kind))
            if c.refine == "REFUTED" and hit:
                issues.append(("UNSOUND-REFUTED", i, c.line, c.kind))
            if c.refine == "CONFIRMED":
                n_conf += 1
                if c.validated is False:
                    issues.append(("BAD-WITNESS", i, c.line, c.kind))
            if c.refine == "REFUTED":
                n_ref += 1
    print("fuzz: %d programs, %d checks, %d confirmed, %d refuted, %d issues"
          % (args.n, n_checks, n_conf, n_ref, len(issues)))
    for it in issues[:20]:
        print("  ISSUE:", it)
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
