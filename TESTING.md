# AbstInt 测试情况

本文件记录 AbstInt 的测试设计、覆盖情况与开发中发现的问题；项目正文报告见 [REPORT.md](REPORT.md)。

## 1 概览

| 层次 | 规模 | 检查什么 | 命令 |
|---|---|---|---|
| 单元测试 | 45 个 | 各模块的局部性质与端到端行为 | `python -m unittest discover -v` |
| 测试程序（带标准答案） | 33 个程序 / 33 个检查点 | 判定是否正确（混淆矩阵） | `python -m abstint bench benchmarks` |
| 随机对拍 | 200 程序 × 81 输入，350 个检查点 | 结论是否与具体执行矛盾 | `python tools/fuzz_soundness.py --n 200` |

## 2 单元测试（45 个）

| 测试类 | 数量 | 覆盖内容 |
|---|---:|---|
| `DomainTests` | 8 | 区间构造、格运算、四则运算、截断除法、取模、比较、阈值加宽、变窄 |
| `AnalysisTests` | 6 | CFG 形状、循环安全证明、循环退出值、除零告警 / 错误、死分支、assert 精化 |
| `RefineTests` | 5 | CONFIRMED + 反例、关系型误报 REFUTED、短路 REFUTED、界不够 UNKNOWN、检查点身份按（行，列）对齐的回归用例 |
| `CallTests` | 4 | 内联 + 精化、嵌套调用局部变量隔离、被调函数数组与循环、递归报错 |
| `DeepeningTests` | 4 | 截断来源 `limit == unroll`、加深后 REFUTED、加深后 CONFIRMED + 反例、到上限停在 UNKNOWN |
| `UninitTests` | 6 | 可能未初始化、必然未初始化、已定义不报、参数已定义、循环里先读后写、被调函数局部 |
| `ConstructTests` | 8 | for + continue、do-while、break（抽象 WARNING、SMT REFUTED）、三目与不等条件、`%` 的除零检查、`!` 守卫、3 个参数、assert 的 witness 复现 |
| `InterpTests` | 2 | 具体解释器：除零事件、正常返回 |
| `RunnerTests` | 1 | 不支持的运算符 → 可读错误而不是崩溃 |
| `BenchTests` | 1 | 整套测试程序的混淆矩阵数字、每条标注都对应到检查点 |

运行：`python -m unittest discover -v`（约 1 秒，45 个全过）。

代码风格：`python -m flake8 abstint tests tools`（配置见 `setup.cfg`，当前 0 告警）。

## 3 带标准答案的测试程序（33 个）

约定：每个检查点在行尾用 `//@ expect: safe|bug` 标注标准答案。`bench` 自动比对并生成逐项结果 [docs/bench_results.md](docs/bench_results.md)；还会检查"每个检查点都有标注、每条标注都对应到一个检查点"，防止漏标或虚标。

当前结果：

| 配置 | TP | FP | FN | TN | Unknown | 精确率 | 召回率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 仅抽象解释 | 14 | 10 | 0 | 9 | 0 | 0.583 | 1.000 |
| 抽象解释 + SMT 精化（含迭代加深） | 14 | 0 | 0 | 19 | 0 | 1.000 | 1.000 |

测试程序按类别分为：区间已证安全（01–03）、真问题（04–08、13、17）、误报（09–12、15、16）、函数调用（18–20）、迭代加深（21–22）、未初始化（23–25）、语法覆盖（26–33）、无检查对照（14、24）。逐项见 [docs/bench_results.md](docs/bench_results.md)。

## 4 随机对拍（tools/fuzz_soundness.py）

随机生成带小循环与条件分支的程序（参数 x、y；局部数组 `a[4]` 与变量 v、d、k；循环都有计数上界），对输入网格 `[-4, 4]²` 的 81 组输入逐一具体执行，检查三件事：

1. 抽象解释判 `SAFE` 的检查点在具体执行中从未出错；
2. 精化判 `REFUTED` 的检查点同样从未出错；
3. `CONFIRMED` 的反例都能被具体执行复现（否则记为坏反例）。

最近一次运行（`--n 200 --seed 7`）：200 个程序、350 个检查点、165 个 confirmed、35 个 refuted，**0 冲突**。

## 5 特性覆盖对照

| 特性 | 测试程序 | 单元测试 |
|---|---|---|
| 数组越界（写 / 读） | 01, 06, 07, 09, 11–13, 19, 21, 22, 32 | `test_safe_loop_is_proved` 等 |
| 除零 / 取模 | 02–05, 10, 16–18, 28, 29 | `test_division_warning_and_error` 等 |
| `assert`（验证 + 假设） | 08, 15, 20, 31 | `test_assert_refines_following_state` 等 |
| 未初始化读取 | 23, 25（24 为不报对照） | `UninitTests`（6 个） |
| `if/else`、`while`、死分支 | 01–17, 21, 22 | `test_dead_branch_has_no_checks` |
| `for` / `do-while` / `break` / `continue` | 26, 27, 30, 33 | `test_for_continue` 等 |
| 三目 `?:`、`&&` / `\|\|` / `!` 短路 | 11, 16, 28, 29 | `test_ternary_and_disequality` 等 |
| 函数调用（内联 / 嵌套 / 递归拒绝） | 18, 19, 20 | `CallTests`（4 个） |
| 迭代加深 | 21, 22 | `DeepeningTests`（4 个） |
| 多参数（3 个）、不合法输入 | — | `test_three_parameters`、`RunnerTests` |

## 6 开发中发现并修复的问题

1. **检查点身份按序号对齐会因短路 `&&` 错位**：抽象求值对 `0 && 10/x` 按短路跳过右侧（不产生检查），符号求值仍生成带 `guard = False` 的事件 → 曾把真问题误判为"已排除"。改为按源码（行，列）对齐，回归用例 `test_check_identity_uses_source_position`。
2. **不支持的运算符在求值阶段才报错**导致未捕获异常 → 统一捕获并给出可读错误（`RunnerTests`）。
3. **未初始化分析的入口结点若同时是循环头**（函数第一条语句就是 `while`）→ 需把入口参数当作虚拟前驱参与交 / 并。
4. **反例重放若先遇到未初始化读取**：具体解释器把未初始化变量固定为 0，无法重放"取任意值"的路径 → 重放结论标为"无法判定"而不是失败。

## 7 复现

```bash
python -m unittest discover -v
python -m abstint bench benchmarks --md docs/bench_results.md
python tools/fuzz_soundness.py --n 200 --seed 7
```
