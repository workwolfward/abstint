"""Command line interface for AbstInt."""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .bench import format_markdown, run_bench
from .runner import analyze_file

def _fmt_witness(c) -> str:
    if c.witness is None:
        return ""
    if not c.witness:
        s = "(no input needed)"
    else:
        s = ", ".join("%s=%d" % (k, v) for k, v in c.witness.items())
    if c.validated:
        s += "  [concrete replay: reproduced]"
    elif c.validated is False:
        s += "  [concrete replay: NOT reproduced]"
    else:
        s += "  [concrete replay: inconclusive (reads an uninitialized value)]"
    return s


def print_result(fr, show_summary=True):
    if fr.error:
        print("%s: ERROR: %s" % (fr.path, fr.error))
        return
    res = fr.res
    print(fr.path)
    for c in res.checks:
        print("  L%-4d %-7s %-9s %s   | %s" % (c.line, c.kind, c.status, c.desc, c.evidence))
        if c.refine:
            w = _fmt_witness(c)
            extra = ("  " + w) if w else ""
            print("        -> SMT: %s%s%s" % (c.refine, extra,
                                               ("  (" + c.note + ")") if c.note else ""))
    if show_summary:
        n_safe = sum(1 for c in res.checks if c.status == "SAFE")
        n_warn = sum(1 for c in res.checks if c.status == "WARNING")
        n_err = sum(1 for c in res.checks if c.status == "ERROR")
        n_conf = sum(1 for c in res.checks if c.refine == "CONFIRMED")
        n_ref = sum(1 for c in res.checks if c.refine == "REFUTED")
        n_unk = sum(1 for c in res.checks if c.refine == "UNKNOWN")
        print("  summary: %d checks — %d safe, %d warning, %d error | "
              "refinement: %d confirmed, %d refuted, %d unknown | fixpoint %d iterations"
              % (len(res.checks), n_safe, n_warn, n_err, n_conf, n_ref, n_unk,
                 res.iterations))


def cmd_check(args):
    fr = analyze_file(args.file, entry=args.entry, smt=not args.no_smt,
                      unroll=args.unroll, max_unroll=args.max_unroll)
    if args.json:
        out = {"file": fr.path, "error": fr.error}
        if fr.res is not None:
            out["iterations"] = fr.res.iterations
            out["checks"] = [dict(line=c.line, kind=c.kind, desc=c.desc,
                                  evidence=c.evidence, status=c.status,
                                  refine=c.refine, witness=c.witness,
                                  validated=c.validated, verdict=c.verdict())
                             for c in fr.res.checks]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if not fr.error else 1
    print_result(fr)
    return 0 if not fr.error else 1


def cmd_bench(args):
    rows, summary, problems = run_bench(args.dir, smt=not args.no_smt,
                                        unroll=args.unroll, max_unroll=args.max_unroll)
    if args.md:
        with open(args.md, "w", encoding="utf-8") as f:
            f.write(format_markdown(rows, summary, problems))
        print("markdown report written to %s" % args.md)
    if args.json:
        print(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False,
                         indent=2, default=str))
    return 0


def main(argv=None):
    try:  # make output UTF-8 on every platform
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    p = argparse.ArgumentParser(prog="abstint",
                                description="AbstInt: interval abstract interpreter "
                                            "with SMT refinement (C subset)")
    p.add_argument("--version", action="version", version="abstint " + __version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("check", help="analyse one C file")
    pc.add_argument("file")
    pc.add_argument("--entry", default="main")
    pc.add_argument("--unroll", type=int, default=8,
                    help="initial max visits per CFG node in symbolic refinement (default 8)")
    pc.add_argument("--max-unroll", type=int, default=64,
                    help="upper bound for iterative deepening (default 64)")
    pc.add_argument("--no-smt", action="store_true", help="skip SMT refinement")
    pc.add_argument("--json", action="store_true")
    pc.set_defaults(func=cmd_check)

    pb = sub.add_parser("bench", help="run the annotated benchmark suite")
    pb.add_argument("dir")
    pb.add_argument("--unroll", type=int, default=8)
    pb.add_argument("--max-unroll", type=int, default=64)
    pb.add_argument("--no-smt", action="store_true")
    pb.add_argument("--md", default=None, help="write a markdown report to this path")
    pb.add_argument("--json", action="store_true")
    pb.set_defaults(func=cmd_bench)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
