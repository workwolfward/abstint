| 程序 | 行 | 类型 | 检查 | 抽象解释 | 精化 | 最终判定 | 真值 | |
|---|---:|---|---|---|---|---|---|---|
| 01_safe_loop.c | 7 | bounds | `a[i]` | SAFE | - | safe | safe | ✓ |
| 02_safe_div.c | 4 | div | `10 / x` | SAFE | - | safe | safe | ✓ |
| 03_safe_loop_div.c | 6 | div | `10 / i` | SAFE | - | safe | safe | ✓ |
| 04_bug_div.c | 5 | div | `10 / d` | WARNING | CONFIRMED  witness: x=1 (复现 ✓) | bug | bug | ✓ |
| 05_bug_div_loop.c | 6 | div | `10 / (i - 3)` | WARNING | CONFIRMED  witness: n=4 (复现 ✓) | bug | bug | ✓ |
| 06_bug_bounds.c | 7 | bounds | `a[i]` | WARNING | CONFIRMED  witness: x=10 (复现 ✓) | bug | bug | ✓ |
| 07_bug_bounds_loop.c | 7 | bounds | `a[i]` | WARNING | CONFIRMED  witness: (无输入参数) (复现 ✓) | bug | bug | ✓ |
| 08_bug_assert.c | 5 | assert | `assert(y != 0)` | WARNING | CONFIRMED  witness: x=5 (复现 ✓) | bug | bug | ✓ |
| 09_fp_relational_index.c | 7 | bounds | `a[k]` | WARNING | REFUTED | safe | safe | ✓ |
| 10_fp_square_div.c | 5 | div | `100 / y` | WARNING | REFUTED | safe | safe | ✓ |
| 11_fp_relational_sum.c | 5 | bounds | `a[x + y]` | WARNING | REFUTED | safe | safe | ✓ |
| 12_fp_loop_relational.c | 9 | bounds | `a[i]` | WARNING | REFUTED | safe | safe | ✓ |
| 13_bug_loop_n.c | 7 | bounds | `a[i]` | WARNING | CONFIRMED  witness: n=5 (复现 ✓) | bug | bug | ✓ |
| 15_assert_relational.c | 4 | assert | `assert((x - y) == 0)` | WARNING | REFUTED | safe | safe | ✓ |
| 16_short_circuit.c | 3 | div | `10 / x` | WARNING | REFUTED | safe | safe | ✓ |
| 17_definite_div.c | 5 | div | `x / 0` | ERROR | CONFIRMED  witness: (无输入参数) (复现 ✓) | bug | bug | ✓ |
| 18_call_bug.c | 3 | div | `10 / v` | WARNING | CONFIRMED  witness: x=1 (复现 ✓) | bug | bug | ✓ |
| 19_call_safe.c | 7 | bounds | `a[i]` | SAFE | - | safe | safe | ✓ |
| 20_call_fp.c | 4 | assert | `assert((x - y) == 0)` | WARNING | REFUTED | safe | safe | ✓ |
| 21_deepen_refute.c | 10 | bounds | `a[i]` | WARNING | REFUTED | safe | safe | ✓ |
| 22_deepen_confirm.c | 8 | bounds | `a[i]` | WARNING | CONFIRMED  witness: n=11 (复现 ✓) | bug | bug | ✓ |
| 23_uninit_branch.c | 7 | uninit | `read of x` | WARNING | - | bug | bug | ✓ |
| 25_uninit_definite.c | 4 | uninit | `read of x` | ERROR | - | bug | bug | ✓ |
| 26_for_continue.c | 7 | bounds | `a[i]` | SAFE | - | safe | safe | ✓ |
| 27_do_while.c | 7 | bounds | `a[i]` | SAFE | - | safe | safe | ✓ |
| 28_ternary_div.c | 7 | div | `10 / d` | WARNING | REFUTED | safe | safe | ✓ |
| 29_or_guard.c | 4 | div | `10 / x` | WARNING | REFUTED | safe | safe | ✓ |
| 30_compound_mod.c | 8 | div | `s % 2` | SAFE | - | safe | safe | ✓ |
| 31_assert_assume.c | 5 | assert | `assert(x >= 0)` | WARNING | CONFIRMED  witness: x=-1 (复现 ✓) | bug | bug | ✓ |
| 31_assert_assume.c | 6 | assert | `assert(x < 8)` | WARNING | CONFIRMED  witness: x=8 (复现 ✓) | bug | bug | ✓ |
| 31_assert_assume.c | 7 | bounds | `a[x]` | SAFE | - | safe | safe | ✓ |
| 32_array_read.c | 5 | bounds | `a[i]` | WARNING | CONFIRMED  witness: i=-1 (复现 ✓) | bug | bug | ✓ |
| 33_nested_for.c | 8 | bounds | `a[j]` | SAFE | - | safe | safe | ✓ |

| 配置 | TP | FP | FN | TN | Unknown | 精确率 | 召回率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 仅抽象解释（不做 SMT 精化） | 14 | 10 | 0 | 9 | 0 | 0.583 | 1.000 |
| 抽象解释 + SMT 精化 | 14 | 0 | 0 | 19 | 0 | 1.000 | 1.000 |
