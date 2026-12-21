"""Glue code: source file -> abstract analysis -> SMT refinement -> verdicts."""
from __future__ import annotations

from dataclasses import dataclass

from .analysis import AnalysisResult, Check, analyze
from .frontend import CFG, Unsupported, build_cfg
from .interp import run_cfg
from .refine import RefineResult, refine

DEFAULT_UNROLL = 8
DEFAULT_MAX_UNROLL = 64


@dataclass
class FileResult:
    path: str
    cfg: CFG | None = None
    res: AnalysisResult | None = None
    error: str | None = None


def refine_deepening(cfg: CFG, c: Check, unroll: int, max_unroll: int):
    """Iterative deepening: when refinement stops at UNKNOWN because of the
    unroll bound, double the bound and retry (up to max_unroll).

    Returns (RefineResult, unroll_used)."""
    k = unroll
    while True:
        rr = refine(cfg, c.node, c.kind, c.line, c.col, unroll=k)
        if rr.outcome != "UNKNOWN" or rr.limit != "unroll" or k >= max_unroll:
            return rr, k
        k = min(k * 2, max_unroll)


def analyze_source(src: str, filename: str = "<input>", entry: str = "main",
                   smt: bool = True, unroll: int = DEFAULT_UNROLL,
                   narrow_iters: int = 2,
                   max_unroll: int = DEFAULT_MAX_UNROLL) -> FileResult:
    try:
        cfg = build_cfg(src, filename=filename, entry=entry)
        res = analyze(cfg, narrow_iters=narrow_iters)
    except Unsupported as e:
        return FileResult(path=filename, error=str(e))

    if smt:
        for c in res.checks:
            if c.kind == "uninit":
                continue  # definedness is checked by its own may/must analysis
            if c.status in ("WARNING", "ERROR"):
                try:
                    rr, used = refine_deepening(cfg, c, unroll, max_unroll)
                except Unsupported as e:  # pragma: no cover - defensive
                    c.refine = "UNKNOWN"
                    c.note = str(e)
                    continue
                c.refine = rr.outcome
                c.witness = rr.witness
                c.note = rr.reason
                if used != unroll:
                    c.note += " [iterative deepening: unroll %d -> %d]" % (unroll, used)
                if rr.outcome == "CONFIRMED" and rr.witness is not None:
                    events, _how = run_cfg(cfg, rr.witness)
                    if any(ev.kind == c.kind and ev.line == c.line for ev in events):
                        c.validated = True
                    elif any(ev.kind == "uninit" for ev in events):
                        # the path reads an uninitialized variable first: the
                        # concrete replay fixes those to 0, so it is inconclusive
                        c.validated = None
                    else:
                        c.validated = False
    return FileResult(path=filename, cfg=cfg, res=res)


def analyze_file(path: str, entry: str = "main", smt: bool = True,
                 unroll: int = DEFAULT_UNROLL, narrow_iters: int = 2,
                 max_unroll: int = DEFAULT_MAX_UNROLL) -> FileResult:
    try:
        with open(path, encoding="utf-8") as f:
            src = f.read()
    except OSError as e:
        return FileResult(path=path, error=str(e))
    return analyze_source(src, filename=path, entry=entry, smt=smt,
                          unroll=unroll, narrow_iters=narrow_iters,
                          max_unroll=max_unroll)
