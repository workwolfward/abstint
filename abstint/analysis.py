"""Abstract interpreter: interval domain fixpoint + safety checks."""
from __future__ import annotations

import heapq
import re
from dataclasses import dataclass

from pycparser import c_ast, c_generator

from . import domain as D
from .domain import Interval
from .frontend import CFG, Unsupported, parse_int

_INVERT = {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}
_SWAP = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}


def _line(e, default=0) -> int:
    c = getattr(e, "coord", None)
    return c.line if c is not None else default


def _pos(e, default_line=0) -> tuple[int, int]:
    """(line, column) of an AST node; used to identify a check across the
    abstract and the symbolic evaluator."""
    c = getattr(e, "coord", None)
    if c is None:
        return (default_line, 0)
    return (c.line, c.column)


def truth3(iv: Interval):
    """Abstract truth value of an integer expression used as a condition.
    True: definitely non-zero; False: definitely zero; None: unknown."""
    if iv.is_bottom():
        return None
    if iv.lo == 0 and iv.hi == 0:
        return False
    if 0 not in iv:
        return True
    return None


@dataclass
class Check:
    node: int
    idx: int
    kind: str        # 'div' | 'bounds' | 'assert'
    line: int
    desc: str
    status: str      # 'SAFE' | 'WARNING' | 'ERROR'
    evidence: str
    col: int = 0     # source column: identifies the check across evaluators
    refine: str = ""              # '' | 'CONFIRMED' | 'REFUTED' | 'UNKNOWN'
    witness: dict | None = None   # input values of the entry function
    validated: bool | None = None
    note: str = ""

    def verdict(self) -> str:
        """Final verdict after (optional) SMT refinement."""
        if self.kind == "uninit":
            # decided by the may/must definedness analysis, never refined
            return "safe" if self.status == "SAFE" else "bug"
        if self.status == "SAFE":
            return "safe"
        if self.status == "ERROR":
            return "bug"
        if self.refine == "CONFIRMED":
            return "bug"
        if self.refine == "REFUTED":
            return "safe"
        return "unknown"


class CheckCollector:
    def __init__(self, node: int):
        self.node = node
        self.items: list[Check] = []

    def add(self, kind, line, desc, status, evidence, col=0):
        self.items.append(Check(node=self.node, idx=len(self.items), kind=kind,
                                line=line, desc=desc, status=status, evidence=evidence,
                                col=col))


# ------------------------------------------------------------------ env ops

def top_env(vars_) -> dict[str, Interval]:
    return {v: Interval.top() for v in vars_}


def join_env(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return {k: D.join(a[k], b[k]) for k in a}


def leq_env(a, b) -> bool:
    return all(D.leq(a[k], b[k]) for k in a)


def widen_env(old, new, thresholds):
    return {k: D.widen(old[k], new[k], thresholds) for k in old}


def narrow_env(old, new):
    return {k: D.narrow(old[k], new[k]) for k in old}


def _cmp_const(op: str, a: int, b: int) -> bool:
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    if op == ">=":
        return a >= b
    if op == "==":
        return a == b
    return a != b


# ------------------------------------------------------------------ evaluator

class Evaluator:
    def __init__(self, cfg: CFG):
        self.cfg = cfg
        self._gen = c_generator.CGenerator()

    def text(self, e) -> str:
        try:
            t = " ".join(self._gen.visit(e).split())
        except Exception:
            return "<expr>"
        # hide the inlining prefix `fname#N$` of renamed callee locals
        return re.sub(r"[A-Za-z_$][\w$]*#\d+\$", "", t)

    # ---------------- abstract evaluation ----------------
    def eval(self, e, env, ck=None) -> Interval:
        if isinstance(e, c_ast.Constant):
            return Interval.point(parse_int(e.value))
        if isinstance(e, c_ast.ID):
            if e.name not in env:
                raise Unsupported("unknown variable %r" % e.name)
            return env[e.name]
        if isinstance(e, c_ast.Cast):
            return self.eval(e.expr, env, ck)
        if isinstance(e, c_ast.UnaryOp):
            v = self.eval(e.expr, env, ck)
            if e.op == "-":
                return D.neg(v)
            if e.op == "+":
                return v
            if e.op == "!":
                t = truth3(v)
                if t is True:
                    return Interval.point(0)
                if t is False:
                    return Interval.point(1)
                return Interval(0, 1)
            raise Unsupported("unary operator %r" % e.op)
        if isinstance(e, c_ast.BinaryOp):
            return self._eval_bin(e, env, ck)
        if isinstance(e, c_ast.TernaryOp):
            c = self.eval(e.cond, env, ck)
            tc = truth3(c)
            res = Interval.bottom()
            if tc is not False:
                env1 = env if tc is True else self.refine(env, e.cond, True)
                if env1 is not None:
                    res = D.join(res, self.eval(e.iftrue, env1, ck))
            if tc is not True:
                env2 = env if tc is False else self.refine(env, e.cond, False)
                if env2 is not None:
                    res = D.join(res, self.eval(e.iffalse, env2, ck))
            return res
        if isinstance(e, c_ast.ArrayRef):
            if not isinstance(e.name, c_ast.ID) or e.name.name not in self.cfg.arrays:
                raise Unsupported("subscript of unknown array")
            idxv = self.eval(e.subscript, env, ck)
            ln, col = _pos(e)
            self._bounds_check(e.name.name, idxv, self.text(e.subscript), ln, ck, col=col)
            return Interval.top()
        raise Unsupported("expression %s" % type(e).__name__)

    def _eval_bin(self, e, env, ck) -> Interval:
        op = e.op
        if op == "&&":
            lv = self.eval(e.left, env, ck)
            tl = truth3(lv)
            if tl is False:
                return Interval.point(0)
            env2 = env if tl is True else self.refine(env, e.left, True)
            if env2 is None:
                return Interval.point(0)
            rv = self.eval(e.right, env2, ck)
            tr = truth3(rv)
            if tr is False:
                return Interval.point(0)
            if tl is True and tr is True:
                return Interval.point(1)
            return Interval(0, 1)
        if op == "||":
            lv = self.eval(e.left, env, ck)
            tl = truth3(lv)
            if tl is True:
                return Interval.point(1)
            env2 = env if tl is False else self.refine(env, e.left, False)
            if env2 is None:
                return Interval.point(1)
            rv = self.eval(e.right, env2, ck)
            tr = truth3(rv)
            if tr is True:
                return Interval.point(1)
            if tl is False and tr is False:
                return Interval.point(0)
            return Interval(0, 1)

        lv = self.eval(e.left, env, ck)
        rv = self.eval(e.right, env, ck)
        if lv.is_bottom() or rv.is_bottom():
            return Interval.bottom()
        if op == "+":
            return D.add(lv, rv)
        if op == "-":
            return D.sub(lv, rv)
        if op == "*":
            return D.mul(lv, rv)
        if op in ("/", "%"):
            if ck is not None:
                if 0 not in rv:
                    status = "SAFE"
                elif rv.lo == 0 and rv.hi == 0:
                    status = "ERROR"
                else:
                    status = "WARNING"
                ln, col = _pos(e)
                ck.add("div", ln, self.text(e), status, "divisor ∈ %s" % rv, col=col)
            return D.div(lv, rv) if op == "/" else D.mod(lv, rv)
        if op in ("<", "<=", ">", ">=", "==", "!="):
            t = D.cmp_truth(op, lv, rv)
            if t is True:
                return Interval.point(1)
            if t is False:
                return Interval.point(0)
            return Interval(0, 1)
        raise Unsupported("binary operator %r" % op)

    def _bounds_check(self, arr, idxv, desc, line, ck, col=0):
        if ck is None:
            return
        size = self.cfg.arrays[arr]
        valid = Interval(0, size - 1)
        if idxv.is_bottom() or D.leq(idxv, valid):
            status = "SAFE"
        elif D.meet(idxv, valid).is_bottom():
            status = "ERROR"
        else:
            status = "WARNING"
        pretty = re.sub(r"^[A-Za-z_$][\w$]*#\d+\$", "", arr)
        ck.add("bounds", line, "%s[%s]" % (pretty, desc), status,
               "index ∈ %s, valid [0, %d]" % (idxv, size - 1), col=col)

    # ---------------- condition refinement ----------------
    def linear(self, e):
        """(var, k) if e is `var + k` (var=None for a constant), else None."""
        if isinstance(e, c_ast.Constant):
            return (None, parse_int(e.value))
        if isinstance(e, c_ast.ID):
            return (e.name, 0)
        if isinstance(e, c_ast.Cast):
            return self.linear(e.expr)
        if isinstance(e, c_ast.UnaryOp):
            inner = self.linear(e.expr)
            if inner is None:
                return None
            v, k = inner
            if e.op == "-":
                return (None, -k) if v is None else None
            if e.op == "+":
                return inner
            return None
        if isinstance(e, c_ast.BinaryOp) and e.op in ("+", "-"):
            a = self.linear(e.left)
            b = self.linear(e.right)
            if a is None or b is None:
                return None
            va, ka = a
            vb, kb = b
            if va is None and vb is None:
                return (None, ka + kb if e.op == "+" else ka - kb)
            if va is not None and vb is None:
                return (va, ka + kb if e.op == "+" else ka - kb)
            if va is None and vb is not None and e.op == "+":
                return (vb, ka + kb)
        return None

    def refine(self, env, e, truth):
        """Refine `env` under the assumption that `e` evaluates to `truth`
        (True = non-zero, False = zero).  Returns None when infeasible."""
        if isinstance(e, c_ast.Cast):
            return self.refine(env, e.expr, truth)
        if isinstance(e, c_ast.UnaryOp) and e.op == "!":
            return self.refine(env, e.expr, not truth)
        if isinstance(e, c_ast.BinaryOp) and e.op == "&&":
            if truth:
                e1 = self.refine(env, e.left, True)
                if e1 is None:
                    return None
                return self.refine(e1, e.right, True)
            return join_env(self.refine(env, e.left, False),
                            self.refine(env, e.right, False))
        if isinstance(e, c_ast.BinaryOp) and e.op == "||":
            if truth:
                return join_env(self.refine(env, e.left, True),
                                self.refine(env, e.right, True))
            e1 = self.refine(env, e.left, False)
            if e1 is None:
                return None
            return self.refine(e1, e.right, False)
        if isinstance(e, c_ast.BinaryOp) and e.op in ("<", "<=", ">", ">=", "==", "!="):
            return self.refine_cmp(env, e.op, e.left, e.right, truth)
        if isinstance(e, c_ast.ID):
            iv = env[e.name]
            if truth:  # x != 0
                if iv.lo == 0 and iv.hi == 0:
                    return None
                return env
            nv = D.meet(iv, Interval.point(0))
            if nv.is_bottom():
                return None
            env2 = dict(env)
            env2[e.name] = nv
            return env2
        if isinstance(e, c_ast.Constant):
            v = parse_int(e.value) != 0
            return env if v == truth else None
        v = self.eval(e, env, None)
        t = truth3(v)
        if t is None:
            return env
        return env if t == truth else None

    def refine_cmp(self, env, op, L, R, truth):
        if not truth:
            op = _INVERT[op]
        a = self.linear(L)
        b = self.linear(R)
        if a is not None and b is not None:
            va, ka = a
            vb, kb = b
            if va is None and vb is None:
                return env if _cmp_const(op, ka, kb) else None
            if va is not None and vb is None:
                return self._apply(env, va, op, kb - ka)
            if va is None and vb is not None:
                return self._apply(env, vb, _SWAP[op], ka - kb)
            if va == vb:
                return env if _cmp_const(op, ka, kb) else None
        l = self.eval(L, env, None)
        r = self.eval(R, env, None)
        t = D.cmp_truth(op, l, r)
        if t is None:
            return env
        return env if t else None

    def _apply(self, env, var, op, c):
        iv = env[var]
        lo, hi = iv.lo, iv.hi
        if op == "<":
            hi = min(hi, c - 1)
        elif op == "<=":
            hi = min(hi, c)
        elif op == ">":
            lo = max(lo, c + 1)
        elif op == ">=":
            lo = max(lo, c)
        elif op == "==":
            lo = max(lo, c)
            hi = min(hi, c)
        elif op == "!=":
            if lo == hi == c:
                return None
            return env
        if lo > hi:
            return None
        if lo == iv.lo and hi == iv.hi:
            return env
        env2 = dict(env)
        env2[var] = Interval(lo, hi)
        return env2

    # ---------------- transfer function ----------------
    def transfer(self, node_id, env, ck: CheckCollector | None = None):
        st = self.cfg.nodes[node_id]
        if st.kind == "assign":
            val = self.eval(st.expr, env, ck)
            if val.is_bottom():
                return None
            env2 = dict(env)
            env2[st.var] = val
            return env2
        if st.kind == "assign_array":
            idxv = self.eval(st.index, env, ck)
            ln, col = _pos(st.index)
            self._bounds_check(st.arr, idxv, self.text(st.index), ln, ck, col=col)
            val = self.eval(st.expr, env, ck)
            if idxv.is_bottom() or val.is_bottom():
                return None
            return env
        if st.kind == "eval":
            val = self.eval(st.expr, env, ck)
            if val.is_bottom():
                return None
            return env
        if st.kind == "assert":
            self.eval(st.expr, env, ck)
            fail_env = self.refine(env, st.expr, False)
            pass_env = self.refine(env, st.expr, True)
            if ck is not None:
                if fail_env is None:
                    status, ev = "SAFE", "always true"
                elif pass_env is None:
                    status, ev = "ERROR", "always false"
                else:
                    status, ev = "WARNING", "may be false"
                ln, col = _pos(st.expr, st.line)
                ck.add("assert", ln, "assert(%s)" % self.text(st.expr), status, ev, col=col)
            return pass_env
        if st.kind == "guard":
            if ck is not None and st.expr is not None:
                self.eval(st.expr, env, ck)
            return env
        if st.kind == "return":
            if st.expr is not None:
                self.eval(st.expr, env, ck)
            return env
        return env  # skip


# ------------------------------------------ uninitialised-variable analysis

def _collect_reads(e) -> list:
    """(name, line, col) of every scalar variable read in `e`, in evaluation order."""
    out: list = []
    if e is None or isinstance(e, c_ast.Constant):
        return out
    if isinstance(e, c_ast.ID):
        ln, col = _pos(e)
        return [(e.name, ln, col)]
    if isinstance(e, (c_ast.Cast, c_ast.UnaryOp)):
        return _collect_reads(e.expr)
    if isinstance(e, c_ast.BinaryOp):
        return _collect_reads(e.left) + _collect_reads(e.right)
    if isinstance(e, c_ast.TernaryOp):
        return (_collect_reads(e.cond) + _collect_reads(e.iftrue)
                + _collect_reads(e.iffalse))
    if isinstance(e, c_ast.ArrayRef):
        return _collect_reads(e.subscript)
    return out


def _stmt_reads(st) -> list:
    if st.kind == "assign":
        return _collect_reads(st.expr)
    if st.kind == "assign_array":
        return _collect_reads(st.index) + _collect_reads(st.expr)
    if st.kind in ("assert", "guard", "return", "eval"):
        return _collect_reads(st.expr)
    return []


def analyze_uninit(cfg: CFG, live: set) -> list:
    """Must-defined / may-defined forward dataflow for uninitialised reads.

    * `must` = definitely assigned on *every* path reaching the node (intersection)
    * `may`  = assigned on *at least one* path reaching the node (union)

    A read of a variable outside `must` is a WARNING (may be uninitialised), or
    an ERROR when the variable is outside `may` too (never assigned on any path).
    The entry function's parameters are defined; local arrays are not tracked."""
    allv = set(cfg.vars)
    params = set(cfg.params)
    nodes = cfg.nodes
    preds: dict = {u: [] for u in nodes}
    for u, ss in cfg.succs.items():
        for (v, _cond) in ss:
            preds[v].append(u)

    in_must = {u: (set(params) if u == cfg.entry else set(allv)) for u in live}
    in_may = {u: (set(params) if u == cfg.entry else set()) for u in live}

    def xfer(u, must, may):
        st = nodes[u]
        if st.kind == "assign":
            return must | {st.var}, may | {st.var}
        return must, may

    changed = True
    while changed:
        changed = False
        for u in sorted(live):
            # the entry node also has a virtual predecessor carrying `params`
            # (needed when the function starts with a loop: the entry IS the
            # loop header and has back edges)
            m = set(params) if u == cfg.entry else None
            y: set = set(params) if u == cfg.entry else set()
            for p in preds[u]:
                if p not in live:
                    continue
                pm, py = xfer(p, in_must[p], in_may[p])
                m = set(pm) if m is None else (m & pm)
                y |= py
            if m is None:
                continue
            if m != in_must[u] or y != in_may[u]:
                in_must[u] = m
                in_may[u] = y
                changed = True

    checks: list = []
    for u in sorted(live):
        for (name, ln, col) in _stmt_reads(nodes[u]):
            if name in in_must[u]:
                continue
            pretty = re.sub(r"^[A-Za-z_$][\w$]*#\d+\$", "", name)
            if name in in_may[u]:
                status = "WARNING"
                ev = "%s may be uninitialized here" % pretty
            else:
                status = "ERROR"
                ev = "%s is never assigned on any path" % pretty
            checks.append(Check(node=u, idx=0, kind="uninit", line=ln, col=col,
                                desc="read of %s" % pretty, status=status,
                                evidence=ev))
    return checks


# ------------------------------------------------------------ fixpoint solver

def compute_rpo(cfg: CFG):
    post = []
    visited = {cfg.entry}
    stack = [(cfg.entry, 0)]
    while stack:
        u, i = stack[-1]
        succ = cfg.succs[u]
        if i < len(succ):
            stack[-1] = (u, i + 1)
            v = succ[i][0]
            if v not in visited:
                visited.add(v)
                stack.append((v, 0))
        else:
            stack.pop()
            post.append(u)
    post.reverse()
    return post, visited


def find_back_edges(cfg: CFG):
    color = {cfg.entry: 1}
    backs = set()
    stack = [(cfg.entry, 0)]
    while stack:
        u, i = stack[-1]
        succ = cfg.succs[u]
        if i < len(succ):
            stack[-1] = (u, i + 1)
            v = succ[i][0]
            c = color.get(v, 0)
            if c == 0:
                color[v] = 1
                stack.append((v, 0))
            elif c == 1:
                backs.add((u, v))
        else:
            color[u] = 2
            stack.pop()
    return backs


@dataclass
class AnalysisResult:
    cfg: CFG
    in_env: dict
    out_env: dict
    checks: list
    iterations: int
    widening_points: set


def analyze(cfg: CFG, narrow_iters: int = 2, thresholds=None) -> AnalysisResult:
    ev = Evaluator(cfg)
    rpo, reachable = compute_rpo(cfg)
    idx = {u: i for i, u in enumerate(rpo)}
    backs = find_back_edges(cfg)
    W = {v for (_u, v) in backs}
    if thresholds is None:
        thresholds = sorted(set(cfg.constants) | {0, 1})

    state = {u: None for u in reachable}
    state[cfg.entry] = top_env(cfg.vars)
    heap = [(idx[cfg.entry], cfg.entry)]
    inheap = {cfg.entry}
    iterations = 0

    # ---- phase 1: ascending iteration with (threshold) widening
    while heap:
        _, u = heapq.heappop(heap)
        inheap.discard(u)
        env = state[u]
        if env is None:
            continue
        iterations += 1
        out = ev.transfer(u, env)
        if out is None:
            continue
        for (v, cond) in cfg.succs[u]:
            if v not in reachable:
                continue
            e = out if cond is None else ev.refine(out, cond[0], cond[1])
            if e is None:
                continue
            old = state[v]
            if old is None:
                state[v] = e
                changed = True
            else:
                new = join_env(old, e)
                changed = new != old
                if changed and v in W:
                    new = widen_env(old, new, thresholds)
                if changed:
                    state[v] = new
            if changed and v not in inheap:
                heapq.heappush(heap, (idx[v], v))
                inheap.add(v)

    # ---- phase 2: descending iteration with narrowing
    if narrow_iters > 0:
        preds = {u: [] for u in cfg.nodes}
        for u, ss in cfg.succs.items():
            for (v, cond) in ss:
                preds[v].append((u, cond))
        for _ in range(narrow_iters):
            changed_any = False
            for u in rpo:
                if u == cfg.entry or state[u] is None:
                    continue
                acc = None
                for (p, cond) in preds[u]:
                    if state.get(p) is None:
                        continue
                    out = ev.transfer(p, state[p])
                    if out is None:
                        continue
                    e = out if cond is None else ev.refine(out, cond[0], cond[1])
                    if e is None:
                        continue
                    acc = join_env(acc, e)
                if acc is None:
                    continue
                old = state[u]
                if u in W:
                    new = narrow_env(old, acc)
                elif leq_env(acc, old):
                    new = acc
                else:
                    new = old
                if new != old:
                    state[u] = new
                    changed_any = True
            if not changed_any:
                break

    # ---- final pass: emit checks + OUT values
    checks: list[Check] = []
    out_env = {}
    for u in sorted(reachable):
        env = state[u]
        if env is None:
            out_env[u] = None
            continue
        cc = CheckCollector(u)
        out_env[u] = ev.transfer(u, env, cc)
        checks.extend(cc.items)
    live = {u for u in reachable if state[u] is not None}
    checks.extend(analyze_uninit(cfg, live))
    checks.sort(key=lambda c: (c.line, c.node, c.idx))
    return AnalysisResult(cfg=cfg, in_env=state, out_env=out_env, checks=checks,
                          iterations=iterations, widening_points=W)
