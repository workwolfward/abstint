"""Concrete interpreter over the CFG — used to replay SMT witnesses."""
from __future__ import annotations

from dataclasses import dataclass

from pycparser import c_ast

from .domain import _tdiv
from .frontend import CFG, parse_int


@dataclass
class Event:
    kind: str        # 'div' | 'bounds' | 'assert'
    line: int
    detail: str = ""


def _line(e, default=0) -> int:
    c = getattr(e, "coord", None)
    return c.line if c is not None else default


def run_cfg(cfg: CFG, inputs: dict, max_steps: int = 200000):
    """Execute the program with the given input parameter values.

    Returns (events, how) where `how` is 'returned', 'terminated',
    'error' (an event stopped the execution) or 'step-limit'.
    """
    env = {v: 0 for v in cfg.vars}
    defined = {k for k in inputs if k in env}
    for k, v in inputs.items():
        if k in env:
            env[k] = v
    mem: dict = {}
    events: list[Event] = []

    def ev(e):
        if isinstance(e, c_ast.Constant):
            return parse_int(e.value)
        if isinstance(e, c_ast.ID):
            if e.name not in defined:
                # record the undefined read but keep executing (value stays 0)
                events.append(Event("uninit", _line(e),
                                    "read of uninitialized %s" % e.name))
            return env[e.name]
        if isinstance(e, c_ast.Cast):
            return ev(e.expr)
        if isinstance(e, c_ast.UnaryOp):
            v = ev(e.expr)
            if v is None:
                return None
            if e.op == "-":
                return -v
            if e.op == "+":
                return v
            if e.op == "!":
                return int(v == 0)
            raise NotImplementedError(e.op)
        if isinstance(e, c_ast.BinaryOp):
            op = e.op
            if op == "&&":
                lv = ev(e.left)
                if lv is None:
                    return None
                if lv == 0:
                    return 0
                rv = ev(e.right)
                return None if rv is None else int(rv != 0)
            if op == "||":
                lv = ev(e.left)
                if lv is None:
                    return None
                if lv != 0:
                    return 1
                rv = ev(e.right)
                return None if rv is None else int(rv != 0)
            lv = ev(e.left)
            if lv is None:
                return None
            rv = ev(e.right)
            if rv is None:
                return None
            if op == "+":
                return lv + rv
            if op == "-":
                return lv - rv
            if op == "*":
                return lv * rv
            if op == "/":
                if rv == 0:
                    events.append(Event("div", _line(e), "%d / 0" % lv))
                    return None
                return _tdiv(lv, rv)
            if op == "%":
                if rv == 0:
                    events.append(Event("div", _line(e), "%d %% 0" % lv))
                    return None
                return lv - _tdiv(lv, rv) * rv
            if op == "<":
                return int(lv < rv)
            if op == "<=":
                return int(lv <= rv)
            if op == ">":
                return int(lv > rv)
            if op == ">=":
                return int(lv >= rv)
            if op == "==":
                return int(lv == rv)
            if op == "!=":
                return int(lv != rv)
            raise NotImplementedError(op)
        if isinstance(e, c_ast.TernaryOp):
            c = ev(e.cond)
            if c is None:
                return None
            return ev(e.iftrue) if c != 0 else ev(e.iffalse)
        if isinstance(e, c_ast.ArrayRef):
            idx = ev(e.subscript)
            if idx is None:
                return None
            arr = e.name.name
            size = cfg.arrays[arr]
            if not (0 <= idx < size):
                events.append(Event("bounds", _line(e), "%s[%d] out of [0,%d]"
                                    % (arr, idx, size - 1)))
                return None
            return mem.get((arr, idx), 0)
        raise NotImplementedError(type(e).__name__)

    def uncond_succ(node):
        for (t, c) in cfg.succs[node]:
            if c is None:
                return t
        return None

    node = cfg.entry
    steps = 0
    while True:
        steps += 1
        if steps > max_steps:
            return events, "step-limit"
        st = cfg.nodes[node]
        if st.kind == "return":
            if st.expr is not None and ev(st.expr) is None:
                return events, "error"
            return events, "returned"
        if st.kind == "skip":
            nxt = uncond_succ(node)
            if nxt is None:
                return events, "terminated"
            node = nxt
            continue
        if st.kind == "assign":
            v = ev(st.expr)
            if v is None:
                return events, "error"
            env[st.var] = v
            defined.add(st.var)
            node = uncond_succ(node)
            if node is None:
                return events, "terminated"
            continue
        if st.kind == "assign_array":
            idx = ev(st.index)
            if idx is None:
                return events, "error"
            size = cfg.arrays[st.arr]
            if not (0 <= idx < size):
                events.append(Event("bounds", _line(st.index),
                                    "%s[%d] out of [0,%d]" % (st.arr, idx, size - 1)))
                return events, "error"
            v = ev(st.expr)
            if v is None:
                return events, "error"
            mem[(st.arr, idx)] = v
            node = uncond_succ(node)
            if node is None:
                return events, "terminated"
            continue
        if st.kind == "eval":
            if ev(st.expr) is None:
                return events, "error"
            node = uncond_succ(node)
            if node is None:
                return events, "terminated"
            continue
        if st.kind == "assert":
            v = ev(st.expr)
            if v is None:
                return events, "error"
            if v == 0:
                events.append(Event("assert", st.line, "assertion failed"))
                return events, "error"
            node = uncond_succ(node)
            if node is None:
                return events, "terminated"
            continue
        if st.kind == "guard":
            v = ev(st.expr)
            if v is None:
                return events, "error"
            taken = v != 0
            nxt = None
            for (t, cond) in cfg.succs[node]:
                if cond is None:
                    nxt = t
                elif cond[1] == taken:
                    nxt = t
            if nxt is None:
                return events, "terminated"
            node = nxt
            continue
        raise NotImplementedError(st.kind)
