import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from abstint import domain as D
from abstint.analysis import analyze
from abstint.bench import run_bench
from abstint.domain import Interval
from abstint.frontend import build_cfg
from abstint.interp import run_cfg
from abstint.refine import refine
from abstint.runner import analyze_source

INF = D.INF


class DomainTests(unittest.TestCase):
    def test_constructors(self):
        self.assertTrue(Interval.bottom().is_bottom())
        self.assertTrue(Interval.top().is_top())
        self.assertEqual(Interval.point(3), Interval(3, 3))
        self.assertIn(5, Interval(0, 10))
        self.assertNotIn(11, Interval(0, 10))

    def test_lattice(self):
        a, b = Interval(0, 3), Interval(2, 10)
        self.assertEqual(D.join(a, b), Interval(0, 10))
        self.assertEqual(D.meet(a, b), Interval(2, 3))
        self.assertTrue(D.leq(a, D.join(a, b)))
        self.assertFalse(D.leq(b, a))
        self.assertTrue(D.leq(Interval.bottom(), a))

    def test_arith(self):
        self.assertEqual(D.add(Interval(0, 1), Interval(2, 3)), Interval(2, 4))
        self.assertEqual(D.sub(Interval(5, 5), Interval(1, 3)), Interval(2, 4))
        self.assertEqual(D.mul(Interval(-2, 3), Interval(2, 4)), Interval(-8, 12))
        self.assertEqual(D.mul(Interval(0, 0), Interval.top()), Interval(0, 0))
        self.assertEqual(D.neg(Interval(-1, 5)), Interval(-5, 1))

    def test_div_truncates_toward_zero(self):
        self.assertEqual(D.div(Interval(-7, -7), Interval(2, 2)), Interval(-3, -3))
        self.assertEqual(D.div(Interval(7, 7), Interval(-2, -2)), Interval(-3, -3))
        self.assertEqual(D.div(Interval(10, 10), Interval(1, 10)), Interval(1, 10))
        self.assertTrue(D.div(Interval(1, 5), Interval(0, 0)).is_bottom())
        # hull over the two non-zero parts
        self.assertEqual(D.div(Interval(1, 5), Interval(-1, 1)), Interval(-5, 5))

    def test_mod(self):
        self.assertEqual(D.mod(Interval(0, 10), Interval(2, 2)), Interval(0, 1))
        self.assertEqual(D.mod(Interval(0, 10), Interval(-2, -2)), Interval(-1, 1))

    def test_cmp(self):
        self.assertIs(D.cmp_truth("<", Interval(0, 1), Interval(5, 9)), True)
        self.assertIs(D.cmp_truth("<", Interval(0, 9), Interval(5, 9)), None)
        self.assertIs(D.cmp_truth("==", Interval(3, 3), Interval(3, 3)), True)
        self.assertIs(D.cmp_truth("==", Interval(0, 3), Interval(4, 9)), False)

    def test_widen_with_thresholds(self):
        ts = [0, 1, 100]
        self.assertEqual(D.widen(Interval(0, 0), Interval(0, 1), ts), Interval(0, 1))
        self.assertEqual(D.widen(Interval(0, 1), Interval(0, 2), ts), Interval(0, 100))
        self.assertEqual(D.widen(Interval(0, 100), Interval(0, 101), ts), Interval(0, INF))
        self.assertEqual(D.widen(Interval(0, 5), Interval(-1, 5), ts), Interval(-INF, 5))

    def test_narrow(self):
        self.assertEqual(D.narrow(Interval(0, INF), Interval(0, 100)), Interval(0, 100))
        self.assertEqual(D.narrow(Interval(0, INF), Interval(-INF, 100)), Interval(0, 100))
        self.assertEqual(D.narrow(Interval(0, 100), Interval(0, INF)), Interval(0, 100))


SIMPLE = """\
int main() {
  int a[10];
  int i;
  i = 0;
  while (i < 10) {
    a[i] = i;
    i = i + 1;
  }
  return 0;
}
"""


class AnalysisTests(unittest.TestCase):
    def test_cfg_shapes(self):
        cfg = build_cfg(SIMPLE, "t.c")
        kinds = {st.kind for st in cfg.nodes.values()}
        self.assertIn("guard", kinds)
        self.assertIn("assign_array", kinds)
        self.assertEqual(cfg.arrays, {"a": 10})
        self.assertEqual(cfg.params, [])

    def test_safe_loop_is_proved(self):
        cfg = build_cfg(SIMPLE, "t.c")
        res = analyze(cfg)
        self.assertEqual(len(res.checks), 1)
        c = res.checks[0]
        self.assertEqual((c.kind, c.status), ("bounds", "SAFE"))
        self.assertEqual(c.evidence, "index ∈ [0, 9], valid [0, 9]")

    def test_loop_exit_is_exact(self):
        src = "int main() { int i; i = 0; while (i < 10) { i = i + 1; } return i; }"
        cfg = build_cfg(src, "t.c")
        res = analyze(cfg)
        # find the node right after the loop (the return node) and its env
        ret = [u for u, st in cfg.nodes.items() if st.kind == "return"][0]
        self.assertEqual(res.in_env[ret]["i"], Interval(10, 10))

    def test_division_warning_and_error(self):
        src = "int main(int x) { int y; y = x - 1; return 10 / y; }"
        res = analyze(build_cfg(src, "t.c"))
        self.assertEqual(res.checks[0].status, "WARNING")

        src2 = "int main() { int x; x = 5; return x / 0; }"
        res2 = analyze(build_cfg(src2, "t.c"))
        self.assertEqual(res2.checks[0].status, "ERROR")

    def test_dead_branch_has_no_checks(self):
        src = ("int main(int x) { if (x > 5 && x < 3) { return 10 / x; } return 0; }")
        res = analyze(build_cfg(src, "t.c"))
        self.assertEqual(res.checks, [])

    def test_assert_refines_following_state(self):
        src = ("int main(int x) { if (x > 0) { assert(x > 0); } return 0; }")
        res = analyze(build_cfg(src, "t.c"))
        self.assertEqual([c.status for c in res.checks], ["SAFE"])


class RefineTests(unittest.TestCase):
    def _first_check(self, src):
        cfg = build_cfg(src, "t.c")
        res = analyze(cfg)
        return cfg, res.checks

    def test_confirmed_with_witness(self):
        cfg, checks = self._first_check(
            "int main(int x) { int y; y = x - 1; return 10 / y; }")
        c = checks[0]
        rr = refine(cfg, c.node, c.kind, c.line, c.col)
        self.assertEqual(rr.outcome, "CONFIRMED")
        self.assertEqual(rr.witness, {"x": 1})

    def test_refuted_relational(self):
        cfg, checks = self._first_check(
            "int main(int x, int y) { int a[10]; "
            "if (x == y && x >= 0) { a[x - y] = 1; } return 0; }")
        c = checks[0]
        self.assertEqual(c.status, "WARNING")
        rr = refine(cfg, c.node, c.kind, c.line, c.col)
        self.assertEqual(rr.outcome, "REFUTED")

    def test_refuted_short_circuit(self):
        cfg, checks = self._first_check(
            "int main(int x) { if (x != 0 && 10 / x > 1) { return 1; } return 0; }")
        c = checks[0]
        self.assertEqual(c.kind, "div")
        self.assertEqual(refine(cfg, c.node, c.kind, c.line, c.col).outcome, "REFUTED")

    def test_unknown_when_bound_too_small(self):
        cfg, checks = self._first_check(
            "int main() { int a[10]; int i; i = 0; while (i < 10) { if (i >= 10) a[i] = 0; "
            "i = i + 1; } return 0; }")
        # force a warning: widen the container? use a program needing many unrolls
        src = ("int main() { int a[10]; int i; int k; i = 0; k = 10; "
               "while (i < k) { a[i] = 0; i = i + 1; k = k - 1; } return 0; }")
        cfg = build_cfg(src, "t.c")
        res = analyze(cfg)
        c = res.checks[0]
        self.assertEqual(c.status, "WARNING")
        rr = refine(cfg, c.node, c.kind, c.line, c.col, unroll=3)
        self.assertEqual(rr.outcome, "UNKNOWN")
        rr = refine(cfg, c.node, c.kind, c.line, c.col, unroll=8)
        self.assertEqual(rr.outcome, "REFUTED")

    def test_check_identity_uses_source_position(self):
        """Regression: `(0 && 10/x) || (10/d > 1)` — the abstract evaluator
        short-circuits the left `&&` and emits no check for 10/x, while the
        symbolic one still builds a (guarded) event for it on the same line.
        Matching by index would test the wrong check and wrongly REFUTE a real
        bug; matching by (kind, line, col) keeps them apart."""
        src = ("int main(int x, int y) { int d; d = x - y; "
               "if ((0 && 10 / x) || (10 / d > 1)) { return 1; } return 0; }")
        fr = analyze_source(src, "t.c")
        self.assertEqual(len(fr.res.checks), 1)
        c = fr.res.checks[0]
        self.assertEqual(c.kind, "div")
        self.assertEqual(c.refine, "CONFIRMED")
        self.assertTrue(c.validated)


class RunnerTests(unittest.TestCase):
    def test_unsupported_operator_reports_error_not_crash(self):
        fr = analyze_source("int main(int x) { x = x & 1; return x; }", "t.c")
        self.assertIsNotNone(fr.error)
        self.assertIn("&", fr.error)


class InterpTests(unittest.TestCase):
    def test_replay_div(self):
        cfg = build_cfg("int main(int x) { int y; y = x - 1; return 10 / y; }", "t.c")
        events, how = run_cfg(cfg, {"x": 1})
        self.assertEqual(how, "error")
        self.assertEqual([(e.kind, e.line) for e in events], [("div", 1)])

    def test_replay_safe(self):
        cfg = build_cfg(SIMPLE, "t.c")
        events, how = run_cfg(cfg, {})
        self.assertEqual((events, how), ([], "returned"))


class CallTests(unittest.TestCase):
    def test_call_is_inlined_and_refined(self):
        src = ("int ten_over(int v) { return 10 / v; }\n"
               "int main(int x) { return ten_over(x - 1); }\n")
        fr = analyze_source(src, "t.c")
        self.assertIsNone(fr.error)
        self.assertEqual(len(fr.res.checks), 1)
        c = fr.res.checks[0]
        self.assertEqual((c.kind, c.status, c.refine), ("div", "WARNING", "CONFIRMED"))
        self.assertTrue(c.validated)

    def test_call_keeps_callee_locals_apart(self):
        src = ("int inc(int u) { return u + 1; }\n"
               "int twice(int v) { int t; t = inc(v); return inc(t); }\n"
               "int main(int x) { int r; int a[4]; r = twice(x); a[r] = 0; return 0; }\n")
        fr = analyze_source(src, "t.c")
        self.assertIsNone(fr.error)
        c = fr.res.checks[0]
        self.assertEqual((c.kind, c.refine), ("bounds", "CONFIRMED"))
        self.assertTrue(c.validated)

    def test_callee_array_and_loop(self):
        src = ("int fill() { int a[4]; int i; i = 0; while (i < 4) "
               "{ a[i] = i; i = i + 1; } return 0; }\n"
               "int main() { return fill(); }\n")
        fr = analyze_source(src, "t.c")
        self.assertEqual([(c.kind, c.status) for c in fr.res.checks], [("bounds", "SAFE")])

    def test_recursion_is_reported(self):
        src = ("int down(int v) { return down(v - 1); }\n"
               "int main(int x) { return down(x); }\n")
        fr = analyze_source(src, "t.c")
        self.assertIsNotNone(fr.error)
        self.assertIn("call depth", fr.error)


class DeepeningTests(unittest.TestCase):
    REFUTE_SRC = ("int main() { int a[16]; int i; int k; i = 0; k = 16; "
                  "while (i < k) { a[i] = 0; i = i + 1; k = k - 1; } return 0; }")
    CONFIRM_SRC = ("int main(int n) { int a[10]; int i; i = 0; "
                   "while (i < n) { a[i] = 0; i = i + 1; } return 0; }")

    def test_unroll_limit_is_reported(self):
        cfg = build_cfg(self.REFUTE_SRC, "t.c")
        res = analyze(cfg)
        c = res.checks[0]
        rr = refine(cfg, c.node, c.kind, c.line, c.col, unroll=8)
        self.assertEqual((rr.outcome, rr.limit), ("UNKNOWN", "unroll"))

    def test_deepening_refutes(self):
        fr = analyze_source(self.REFUTE_SRC, "t.c", unroll=8, max_unroll=64)
        c = fr.res.checks[0]
        self.assertEqual(c.refine, "REFUTED")
        self.assertIn("deepening", c.note)
        self.assertIn("8 -> 16", c.note)

    def test_deepening_confirms_with_witness(self):
        fr = analyze_source(self.CONFIRM_SRC, "t.c", unroll=8, max_unroll=64)
        c = fr.res.checks[0]
        self.assertEqual(c.refine, "CONFIRMED")
        self.assertEqual(c.witness, {"n": 11})
        self.assertTrue(c.validated)

    def test_deepening_stops_at_max_unroll(self):
        fr = analyze_source(self.REFUTE_SRC, "t.c", unroll=8, max_unroll=8)
        self.assertEqual(fr.res.checks[0].refine, "UNKNOWN")


class UninitTests(unittest.TestCase):
    def _checks(self, src, smt=False):
        fr = analyze_source(src, "t.c", smt=smt)
        self.assertIsNone(fr.error)
        return fr.res.checks

    def test_maybe_uninitialized(self):
        cs = self._checks("int main(int y) { int x; if (y > 0) { x = 1; } return x; }",
                          smt=True)
        self.assertEqual([(c.kind, c.status) for c in cs], [("uninit", "WARNING")])
        self.assertEqual(cs[0].verdict(), "bug")
        self.assertEqual(cs[0].refine, "")   # uninit is not sent to the SMT refiner

    def test_definitely_uninitialized(self):
        cs = self._checks("int main() { int x; return x; }")
        self.assertEqual([(c.kind, c.status, c.verdict()) for c in cs],
                         [("uninit", "ERROR", "bug")])

    def test_defined_before_use_is_silent(self):
        self.assertEqual(self._checks("int main(int y) { int x; x = y + 1; return x; }"), [])

    def test_parameters_are_defined(self):
        self.assertEqual(self._checks("int main(int a) { return a + 1; }"), [])

    def test_loop_read_before_write(self):
        cs = self._checks("int main(int n) { int i; while (i < n) { i = 1; } return 0; }")
        self.assertEqual([(c.kind, c.status) for c in cs], [("uninit", "WARNING")])

    def test_callee_locals_start_undefined(self):
        cs = self._checks("int f() { int t; return t; } int main() { return f(); }")
        self.assertEqual([(c.kind, c.status) for c in cs], [("uninit", "ERROR")])


class ConstructTests(unittest.TestCase):
    """Syntax coverage: for / do-while / break / continue / ternary / compound
    assignment / ++ / % / || / ! / multiple parameters."""

    def _checks(self, src, smt=False):
        fr = analyze_source(src, "t.c", smt=smt)
        self.assertIsNone(fr.error)
        return fr.res.checks

    def test_for_continue(self):
        src = ("int main() { int a[5]; int i; for (i = 0; i < 5; i++) { "
               "if (i == 3) { continue; } a[i] = i; } return 0; }")
        self.assertEqual([(c.kind, c.status) for c in self._checks(src)],
                         [("bounds", "SAFE")])

    def test_do_while(self):
        src = ("int main() { int a[4]; int i; i = 0; do { a[i] = i; i = i + 1; } "
               "while (i < 4); return 0; }")
        self.assertEqual([(c.kind, c.status) for c in self._checks(src)],
                         [("bounds", "SAFE")])

    def test_break_needs_smt_to_refute(self):
        src = ("int main() { int a[4]; int i; i = 0; while (i < 10) { "
               "if (i == 4) { break; } a[i] = 0; i = i + 1; } return 0; }")
        self.assertEqual(self._checks(src, smt=False)[0].status, "WARNING")
        c = self._checks(src, smt=True)[0]
        self.assertEqual((c.status, c.refine), ("WARNING", "REFUTED"))

    def test_ternary_and_disequality(self):
        src = ("int main(int x, int y) { int d; d = x > y ? x - y : y - x; "
               "if (d == 0) { return 0; } return 10 / d; }")
        c = self._checks(src, smt=True)[0]
        self.assertEqual((c.kind, c.status, c.refine), ("div", "WARNING", "REFUTED"))

    def test_mod_records_div_check(self):
        cs = self._checks("int main(int n) { return n % 2; }")
        self.assertEqual([(c.kind, c.status) for c in cs], [("div", "SAFE")])

    def test_not_operator_guard(self):
        src = "int main(int x) { if (!(x == 0)) { return 10 / x; } return 0; }"
        c = self._checks(src, smt=True)[0]
        self.assertEqual((c.kind, c.status, c.refine), ("div", "WARNING", "REFUTED"))

    def test_three_parameters(self):
        src = ("int main(int a, int b, int c) { int t[10]; "
               "if (a >= 0 && b >= 0 && c >= 0 && a + b + c <= 9) "
               "{ t[a + b + c] = 1; } return 0; }")
        c = self._checks(src, smt=True)[0]
        self.assertEqual((c.kind, c.status, c.refine), ("bounds", "WARNING", "REFUTED"))

    def test_assert_confirmed_with_witness(self):
        c = self._checks("int main(int x) { assert(x >= 0); return 0; }", smt=True)[0]
        self.assertEqual((c.kind, c.status, c.refine), ("assert", "WARNING", "CONFIRMED"))
        self.assertTrue(c.validated)


class BenchTests(unittest.TestCase):
    def test_bench_summary(self):
        rows, summary, problems = run_bench(
            os.path.join(ROOT, "benchmarks"), verbose=False)
        self.assertEqual(problems, [])
        ab, rf = summary["abstract"], summary["refined"]
        self.assertEqual((ab["TP"], ab["FP"], ab["FN"], ab["TN"]), (14, 10, 0, 9))
        self.assertEqual((rf["TP"], rf["FP"], rf["FN"], rf["TN"], rf["unknown"]),
                         (14, 0, 0, 19, 0))
        self.assertTrue(all(r["verdict"] == r["expect"] for r in rows))


if __name__ == "__main__":
    unittest.main()
