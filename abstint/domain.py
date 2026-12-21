"""Abstract domain for AbstInt: integer intervals with widening / narrowing.

Mathematical integers with unbounded range are assumed (as in the course),
i.e. no 32-bit overflow modelling.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

INF = math.inf


def fmt_bound(v):
    if v == INF:
        return "+inf"
    if v == -INF:
        return "-inf"
    return str(v)


@dataclass(frozen=True)
class Interval:
    lo: int | float
    hi: int | float

    # ---------- constructors ----------
    @staticmethod
    def bottom() -> "Interval":
        return Interval(INF, -INF)

    @staticmethod
    def top() -> "Interval":
        return Interval(-INF, INF)

    @staticmethod
    def point(v: int) -> "Interval":
        return Interval(v, v)

    # ---------- predicates ----------
    def is_bottom(self) -> bool:
        return self.lo > self.hi

    def is_top(self) -> bool:
        return self.lo == -INF and self.hi == INF

    def __contains__(self, v) -> bool:
        return self.lo <= v <= self.hi

    def __str__(self) -> str:
        if self.is_bottom():
            return "⊥"
        return "[%s, %s]" % (fmt_bound(self.lo), fmt_bound(self.hi))

    __repr__ = __str__


# ---------------------------------------------------------------- lattice ops

def join(a: Interval, b: Interval) -> Interval:
    if a.is_bottom():
        return b
    if b.is_bottom():
        return a
    return Interval(min(a.lo, b.lo), max(a.hi, b.hi))


def meet(a: Interval, b: Interval) -> Interval:
    if a.is_bottom() or b.is_bottom():
        return Interval.bottom()
    return Interval(max(a.lo, b.lo), min(a.hi, b.hi))


def leq(a: Interval, b: Interval) -> bool:
    """a ⊑ b"""
    if a.is_bottom():
        return True
    if b.is_bottom():
        return False
    return b.lo <= a.lo and a.hi <= b.hi


def widen(old: Interval, new: Interval, thresholds: list[int]) -> Interval:
    """Threshold widening: jump to the next threshold (in the direction of
    growth) before falling back to +/-inf.  Guarantees termination because
    every bound after a widening step belongs to {thresholds, +/-inf}."""
    if old.is_bottom():
        return new
    if new.is_bottom():
        return old
    lo, hi = old.lo, old.hi
    if new.hi > old.hi:
        hi = _next_threshold_ge(thresholds, new.hi)
    if new.lo < old.lo:
        lo = _prev_threshold_le(thresholds, new.lo)
    return Interval(lo, hi)


def _next_threshold_ge(ts: list[int], v):
    if v == INF:
        return INF
    # smallest t in ts with t >= v, else +inf
    lo, hi = 0, len(ts)
    while lo < hi:
        mid = (lo + hi) // 2
        if ts[mid] >= v:
            hi = mid
        else:
            lo = mid + 1
    return ts[lo] if lo < len(ts) else INF


def _prev_threshold_le(ts: list[int], v):
    if v == -INF:
        return -INF
    # largest t in ts with t <= v, else -inf
    lo, hi = 0, len(ts)
    while lo < hi:
        mid = (lo + hi) // 2
        if ts[mid] <= v:
            lo = mid + 1
        else:
            hi = mid
    return ts[lo - 1] if lo > 0 else -INF


def narrow(old: Interval, new: Interval) -> Interval:
    """Standard narrowing for intervals: keep the old bound when the new one
    is infinite, take the new one otherwise."""
    if new.is_bottom():
        return old
    lo = old.lo if new.lo == -INF else new.lo
    hi = old.hi if new.hi == INF else new.hi
    r = Interval(lo, hi)
    # never go below bottom / never widen
    if r.is_bottom():
        return old
    return r


# ----------------------------------------------------------- interval arith

def neg(a: Interval) -> Interval:
    if a.is_bottom():
        return a
    return Interval(-a.hi, -a.lo)


def add(a: Interval, b: Interval) -> Interval:
    if a.is_bottom() or b.is_bottom():
        return Interval.bottom()
    return Interval(a.lo + b.lo, a.hi + b.hi)


def sub(a: Interval, b: Interval) -> Interval:
    return add(a, neg(b))


def _mul_bound(x, y):
    if x == 0 or y == 0:
        return 0
    return x * y  # int * +/-inf works; inf * inf works


def mul(a: Interval, b: Interval) -> Interval:
    if a.is_bottom() or b.is_bottom():
        return Interval.bottom()
    cands = [_mul_bound(x, y) for x in (a.lo, a.hi) for y in (b.lo, b.hi)]
    return Interval(min(cands), max(cands))


def _tdiv(x: int, y: int) -> int:
    """C integer division: truncation toward zero."""
    q = abs(x) // abs(y)
    return -q if (x < 0) != (y < 0) else q


def _div_nonzero(a: Interval, b: Interval) -> Interval:
    """a / b assuming 0 not in b."""
    if a.is_bottom() or b.is_bottom():
        return Interval.bottom()
    if (math.isinf(a.lo) or math.isinf(a.hi) or
            math.isinf(b.lo) or math.isinf(b.hi)):
        # conservative fallback
        if b.hi < 0 or b.lo > 0:  # divisor bounded away from zero
            neg_a = a.lo < 0
            pos_a = a.hi > 0
            if neg_a and pos_a:
                return Interval.top()
            if pos_a:
                return Interval(0 if not math.isinf(a.lo) else 0, INF)
            return Interval(-INF, 0)
        return Interval.top()
    cands = [_tdiv(x, y) for x in (a.lo, a.hi) for y in (b.lo, b.hi)]
    return Interval(min(cands), max(cands))


def div(a: Interval, b: Interval) -> Interval:
    if a.is_bottom() or b.is_bottom():
        return Interval.bottom()
    if b.lo == 0 and b.hi == 0:
        return Interval.bottom()
    res = Interval.bottom()
    if b.lo < 0:
        res = join(res, _div_nonzero(a, Interval(b.lo, min(b.hi, -1))))
    if b.hi > 0:
        res = join(res, _div_nonzero(a, Interval(max(b.lo, 1), b.hi)))
    return res


def mod(a: Interval, b: Interval) -> Interval:
    if a.is_bottom() or b.is_bottom():
        return Interval.bottom()
    if b.lo == 0 and b.hi == 0:
        return Interval.bottom()
    if math.isinf(b.lo) or math.isinf(b.hi):
        return Interval.top()
    m = max(abs(b.lo), abs(b.hi)) - 1
    if m < 0:
        return Interval.point(0)
    if b.lo > 0:  # positive divisor: remainder has sign of dividend
        if a.lo >= 0:
            return Interval(0, m)
        if a.hi <= 0:
            return Interval(-m, 0)
    return Interval(-m, m)


# ------------------------------------------------------------- comparisons

def cmp_truth(op: str, a: Interval, b: Interval):
    """Evaluate `a op b`.  Returns True, False or None (unknown)."""
    if a.is_bottom() or b.is_bottom():
        return None
    if op == "<":
        if a.hi < b.lo:
            return True
        if a.lo >= b.hi:
            return False
    elif op == "<=":
        if a.hi <= b.lo:
            return True
        if a.lo > b.hi:
            return False
    elif op == ">":
        return cmp_truth("<", b, a)
    elif op == ">=":
        return cmp_truth("<=", b, a)
    elif op == "==":
        if a.lo == a.hi == b.lo == b.hi:
            return True
        if a.hi < b.lo or b.hi < a.lo:
            return False
    elif op == "!=":
        t = cmp_truth("==", a, b)
        return None if t is None else (not t)
    return None
