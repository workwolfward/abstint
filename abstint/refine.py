"""SMT refinement: bounded symbolic exploration of the CFG with Z3.

For every check the abstract interpreter could not prove safe, we search for
an execution path reaching that check with the check violated:

* sat   -> CONFIRMED, with a concrete witness (values of the input parameters)
* unsat -> REFUTED  (no counterexample exists within the unrolling bound)
* bounds exhausted -> UNKNOWN
"""
from __future__ import annotations

from dataclasses import dataclass

import z3
from pycparser import c_ast

from .frontend import CFG, Unsupported, parse_int


@dataclass
class RefineResult:
    outcome: str                 # 'CONFIRMED' | 'REFUTED' | 'UNKNOWN'
    witness: dict | None = None
    reason: str = ""
    states: int = 0
    limit: str = ""              # '' | 'unroll' | 'budget' | 'solver'


def _pos(e, default_line=0) -> tuple[int, int]:
    """(line, column) of an AST node — the identity of a check event."""
    c = getattr(e, "coord", None)
    if c is None:
        return (default_line, 0)
    return (c.line, c.column)


def c_div(a, b):
    """Z3 expression for C integer division (truncation toward zero)."""
    az = z3.If(a >= 0, a, -a)
    bz = z3.If(b >= 0, b, -b)
    q = az / bz
    same = z3.Or(z3.And(a >= 0, b >= 0), z3.And(a < 0, b < 0))
    return z3.If(same, q, -q)


def c_mod(a, b):
    return a - c_div(a, b) * b


class SymEval:
    """Symbolic (path-condition style) evaluation of expressions."""

    def __init__(self, cfg: CFG):
        self.cfg = cfg
        self._fresh = 0

    def _fresh_var(self, prefix="arr"):
        self._fresh += 1
        return z3.Int("%s!%d" % (prefix, self._fresh))

    @staticmethod
    def _guard(checks, g):
        if g is None:
            return checks
        return [(k, ln, col, v, g if gd is None else z3.And(gd, g))
                for (k, ln, col, v, gd) in checks]

    def eval(self, e, env):
        """Returns (z3 Int expression, [check events])."""
        if isinstance(e, c_ast.Constant):
            return z3.IntVal(parse_int(e.value)), []
        if isinstance(e, c_ast.ID):
            if e.name not in env:
                raise Unsupported("unknown variable %r" % e.name)
            return env[e.name], []
        if isinstance(e, c_ast.Cast):
            return self.eval(e.expr, env)
        if isinstance(e, c_ast.UnaryOp):
            v, ck = self.eval(e.expr, env)
            if e.op == "-":
                return -v, ck
            if e.op == "+":
                return v, ck
            if e.op == "!":
                return z3.If(v == 0, 1, 0), ck
            raise Unsupported("unary operator %r" % e.op)
        if isinstance(e, c_ast.BinaryOp):
            return self._eval_bin(e, env)
        if isinstance(e, c_ast.TernaryOp):
            cv, ck0 = self.eval(e.cond, env)
            cond = cv != 0
            av, ck1 = self.eval(e.iftrue, env)
            bv, ck2 = self.eval(e.iffalse, env)
            ck1 = self._guard(ck1, cond)
            ck2 = self._guard(ck2, z3.Not(cond))
            return z3.If(cond, av, bv), ck0 + ck1 + ck2
        if isinstance(e, c_ast.ArrayRef):
            if not isinstance(e.name, c_ast.ID) or e.name.name not in self.cfg.arrays:
                raise Unsupported("subscript of unknown array")
            arr = e.name.name
            size = self.cfg.arrays[arr]
            iv, ck = self.eval(e.subscript, env)
            viol = z3.Or(iv < 0, iv >= size)
            ln, col = _pos(e)
            return self._fresh_var("arr"), ck + [("bounds", ln, col, viol, None)]
        raise Unsupported("expression %s" % type(e).__name__)

    def _eval_bin(self, e, env):
        op = e.op
        if op == "&&":
            lv, ck1 = self.eval(e.left, env)
            cond = lv != 0
            rv, ck2 = self.eval(e.right, env)
            ck2 = self._guard(ck2, cond)
            return z3.If(cond, z3.If(rv != 0, 1, 0), 0), ck1 + ck2
        if op == "||":
            lv, ck1 = self.eval(e.left, env)
            cond = lv != 0
            rv, ck2 = self.eval(e.right, env)
            ck2 = self._guard(ck2, z3.Not(cond))
            return z3.If(cond, 1, z3.If(rv != 0, 1, 0)), ck1 + ck2
        lv, ck1 = self.eval(e.left, env)
        rv, ck2 = self.eval(e.right, env)
        checks = ck1 + ck2
        if op == "+":
            return lv + rv, checks
        if op == "-":
            return lv - rv, checks
        if op == "*":
            return lv * rv, checks
        if op == "/":
            ln, col = _pos(e)
            checks = checks + [("div", ln, col, rv == 0, None)]
            return c_div(lv, rv), checks
        if op == "%":
            ln, col = _pos(e)
            checks = checks + [("div", ln, col, rv == 0, None)]
            return c_mod(lv, rv), checks
        if op == "<":
            return z3.If(lv < rv, 1, 0), checks
        if op == "<=":
            return z3.If(lv <= rv, 1, 0), checks
        if op == ">":
            return z3.If(lv > rv, 1, 0), checks
        if op == ">=":
            return z3.If(lv >= rv, 1, 0), checks
        if op == "==":
            return z3.If(lv == rv, 1, 0), checks
        if op == "!=":
            return z3.If(lv != rv, 1, 0), checks
        raise Unsupported("binary operator %r" % op)

    def sym_bool(self, e, env):
        """Returns (z3 BoolRef, check events) for a condition."""
        if isinstance(e, c_ast.Cast):
            return self.sym_bool(e.expr, env)
        if isinstance(e, c_ast.UnaryOp) and e.op == "!":
            b, ck = self.sym_bool(e.expr, env)
            return z3.Not(b), ck
        if isinstance(e, c_ast.BinaryOp) and e.op == "&&":
            lb, ck1 = self.sym_bool(e.left, env)
            rb, ck2 = self.sym_bool(e.right, env)
            ck2 = self._guard(ck2, lb)
            return z3.And(lb, rb), ck1 + ck2
        if isinstance(e, c_ast.BinaryOp) and e.op == "||":
            lb, ck1 = self.sym_bool(e.left, env)
            rb, ck2 = self.sym_bool(e.right, env)
            ck2 = self._guard(ck2, z3.Not(lb))
            return z3.Or(lb, rb), ck1 + ck2
        if isinstance(e, c_ast.BinaryOp) and e.op in ("<", "<=", ">", ">=", "==", "!="):
            lv, ck1 = self.eval(e.left, env)
            rv, ck2 = self.eval(e.right, env)
            checks = ck1 + ck2
            op = e.op
            b = {"<": lv < rv, "<=": lv <= rv, ">": lv > rv,
                 ">=": lv >= rv, "==": lv == rv, "!=": lv != rv}[op]
            return b, checks
        v, ck = self.eval(e, env)
        return v != 0, ck


def _mk_solver():
    s = z3.Solver()
    s.set("timeout", 5000)
    return s


def _solve(expr, want_model=False):
    """Returns (status, model) where status in {'sat','unsat','unknown'}."""
    s = _mk_solver()
    s.add(expr)
    r = s.check()
    if r == z3.sat:
        return "sat", (s.model() if want_model else None)
    if r == z3.unsat:
        return "unsat", None
    return "unknown", None


def refine(cfg: CFG, target_node: int, target_kind: str, target_line: int,
           target_col: int, unroll: int = 8,
           max_states: int = 20000, max_depth: int = 4000) -> RefineResult:
    """Search for a violation of the check identified by (target_node,
    target_kind, target_line, target_col)."""
    se = SymEval(cfg)
    init_env = {v: z3.Int(v) for v in cfg.vars}
    init_pc = z3.BoolVal(True)

    def witness_from(model):
        w = {}
        for p in cfg.params:
            val = model.eval(init_env[p], model_completion=True)
            try:
                w[p] = val.as_long()
            except AttributeError:
                w[p] = 0
        return w

    def test_target(pc, checks):
        """Returns (witness, solver_unknown, found_event)."""
        found = False
        unk = False
        for (kind, line, col, viol, guard) in checks:
            if (kind, line, col) != (target_kind, target_line, target_col):
                continue
            found = True
            conj = z3.And(pc, viol) if guard is None else z3.And(pc, z3.And(guard, viol))
            st, m = _solve(conj, want_model=True)
            if st == "sat":
                return witness_from(m), False, True
            if st == "unknown":
                unk = True
        return None, unk, found

    stack = [(cfg.entry, init_env, init_pc, {cfg.entry: 1}, 0)]
    states = 0
    trunc_limit = ""          # why exploration was cut: '' | 'unroll' | 'budget'
    solver_unknown = False

    def push(v, env2, pc2, visits, depth):
        nonlocal trunc_limit
        if depth + 1 > max_depth:
            trunc_limit = "budget"
            return
        cnt = visits.get(v, 0) + 1
        if cnt > unroll:
            if trunc_limit == "":
                trunc_limit = "unroll"
            return
        nv = dict(visits)
        nv[v] = cnt
        stack.append((v, env2, pc2, nv, depth + 1))

    while stack:
        node, env, pc, visits, depth = stack.pop()
        states += 1
        if states > max_states:
            trunc_limit = "budget"
            break
        st = cfg.nodes[node]

        if st.kind == "guard":
            b, checks = se.sym_bool(st.expr, env)
            if node == target_node:
                w, unk, found = test_target(pc, checks)
                if w is not None:
                    return RefineResult("CONFIRMED", w, "violating path found", states)
                solver_unknown |= unk
                if not found:
                    solver_unknown = True  # check not found in symbolic encoding
            for (v, cond) in cfg.succs[node]:
                truth = cond[1] if cond is not None else True
                pc2 = z3.And(pc, b if truth else z3.Not(b))
                status, _ = _solve(pc2)
                if status == "unsat":
                    continue
                if status == "unknown":
                    solver_unknown = True
                push(v, env, pc2, visits, depth)
            continue

        if st.kind == "assign":
            val, checks = se.eval(st.expr, env)
            if node == target_node:
                w, unk, found = test_target(pc, checks)
                if w is not None:
                    return RefineResult("CONFIRMED", w, "violating path found", states)
                solver_unknown |= unk
                if not found:
                    solver_unknown = True  # check not found in symbolic encoding
            env2 = dict(env)
            env2[st.var] = val
            for (v, cond) in cfg.succs[node]:
                push(v, env2, pc, visits, depth)
            continue

        if st.kind == "eval":
            _v, checks = se.eval(st.expr, env)
            if node == target_node:
                w, unk, found = test_target(pc, checks)
                if w is not None:
                    return RefineResult("CONFIRMED", w, "violating path found", states)
                solver_unknown |= unk
                if not found:
                    solver_unknown = True  # check not found in symbolic encoding
            for (v, cond) in cfg.succs[node]:
                push(v, env, pc, visits, depth)
            continue

        if st.kind == "assign_array":
            idxv, ck1 = se.eval(st.index, env)
            size = cfg.arrays[st.arr]
            ln, col = _pos(st.index)
            checks = ck1 + [("bounds", ln, col, z3.Or(idxv < 0, idxv >= size), None)]
            _val, ck2 = se.eval(st.expr, env)
            checks = checks + ck2
            if node == target_node:
                w, unk, found = test_target(pc, checks)
                if w is not None:
                    return RefineResult("CONFIRMED", w, "violating path found", states)
                solver_unknown |= unk
                if not found:
                    solver_unknown = True  # check not found in symbolic encoding
            for (v, cond) in cfg.succs[node]:
                push(v, env, pc, visits, depth)
            continue

        if st.kind == "assert":
            b, ck1 = se.sym_bool(st.expr, env)
            ln, col = _pos(st.expr, st.line)
            checks = ck1 + [("assert", ln, col, z3.Not(b), None)]
            if node == target_node:
                w, unk, found = test_target(pc, checks)
                if w is not None:
                    return RefineResult("CONFIRMED", w, "violating path found", states)
                solver_unknown |= unk
                if not found:
                    solver_unknown = True  # check not found in symbolic encoding
            # an assert that passes falls through
            for (v, cond) in cfg.succs[node]:
                push(v, env, pc, visits, depth)
            continue

        if st.kind == "return":
            if st.expr is not None:
                _v, checks = se.eval(st.expr, env)
                if node == target_node:
                    w, unk, found = test_target(pc, checks)
                    if w is not None:
                        return RefineResult("CONFIRMED", w, "violating path found", states)
                    solver_unknown |= unk
                    if not found:
                        solver_unknown = True
            continue

        # skip
        if node == target_node:
            return RefineResult("UNKNOWN", None, "target node has no check", states)
        for (v, cond) in cfg.succs[node]:
            push(v, env, pc, visits, depth)

    if solver_unknown:
        return RefineResult("UNKNOWN", None, "solver returned unknown", states, "solver")
    if trunc_limit == "budget":
        return RefineResult("UNKNOWN", None,
                            "exploration budget exhausted (max_states/max_depth)", states, "budget")
    if trunc_limit == "unroll":
        return RefineResult("UNKNOWN", None,
                            "exploration truncated by the unroll=%d bound" % unroll,
                            states, "unroll")
    return RefineResult("REFUTED", None,
                        "no counterexample; all feasible paths explored (unroll=%d)" % unroll,
                        states)
