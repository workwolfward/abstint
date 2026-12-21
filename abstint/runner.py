"""Glue code: source file -> abstract analysis -> SMT refinement -> verdicts."""
from __future__ import annotations

from dataclasses import dataclass

from .analysis import AnalysisResult, Check, analyze
from .frontend import CFG, Unsupported, build_cfg
from .interp import run_cfg
from .refine import refine


@dataclass
class FileResult:
    path: str
    cfg: CFG | None = None
    res: AnalysisResult | None = None
    error: str | None = None


def analyze_source(src: str, filename: str = "<input>", entry: str = "main",
                   smt: bool = True, unroll: int = 8,
                   narrow_iters: int = 2) -> FileResult:
    try:
        cfg = build_cfg(src, filename=filename, entry=entry)
        res = analyze(cfg, narrow_iters=narrow_iters)
    except Unsupported as e:
        return FileResult(path=filename, error=str(e))

    if smt:
        for c in res.checks:
            if c.status in ("WARNING", "ERROR"):
                try:
                    rr = refine(cfg, c.node, c.kind, c.line, c.col, unroll=unroll)
                except Unsupported as e:  # pragma: no cover - defensive
                    c.refine = "UNKNOWN"
                    c.note = str(e)
                    continue
                c.refine = rr.outcome
                c.witness = rr.witness
                c.note = rr.reason
                if rr.outcome == "CONFIRMED" and rr.witness is not None:
                    events, _how = run_cfg(cfg, rr.witness)
                    c.validated = any(ev.kind == c.kind and ev.line == c.line
                                      for ev in events)
    return FileResult(path=filename, cfg=cfg, res=res)


def analyze_file(path: str, entry: str = "main", smt: bool = True,
                 unroll: int = 8, narrow_iters: int = 2) -> FileResult:
    try:
        with open(path, encoding="utf-8") as f:
            src = f.read()
    except OSError as e:
        return FileResult(path=path, error=str(e))
    return analyze_source(src, filename=path, entry=entry, smt=smt,
                          unroll=unroll, narrow_iters=narrow_iters)
