# AbstInt

**基于抽象解释与 SMT 精化的 C 程序内存安全检查器**（北京大学《软件分析技术》2026 秋 · 自选项目）

AbstInt 对一个 C 语言子集做两层分析：

1. **抽象解释**：用区间抽象域 + 阈值加宽 / 变窄求不动点，检查**数组越界**、**除零**、**`assert`**，
   加上一个独立的 **must / may definedness 分析**检查**未初始化变量读取**；能证明安全的直接判 `SAFE`；
2. **SMT 精化**：对无法判定的告警做**有界符号探索**（符号执行 + Z3 判定可行性）：
   找到违反路径 → `CONFIRMED` 并给出具体输入（witness，可用内置具体解释器复现）；
   穷尽所有可行路径仍无违反 → `REFUTED`，把误报划掉；展开界不够时**迭代加深**（unroll 8 → 16 → 32 → 64）。

一句话：**区间分析负责快速粗筛，Z3 负责精确排除误报或给出反例。**

完整设计见 **[REPORT.md](REPORT.md)**，测试情况见 [TESTING.md](TESTING.md)，逐项评测结果见 [docs/bench_results.md](docs/bench_results.md)。

## 快速开始

```bash
pip install -r requirements.txt      # 依赖：pycparser, z3-solver；Python ≥ 3.10

python -m abstint check benchmarks/09_fp_relational_index.c   # 分析单个文件
python -m abstint bench benchmarks                            # 跑基准集并打印混淆矩阵
python -m abstint bench benchmarks --md docs/bench_results.md # 重新生成评测报告
python -m unittest discover -v                                # 45 个单元测试
python tools/fuzz_soundness.py --n 100                        # 随机程序 + 具体执行对拍
```

也可以 `pip install -e .` 之后直接用 `abstint check …` 命令。

`check` 的输出示例（误报被 SMT 排除）：

```
benchmarks/09_fp_relational_index.c
  L7    bounds  WARNING   a[k]   | index ∈ [-inf, +inf], valid [0, 9]
        -> SMT: REFUTED  (no counterexample; all feasible paths explored (unroll=8))
```

真 bug 会带出 witness，并注明是否被具体执行复现；迭代加深时会注明所用的展开界：

```
benchmarks/22_deepen_confirm.c
  L8    bounds  WARNING   a[i]   | index ∈ [0, +inf], valid [0, 9]
        -> SMT: CONFIRMED  n=11  [concrete replay: reproduced]  (... [iterative deepening: unroll 8 -> 16])
```

## 评测结果

33 个带真值标注的基准程序（含 3 个函数调用、2 个需要迭代加深、3 个未初始化读取、8 个语法覆盖），
共 33 个检查点（14 个真 bug、19 个安全点）：

| 配置 | TP | FP | FN | TN | Unknown | 精确率 | 召回率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 仅抽象解释 | 14 | 10 | 0 | 9 | 0 | 0.583 | 1.000 |
| 抽象解释 + SMT 精化（含迭代加深） | 14 | 0 | 0 | 19 | 0 | 1.000 | 1.000 |

SMT 精化把 10 个误报全部排除（关系型 6——其中 1 个要迭代加深才能排除、非线性 1、
短路 guard 2、`d ≠ 0` 条件 1），真 bug 全部给出 witness（或未初始化的 definedness 判定）
并由具体解释器复现。逐项表格见 [docs/bench_results.md](docs/bench_results.md)。

随机对拍（`tools/fuzz_soundness.py`，200 个随机程序 × 81 组输入，350 个检查点）：`SAFE`/`REFUTED`
结论与具体执行零冲突。

## 仓库结构

```
abstint/
  domain.py     区间域：格运算、区间算术、阈值 widening、narrowing
  frontend.py   pycparser AST → CFG（去注释保留行号；if/while/for/do-while/break/continue；
                非递归函数调用内联，被调函数局部变量按调用点重命名）
  analysis.py   抽象求值、条件精化、转移函数、RPO 工作表不动点、检查收集、
                must/may definedness 分析（未初始化读取）
  refine.py     z3 有界符号探索（路径条件 + 短路 guard + C 截断除法编码 + 截断来源）
  runner.py     check 流程编排 + 迭代加深
  interp.py     CFG 上的具体解释器（复现 witness、跟踪定义性）
  bench.py      带标注基准的批跑 + 混淆矩阵 + Markdown 报告
  cli.py        命令行入口（python -m abstint check/bench）
benchmarks/     33 个带 `//@ expect: safe|bug` 标注的基准程序
tests/          45 个单元测试（python -m unittest）
tools/          fuzz_soundness.py：随机程序 + 具体解释器对拍
docs/           自动生成的评测结果
```

## 支持的 C 子集

- `int` 标量、一维定长数组 `int a[N];`（只做下标越界检查，不建模元素间关系）
- 赋值、复合赋值、`++/--`；`if/else`、`while`、`for`、`do-while`、`break/continue`、`return`
- `assert(expr)`；算术 `+ - * / %`、比较、`&& || !`、三目 `?:`、强制类型转换
- **函数调用**（用户自定义函数，非递归）：`x = f(...);`、`f(...);`、`return f(...);`
  （内联展开；递归会触发调用深度上限并报错）
- 入口函数 `main` 的 `int` 参数即输入（`--entry` 可改）
- 不支持：递归、函数调用出现在一般表达式/条件里（`if (f(x) > 0)`）、指针、位运算、
  全局变量、`switch`、数组初始化器、数组参数

## 局限性

- **有界**：符号探索对每个 CFG 节点限制访问次数（`--unroll`，默认 8；不够时迭代加深，上限 `--max-unroll 64`）。
  `REFUTED` 的含义是"展开界内所有可行路径均已穷尽且无违反"；展开到上限仍被截断时为 `UNKNOWN`。
- 区间域是非关系域：涉及 `x == y`、`a + b <= c` 这类相关性的安全性质只能交给 SMT 精化。
- 未初始化检查是 must/may definedness 布尔分析，不送 SMT 精化，也不跟踪数组元素。
- 整数按数学整数处理（不建模溢出）；数组元素读在具体解释器里默认视为 0。
- 过程间只做内联：递归不支持，调用点数量多时 CFG 会线性膨胀。

## License

MIT
