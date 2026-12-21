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


def analyze_file(path: str, entry: str = "main", smt: bool = True,
                 unroll: int = 8, narrow_iters: int = 2) -> FileResult:
    try:
        with open(path, encoding="utf-8") as f:
            src = f.read()
        cfg = build_cfg(src, filename=path, entry=entry)
    except Unsupported as e:
        return FileResult(path=path, error=str(e))
    except OSError as e:
        return FileResult(path=path, error=str(e))

    res = analyze(cfg, narrow_iters=narrow_iters)
    if smt:
        for c in res.checks:
            if c.status in ("WARNING", "ERROR"):
                rr = refine(cfg, c.node, c.idx, unroll=unroll)
                c.refine = rr.outcome
                c.witness = rr.witness
                c.note = rr.reason
                if rr.outcome == "CONFIRMED" and rr.witness is not None:
                    events, _how = run_cfg(cfg, rr.witness)
                    c.validated = any(ev.kind == c.kind and ev.line == c.line
                                      for ev in events)
    return FileResult(path=path, cfg=cfg, res=res)
