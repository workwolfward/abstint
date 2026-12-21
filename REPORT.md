# AbstInt 项目报告

**题目**：AbstInt —— 基于抽象解释与 SMT 精化的 C 程序内存安全检查器
**课程**：北京大学《软件分析技术》2026 秋 · 自选项目
**仓库**：<https://github.com/workwolfward/abstint>

---

## 摘要

AbstInt 是一个约 2400 行的 Python 静态分析工具（含测试与 fuzz 工具约 2900 行），对一个 C 语言子集检查四类安全性：

- 数组下标越界（`a[i]`、`a[i] = …`）
- 整数除零 / 取模零（`/`、`%`）
- `assert(expr)` 断言
- 未初始化变量读取（独立的 must / may definedness 数据流分析）

工具分两级：

1. **抽象解释**（区间抽象域 + 阈值加宽 + 逐渐窄 + 条件精化）：能证明安全的直接判 `SAFE`；
2. **SMT 精化**：对抽象解释给不出结论的告警，做**有界符号探索**并用 Z3 判定
   "是否存在一条可行路径真正触发该错误"——存在则 `CONFIRMED` 并给出具体输入（witness），
   穷尽所有可行路径仍不存在则 `REFUTED`（划掉误报）；展开界不够时**迭代加深**
   （unroll 8 → 16 → 32 → 64 自动翻倍重试），到上限仍被截断则 `UNKNOWN`。

在 33 个带真值标注的基准程序（33 个检查点：14 个真 bug、19 个安全点）上：

| 配置 | TP | FP | FN | TN | Unknown | 精确率 | 召回率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 仅抽象解释 | 14 | 10 | 0 | 9 | 0 | 0.583 | 1.000 |
| 抽象解释 + SMT 精化（含迭代加深） | 14 | 0 | 0 | 19 | 0 | 1.000 | 1.000 |

**精化把 10 个误报全部排除，没有引入漏报**：其中 12 个真 bug 带 witness 并经内置具体解释器复现，
2 个未初始化读取由 definedness 分析判定。
另有随机对拍（200 个随机程序 × 81 组输入、350 个检查点）：`SAFE`/`REFUTED` 与具体执行零冲突。

---

## 1. 选题与目标

### 1.1 与课程的对应

| 课程内容 | 在 AbstInt 中的落点 |
|---|---|
| 数据流分析框架与不动点（第 3、4 次课） | 工作表迭代、RPO 顺序、交汇/转换/不动点求解 |
| 抽象解释、加宽与变窄（第 5、6 次课） | 区间抽象域、格运算、阈值 widening、narrowing、条件精化 |
| 可满足性模理论 SMT（第 13 次课） | 把路径条件与"错误是否发生"编码成 Z3 公式，判 sat / model |
| 符号执行（第 14 次课） | 有界符号探索：符号环境 + 路径条件，按路径遍历程序 |
| 符号抽象（第 15 次课） | 用 SMT 寻找反例：`sat(μ̇p ∧ 违反)` 的同一个求解器角色 |
| 过程间分析（第 7、8 次课） | 非递归函数调用按调用点内联展开（重命名局部变量 + return 汇合点） |

### 1.2 动机：抽象解释的"精度缺口"用 SMT 来补

纯区间分析**快**（一遍不动点扫完，毫秒级），但是**非关系域**：每个变量只记得自己的范围，
变量之间的关联全部丢失，于是误报很多。典型例子：

```c
if (x == y && x >= 0) a[x - y] = 1;   // 下标恒为 0，区间域认为可能是任意值
y = x * x + 1;        100 / y;         // y 恒 >= 1，区间域给出 y ∈ [-inf, +inf]
```

另一方面，把整个程序直接交给 SMT 做符号执行，路径数随分支指数增长，循环更没法处理。
"**粗筛 + 精查**"是真实工具（Astrée、Infer、CPAchecker）里的常见组合：抽象解释筛出少数可疑点，
SMT 只对这些点做昂贵的判定。这正是 AbstInt 的结构。

### 1.3 目标

- 命令行工具：`python -m abstint check <file.c>`，输出每个检查点的 `SAFE / WARNING / ERROR`；
- 对 `WARNING / ERROR` 自动做 SMT 精化，得到 `CONFIRMED`（附 witness）或 `REFUTED` 或 `UNKNOWN`；
- 自动评测：基准程序内嵌 `//@ expect: safe|bug` 标注，一键输出混淆矩阵和"精化前 vs 精化后"对比；
- 代码可读、有测试、可复现（一个 `python -m unittest discover` 跑完 21 个测试）。

---

## 2. 总体架构

```
                  .c 源文件
                     │
             ① frontend.py   （pycparser → 去注释 → CFG，函数调用内联）
                     ▼
          CFG：语句节点 + 带条件边（guard）
                     │
             ② analysis.py   （区间域求值 + 条件精化 + 转移函数
                     │           + RPO 工作表不动点 + 阈值加宽 / 变窄）
                     ▼
           检查点：SAFE / WARNING / ERROR
                     │
             ③ refine.py     （有界符号探索：符号环境 + 路径条件；
                     │           Z3 判 sat(pc ∧ guard ∧ violation)）
                     ▼
     WARNING → CONFIRMED(witness) ｜ REFUTED ｜ UNKNOWN
                     │
             ④ interp.py     （用 witness 做具体执行，复现同一检查点）
                     ▼
               最终判定 safe / bug / unknown
```

| 模块 | 行数 | 职责 |
|---|---:|---|
| `abstint/domain.py` | 257 | 区间格：join/meet/leq、区间算术、阈值 widening、narrowing |
| `abstint/frontend.py` | 494 | 去注释、pycparser 解析、变量/数组/常量收集、CFG 构建、函数调用内联 |
| `abstint/analysis.py` | 695 | 抽象求值、条件精化、转移函数、不动点求解、检查收集、must/may definedness 分析 |
| `abstint/refine.py` | 371 | 符号求值、有界符号探索、C 除法编码、Z3 判定、截断来源标记 |
| `abstint/interp.py` | 214 | CFG 上的具体解释器（witness 复现、定义性跟踪） |
| `abstint/bench.py` | 154 | 基准批跑、混淆矩阵、Markdown 报告 |
| `abstint/runner.py` | 85 | 单文件分析流程编排 + 迭代加深 |
| `abstint/cli.py` | 121 | 命令行（`check` / `bench`） |
| `tests/test_abstint.py` | 384 | 45 个单元测试 |
| `tools/fuzz_soundness.py` | 118 | 随机程序生成 + 具体执行对拍 |

依赖只有 `pycparser`（解析 C）与 `z3-solver`（SMT 求解），Python ≥ 3.10。

---

## 3. 前端与中间表示

### 3.1 支持的 C 子集

- 类型：`int` 标量；一维定长数组 `int a[N];`（只用于下标越界检查，不建模元素间关系）
- 语句：赋值、复合赋值（`+=` 等）、`++/--`、`if/else`、`while`、`for`、`do-while`、
  `break/continue`、`return`、`assert(expr)`、空语句、任意表达式语句（如 `10 / i;`）
- 表达式：整数常量、变量、算术 `+ - * / %`、比较、`&& || !`、三目 `?:`、强制类型转换
- 函数调用：用户自定义的非递归函数，三种形式 `x = f(…);`、`f(…);`、`return f(…);`（内联展开）
- 输入：入口函数（默认 `main`）的 `int` 参数；`--entry` 可指定其它函数
- 不支持（报 `Unsupported`）：递归、一般表达式/条件里的函数调用、指针、位运算、全局变量、
  `switch`、数组初始化器、数组参数

### 3.2 CFG 的节点与边

CFG 的节点都是"简单语句"，只有 7 种：

| 节点 kind | 含义 |
|---|---|
| `assign` | `x = expr` |
| `assign_array` | `a[idx] = expr`（先检查 `idx` 越界，再求值 `expr`） |
| `assert` | `assert(expr)` |
| `guard` | 条件节点，出边本身携带 `(条件, 真/假)` |
| `return` | `return expr`（或无值） |
| `eval` | 表达式语句（`10 / i;`、`x++;` 之外的中性表达式） |
| `skip` | 空语句、循环的"出口汇合点" |

`if (c) S1 else S2` 被下降为：`guard(c)` 两条出边 `→ S1`（带条件 `(c, True)`）与
`→ S2`（带条件 `(c, False)`）；`while (c) S` 下降为 `guard(c) --True--> S --跳回--> guard`，
`guard --False--> after`。`for (init; cond; step) S` 下降为 `init → guard(cond)`，
`body → step → guard`；`break` 直接连到 `after`，`continue` 在 `for` 里连到 `step`。
空分支（如 `if (c) ;`）保留为一条带条件的悬挂边，下一个语句把两条悬挂边接上即可。

**条件放在边上**带来两个好处：

- 抽象解释里，每条边对入状态做一次**条件精化**（`x > 0` 把 `x` 压到 `[1, +inf)`）；
- 符号探索里，每条边给路径条件加一个合取项（或取反），并可立刻用 Z3 剪掉不可行分支。

`&&` / `||` 的短路语义在两套求值里都按 C 的语义处理：左操作数已经决定结果时，
右操作数不求值，其内部检查也不发出。（基准 `16_short_circuit.c` 专门测这一点。）

### 3.3 函数调用：内联展开

过程间分析用最直接的方式实现：**把被调函数内联到调用点**（`frontend.py: build_call`）。

- 支持三种调用形式：`x = f(a1, …, ak);`、`f(a1, …, ak);`、`return f(a1, …, ak);`
- 内联时把被调函数的参数、局部变量、局部数组按调用点编号重命名（如 `f#3$v`），
  先插入 `f#3$param = 实参` 的赋值节点，再把函数体展开进 CFG；
- 被调函数里的 `return e` 变成 `结果 = e` 再跳到一个汇合点；`return;` 或函数体自然结束同样跳到汇合点；
- 嵌套调用递归内联；递归或过深的调用链在超过 `max_inline = 3` 时报
  `Unsupported: call depth limit 3 exceeded (recursion is not supported)`；
- 输出时把 `f#3$` 前缀剥掉，告警描述里看到的仍是源码里的 `10 / v`。

内联之后，抽象解释与符号精化**无须任何修改**——它们看到的仍然只是一张普通的 CFG。
基准 `18_call_bug.c`（被调函数里 `10 / (x − 1)`，witness `x = 1`）、`19_call_safe.c`
（被调函数自带数组与循环，`SAFE`）、`20_call_fp.c`（被调函数里的关系型断言，`REFUTED`）覆盖了这条路径。

---

## 4. 抽象域：区间

`abstint/domain.py` 实现经典整数区间格：

- 一个值是一个 `Interval(lo, hi)`，`lo, hi ∈ Z ∪ {−∞, +∞}`（Python `math.inf` 表示无穷，
  有限界都是 Python 任意精度 int）；
- **底** `⊥` 用 `lo > hi` 表示（`Interval(+inf, −inf)`），表示"不可达 / 空状态"；
- 环境中不可达状态用 `None` 表示（环境层的 `⊥`）。

运算一览：

| 运算 | 定义 |
|---|---|
| `join` / `meet` / `leq` | 端点取 min/max；`a ⊑ b ⟺ b.lo ≤ a.lo ∧ a.hi ≤ b.hi` |
| `[a,b] + [c,d]` | `[a+c, b+d]` |
| `[a,b] − [c,d]` | `[a−d, b−c]` |
| `[a,b] × [c,d]` | 四个端点积的 min/max（约定 `0·∞ = 0`；`[0,0] × ⊤ = [0,0]` 保持精度） |
| `[a,b] ÷ [c,d]` | 除数不含 0 时取四个端点商（**按 C 语义向零截断**）的 min/max；含 0 时把除数拆成 `[c,−1]` 和 `[1,d]` 两部分求并的凸包；`[0,0]` 时为 `⊥` |
| `[a,b] % [c,d]` | 有界时落在 `[−(m−1), m−1]`，`m = max(|c|,|d|)`；除数恒正且被除数非负时收紧到 `[0, m−1]` |
| 比较 `a op b` | 返回三值：`True`（必然成立）/ `False`（必不成立）/ `None`（未知） |

**为什么除法要按截断实现**：C 的整数除法向零截断（`−7 / 2 == −3`），
而 Python 的 `//` 向负无穷取整（`−4`）。`_tdiv` 逐端点做截断除法，避免把抽象语义
建立在与 C 不同的除法上。

### 阈值 widening

不动点求解在回边目标（循环头）上用 widening：

```
widen(old, new)：
  new.hi > old.hi  →  hi = 阈值集合中 ≥ new.hi 的最小值，没有则 +∞
  new.lo < old.lo  →  lo = 阈值集合中 ≤ new.lo 的最大值，没有则 −∞
```

阈值集合 `T` = 程序中出现的全部整数常量 ∪ `{0, 1}`。

**演算例子**（`01_safe_loop.c` 的循环头 `i`，阈值 `T = {0, 1, 10}`）：

| 迭代 | 循环头 `i` | 说明 |
|---|---|---|
| 入口 | `[0, 0]` | `i = 0` |
| 第 1 次回边 | `[0, 1]` | `i<10` 支路 `[0,0]`，`i+1` 后 `[1,1]`，并得 `[0,1]`；`1∈T`，加宽得 `[0,1]` |
| 第 2 次回边 | `[0, 10]` | 并得 `[0,2]`；`≥2` 的最小阈值是 `10`，加宽得 `[0,10]` |
| 第 3 次 | `[0, 10]` | 真支路精化为 `[0,9]`，`i+1` 得 `[1,10]`，并 `[0,10]` 不变，**收敛** |

于是循环体内 `i ∈ [0, 9]`，`a[i]` 被证明安全；出口边精化 `i ≥ 10` 与 `i ∈ [0,10]` 相交得
`i = [10, 10]`，即循环退出时 `i == 10` 的精确结论。

**终止性**：加宽点是 DFS 回边的目标（每个程序环至少包含一条回边，故加宽覆盖每个环）；
一次加宽之后，该点的每个界都只能取 `T ∪ {±∞}` 中的值（有限集），且单调上升，故有限步必停。
不用阈值时退化为经典 widening（直接 `→ ±∞`）。

**Narrowing**：加宽阶段收敛后，默认再做 2 轮下降迭代：对加宽点用
`narrow(old, acc)`——`acc` 的新界为无穷则保留旧界，否则取新界。阈值 widening 已经
很精确，narrowing 在基准上没有带来变化，作为课程内容的完整实现保留，并有单元测试。

---

## 5. 转移函数与条件精化

### 5.1 表达式求值 `eval(e, env, ck) → Interval`

返回抽象值；当传入收集器 `ck` 时，顺带发出检查：

- **除法/取模** `a / b`：先求值左右操作数（各自内部的检查先发出），再对除数区间 `r` 发 `div` 检查：
  - `0 ∉ r` → `SAFE`
  - `r == [0,0]` → `ERROR`（必然除零）
  - 否则 → `WARNING`（可能除零）
- **数组下标** `a[i]`：求值下标 `i`；`i ⊆ [0, N−1]` → `SAFE`；
  `i ∩ [0, N−1] = ∅` → `ERROR`；否则 `WARNING`。读出的值取 `⊤`（元素值不做抽象）。
- `&&`：先求值左操作数；若左为"真"（区间不含 0）则右操作数在**精化后的环境**里求值；
  若左为"假"（区间 `[0,0]`）则短路，返回 `[0,0]`。`||` 对称。
- 三目 `c ? a : b`：分别在 `c` 真/假精化后的环境里求值，再取并。

### 5.2 条件精化 `refine(env, e, truth) → env | None`

把"条件 `e` 取真值 `truth`"这一假设压进当前区间环境，不可行时返回 `None`（表示这条边不可达）。
核心规则（`linear()` 先把 `x ± k`、常量归一化成 `var + k` 的形式）：

| 条件（取真） | 对 `x` 的区间的作用 |
|---|---|
| `x < c` / `x <= c` | `hi ← min(hi, c−1)` / `hi ← min(hi, c)` |
| `x > c` / `x >= c` | `lo ← max(lo, c+1)` / `lo ← max(lo, c)` |
| `x == c` | 与 `[c,c]` 求交 |
| `x != c` | 区间是 `[c,c]` 则不可行，否则不变 |
| `!e` | 对 `e` 取反 `truth` |
| `e1 && e2`（真） | 先精化 `e1` 真，再在结果上精化 `e2` 真 |
| `e1 && e2`（假） | `refine(e1 假)` 与 `refine(e2 假)` 的结果取并 |
| `e1 || e2` | 与上对称 |
| 变量 `x` 作条件 | 取假即 `x == 0`，与 `[0,0]` 求交；取真即 `x != 0`（`[0,0]` 时不可行） |
| 其它 | 用 `eval` 的三值结果判断：矛盾返回 `None`，否则不变 |

`refine` 内部求值不传 `ck`，避免同一个子表达式重复发出检查。

### 5.3 转移函数 `transfer(node, env) → env | None`

- `assign`：`env[x] = eval(expr, env)`；若结果为 `⊥` 则返回 `None`（该路径终止）。
- `assign_array`：依次求值下标（并发 `bounds` 检查）、发出越界检查、求值右值；环境不变。
- `assert`：先 `eval(expr)` 收集子表达式里的检查，然后
  - `refine(env, expr, False) is None` → `SAFE`（恒真，已证）
  - `refine(env, expr, True) is None` → `ERROR`（恒假）
  - 否则 → `WARNING`
  然后**按 "assert 成立" 继续传播**：`return refine(env, expr, True)`——
  这样 `assert(x > 0); a[x] = …;` 之后的代码能利用断言给出的信息。
- `guard`：转移为恒等；条件精化发生在**出边**上（`refine(env, cond, truth)`）。
- `return` / `eval`：求值其表达式（收集检查），环境不变。
- `skip`：恒等。

### 5.4 未初始化变量读取：must / may definedness 分析

前面三个检查都在区间域上做；未初始化读取是另一类性质（**定义性**），用一个小得多的
must / may definedness 前向数据流单独分析（`analysis.py: analyze_uninit`）：

- 每个程序点维护两个变量集合：
  - `must`：**每条**到达该点的路径上都已赋值的变量（汇合取 ∩，入口处 = 入口参数集合）；
  - `may`：**至少一条**路径上赋过值的变量（汇合取 ∪，入口处 = 入口参数集合）。
- 转移：`assign` 结点把左端变量加入两个集合；其余结点不变。
- 在结点 `u` 的表达式里每次**读取**变量 `x`：
  - `x ∈ must(u)` → 不报（已证已定义）；
  - `x ∉ must(u)` 但 `x ∈ may(u)` → `WARNING`（某些路径上可能未初始化）；
  - `x ∉ may(u)` → `ERROR`（任何路径上都没赋过值）。
- 入口函数的参数视为已定义；局部数组的元素不跟踪；被内联的被调函数局部变量天然
  "从函数入口开始未定义"，与语义一致。
- 实现细节：入口结点如果同时是循环头（函数第一条语句就是 `while`），它也是回边的目标，
  因此把"入口参数"当作一个虚拟前驱参与 ∩ / ∪。

这个分析不送 SMT 精化（定义性是布尔性质，不是 Z3 的整数约束），`verdict()` 对它直接按
`SAFE → safe`、`WARNING / ERROR → bug` 给出结论。基准 `23_uninit_branch.c`（只在分支里赋值，
`WARNING`）、`25_uninit_definite.c`（从未赋值，`ERROR`）、`24_uninit_safe.c`（先赋值后读取，
不报）覆盖三种情况。

---

## 6. 不动点求解

`abstint/analysis.py` 中的 `analyze()` 分两阶段：

**阶段 1：上升迭代（带加宽）**

1. DFS 求可达结点与 RPO 序；DFS 找回边，回边目标的集合 `W` 为加宽点；
2. 入口结点的入状态 = 所有变量取 `⊤` 的全环境（`main` 的参数即输入，局部变量未初始化也按 `⊤`）；
3. 工作表用按 RPO 序编号的最小堆实现：弹出一个结点 `u`，算 `out = transfer(u, in[u])`，
   对每条出边 `(v, cond)` 精化得 `e`，若 `v` 的旧入状态 `old` 为 `None` 则直接置 `e`，
   否则 `new = old ⊔ e`；若非加宽点直接更新，**若是加宽点且发生变化则 `new = widen(old, new)`**；
   有变化则重新入堆；
4. 直到工作表为空：得到一个后不动点（对任意可达点都是实际可达状态的**上近似**）。

**阶段 2：下降迭代（变窄，可选 `narrow_iters`，默认 2）**

按 RPO 重新由前驱计算每个结点的入状态 `acc`：加宽点用 `narrow(old, acc)`；
非加宽点在 `acc ⊑ old` 时更新为 `acc`；直到不再变化或轮数用完。

**阶段 3：最终遍（发检查）**

对每个可达结点重跑一遍 `transfer(in[u])` 并挂上 `CheckCollector`：因为此时已经是不动点，
这一遍收集到的检查状态是确定的（同一份输入 → 同一批检查，按行号排序输出）。

基准程序的不动点迭代次数在 2（直线代码）到 20（`12_fp_loop_relational.c`）之间。

---

## 7. SMT 精化

### 7.1 问题

抽象解释给出 `WARNING` 的点，有两种可能：真 bug，或者区间域的不精确导致的误报。
`refine(cfg, node, idx, unroll)` 回答："**存在一条从入口到该检查点、满足该检查违反条件的
可行执行路径吗？**"

### 7.2 有界符号探索

状态是一个四元组 `(node, σ, pc, visits)`：

- `σ : Var → z3.Int`：符号环境。初始时**每个变量**都是一个新的 Z3 整数常量
  （`main` 的参数即自由输入；未初始化局部变量同样未知）。
- `pc : z3.Bool`：路径条件（沿途所有分支条件的合取）。
- `visits`：本路径上每个 CFG 节点被访问的次数，用于给循环设界。

按 DFS 弹栈处理状态，每个结点把语句"符号化"一遍：

- `assign`：`σ[x] ← eval_sym(expr)`；
- `guard`：`eval_sym` 条件得布尔式 `b`，对每条出边 `(v, truth)`：
  `pc' = pc ∧ b`（`truth=True`）或 `pc ∧ ¬b`；**先问 Z3 `pc'` 是否可满足，不可满足即剪枝**
  （这就是"符号执行按路径推进 + 约束求解剪枝"）；
- `return` / `eval` / `assign_array` / `assert`：同上处理各自的表达式。

**检查事件** `(viol, guard)`：符号求值时，每遇到一个除法或下标就构造它的违反条件 `viol`
（如 `rv == 0`、`idx < 0 ∨ idx ≥ N`），同时记录一个 `guard` 布尔式表示"这个子表达式真的
会被求值"。短路是三处 guard 的来源：

```
x != 0 && 10 / x > 1      →  除零检查的 guard = (x ≠ 0)，viol = (x = 0)
x == 0 ? 10 / x : 0       →  guard = (x = 0)
a[i] = 1 / d              →  依次记录：下标检查、下标越界检查、除数检查
```

事件顺序与抽象解释的求值顺序**一一对应**，所以抽象检查 `(node, idx)` 与符号检查
`(node, idx)` 是同一个检查点。

### 7.3 目标判定与三种结局

当探索到达目标结点，取该结点中与目标检查 `(kind, line, col)` 身份相同的事件，问 Z3：

```
sat( pc ∧ guard ∧ viol ) ?
```

- **sat** → `CONFIRMED`。模型给出初始符号变量（即输入参数）的取值，作为 **witness**：
  例如 `05_bug_div_loop.c` 得到 `n = 4`，`06_bug_bounds.c` 得到 `x = 10`。
- **unsat**（这条路径不违反）→ 继续探索其它路径。
- 探索结束、**没有任何路径被截断**且无 sat → `REFUTED`：
  在展开界内**穷尽了全部可行路径**，不存在反例 → 把误报划掉。
- 探索被截断 → `UNKNOWN`（"展开界内未见反例，但不保证没有"），并由结果的 `limit` 字段标明
  截断来源：`unroll`（某结点访问次数超过 `unroll`，默认 8）、`budget`（总状态数或深度超限）、
  `solver`（Z3 返回 unknown）。`limit == "unroll"` 时可以**迭代加深**重试（见 7.6）。

**语义备注**：`REFUTED` 不是"猜测"，它是"所有可行路径均已枚举且都不可违反"的完备结论——
只是因为循环被 `unroll` 截断，它的完备性只相对于"循环不超过界"的程序片段成立。
对 `12_fp_loop_relational.c`，Z3 在 `i = k = 5` 时直接判 `i < k` 不可满足，5 轮循环后路径
自然走到出口，**没有任何截断**，因此得到的是完备的 `REFUTED`；对会跑更多轮的循环，
同一种告警会得到 `UNKNOWN`。基准里 `RefineTests.test_unknown_when_bound_too_small`
验证了这一点（`unroll=3` → `UNKNOWN`，`unroll=8` → `REFUTED`）。

### 7.4 C 语义的 Z3 编码

- 关系比较直接映射为 Z3 的 `< <= > >= == !=`；比较表达式作算术值用时写成 `If(b, 1, 0)`；
- **除法**：Z3 的 Int 除法在负数上不保证与 C 一致，因此显式编码向零截断除法：

  ```
  c_div(a, b) = If(same_sign(a,b), |a| / |b|, −(|a| / |b|))
  c_mod(a, b) = a − c_div(a, b) · b
  ```

- `&&` / `||` / `?:` 在符号表达式里也按短路语义构造 `If`。

### 7.5 witness 的具体复现

`abstint/interp.py` 在同一个 CFG 上做具体执行（C 截断除法、数组越界与除零事件、
`assert` 失败事件），输入取 witness 的取值。若在**同一行、同一类型**的事件上停下，
标注 `validated = True`。基准中 9 个 `CONFIRMED` 全部复现成功——这给"反例是真的"
提供了独立于 Z3 的验证。若复现路径先读到了未初始化变量（该路径本身已由 definedness 分析
报 `WARNING`），则把复现标为 inconclusive 而不是失败（具体解释器里未初始化局部变量固定为 0，
无法复现 "取任意值" 的路径）。

### 7.6 迭代加深

有界探索在 `unroll` 界内没走完时给 `UNKNOWN`——但"界不够"往往只是差一点。
`runner.refine_deepening` 只在截断来源是 `unroll` 时把 `unroll` 翻倍重试，直到得出
`CONFIRMED / REFUTED` 或到达上限（`--max-unroll`，默认 64）：

```
k = unroll                                   # 默认 8
while True:
    rr = refine(cfg, c, unroll=k)
    if rr.outcome != "UNKNOWN" or rr.limit != "unroll" or k >= max_unroll:
        return rr, k
    k = min(2 * k, max_unroll)               # 8 -> 16 -> 32 -> 64
```

- `21_deepen_refute.c`（不变量 `i + k == 16`，循环头要访问 9 次）：`unroll=8` 时 `UNKNOWN`，
  加深到 16 后 `REFUTED`（所有可行路径都枚举完了，完备）；
- `22_deepen_confirm.c`（`n ≥ 11` 才越界）：`unroll=8` 时 `UNKNOWN`，加深到 16 后
  得到 `CONFIRMED n = 11`，witness 被具体执行复现；
- 加深只针对 `unroll` 截断，不会为 `budget` / `solver` 的 `UNKNOWN` 白费力气；输出里会注明
  `[iterative deepening: unroll 8 -> 16]`。

---

## 8. 评测

### 8.1 基准设计

33 个程序（共 33 个检查点：14 个真 bug、19 个安全点），每个检查点用行尾注释
`//@ expect: safe|bug` 标注真值，`bench` 自动比对。
完整的逐项表格见 **[docs/bench_results.md](docs/bench_results.md)**（由 `bench --md` 自动生成）。

| 类别 | 程序 | 考察点 | 抽象解释 | 精化后 |
|---|---|---|---|---|
| 区间已证安全 | `01_safe_loop` | 循环内 `i∈[0,9]`，`a[i]` 安全 | SAFE | — |
| | `02_safe_div` | `x>0` 后 `x∈[1,∞)`，除数不含 0 | SAFE | — |
| | `03_safe_loop_div` | 循环内 `i∈[1,9]` | SAFE | — |
| 真 bug | `04_bug_div` | `d = x−1` 可为 0 | WARNING | CONFIRMED `x=1` |
| | `05_bug_div_loop` | 第 4 轮 `i=3` 除零；需展开 4 轮 | WARNING | CONFIRMED `n=4` |
| | `06_bug_bounds` | `a[x]`，`x ≥ 10` 越界 | WARNING | CONFIRMED `x=10` |
| | `07_bug_bounds_loop` | `i <= 4` 允许 `a[4]` | WARNING | CONFIRMED（无输入） |
| | `08_bug_assert` | `y = x−5` 可为 0 | WARNING | CONFIRMED `x=5` |
| | `13_bug_loop_n` | `n ≥ 5` 时越界 | WARNING | CONFIRMED `n=5` |
| | `17_definite_div` | 常量除数 0 | ERROR | CONFIRMED（无输入） |
| 误报（关系型） | `09_fp_relational_index` | `x==y ⇒ x−y=0` | WARNING | REFUTED |
| | `11_fp_relational_sum` | `x+y ≤ 9` 约束下标 | WARNING | REFUTED |
| | `12_fp_loop_relational` | 循环不变量 `i+k=10` | WARNING | REFUTED |
| | `15_assert_relational` | `x==y ⇒ x−y=0`（断言） | WARNING | REFUTED |
| 误报（非线性） | `10_fp_square_div` | `x*x+1 > 0` | WARNING | REFUTED |
| 误报（短路语义） | `16_short_circuit` | `x!=0 && 10/x>1` 中除法受 guard 保护 | WARNING | REFUTED |
| 函数调用 | `18_call_bug` | 被调函数里 `10 / v`，`v = x − 1` | WARNING | CONFIRMED `x=1` |
| | `19_call_safe` | 被调函数自带数组 + 循环，`a[i]` 安全 | SAFE | — |
| | `20_call_fp` | 被调函数里的 `assert(x−y==0)`（`x==y`） | WARNING | REFUTED |
| 迭代加深 | `21_deepen_refute` | `i+k=16` 的关系型安全，循环头访问 9 次，界 8 不够 | WARNING | REFUTED（加深到 16） |
| | `22_deepen_confirm` | `n ≥ 11` 才越界，需 11 轮 | WARNING | CONFIRMED `n=11`（加深到 16） |
| 未初始化读取 | `23_uninit_branch` | `x` 只在 `y > 0` 的分支里赋值 | WARNING | definedness 判定 → bug |
| | `24_uninit_safe` | 先赋值后读取 | 不报 | 不报 |
| | `25_uninit_definite` | `x` 从未赋值 | ERROR | definedness 判定 → bug |
| 语法覆盖 | `26_for_continue` | `for` + `continue`，`a[i]` 安全 | SAFE | — |
| | `27_do_while` | `do-while`，`a[i]` 安全 | SAFE | — |
| | `28_ternary_div` | `d = \|x−y\|`（三目），`d ≠ 0` 后 `10 / d` | WARNING | REFUTED |
| | `29_or_guard` | `x == 0 \|\| 10 / x > 1`（`\|\|` 短路） | WARNING | REFUTED |
| | `30_compound_mod` | `for` + `+=` + `++` + `%`（常量除数） | SAFE | — |
| | `31_assert_assume` | 两条 assert 作 assume；之后 `a[x]` 被证安全 | WARNING×2 / SAFE | CONFIRMED `x=−1`、`x=8` |
| | `32_array_read` | 数组读（在赋值右侧）越界 | WARNING | CONFIRMED `i=−1` |
| | `33_nested_for` | 嵌套 `for`，`a[j]` 安全 | SAFE | — |
| 死代码 | `14_dead_branch` | `x>5 && x<3` 不可满足 | 无检查 | 无检查 |

### 8.2 结果

- **精化前**：14 个真 bug 全部报 `WARNING/ERROR`（召回 1.000），但 19 个安全点里
  有 10 个被区间域误判为 `WARNING`（精确率 0.583）；
- **精化后**：10 个误报全部 `REFUTED`（精确率 1.000），无漏报，`UNKNOWN` 为 0；
- **witness**：10 个需要输入的 `CONFIRMED` 给出具体输入值
  （`04 / 05 / 06 / 08 / 13 / 18 / 22 / 31 的两条断言 / 32`），2 个输入无关的 `CONFIRMED`
  不需要输入；12 个全部经具体解释器复现；
- **未初始化**：2 个真 bug（`23 / 25`）由 definedness 分析判定，不走 SMT；
- **代价**：整轮 `bench`（33 个程序、33 个检查点，含 Z3 精化与迭代加深）约 1–2 秒；
  单次精化探索的状态数在 12（`05`）到 25（`12`）的量级。

### 8.3 讨论

- **误报的来源分布**：10 个误报里 6 个是"关系型"（区间域无法表达变量间关系，含被调函数里的
  断言与需要迭代加深才排掉的 `21`），1 个是"非线性运算"（`x*x ≥ 0` 被区间乘法放大），
  2 个是"短路 guard"（`&&` 的 `16`、`||` 的 `29`），1 个是"区间无法表达 `d ≠ 0` 条件"（`28`）。
  前两类恰好是符号执行/SMT 擅长的；第三类则说明两套求值必须**在语义上对齐**
  （抽象求值按短路精化环境、符号求值给检查挂 guard），否则精化就会"多杀"误报变成漏报。
- **为什么不直接全程符号执行**：有界符号探索的路径数是分支的指数；而抽象解释的
  不动点对循环天然收敛、对每一条语句只算一次。AbstInt 把昂贵的 SMT 只花在
  抽象解释留下的少数告警上——本基准 33 个检查点里，9 个被抽象解释直接证 `SAFE`、
  2 个未初始化检查由 definedness 分析判定，其余 22 个进入 SMT 精化（12 个 `CONFIRMED`、10 个 `REFUTED`）。
- **加宽阈值的作用**：阈值集合取"程序中的常量"，使 `i < 10` 这类带具体界的循环在
  加宽一步内就跳到 `[0,10]` 并收敛；没有它，`i` 会被加宽成 `[0, +∞)`，`a[i]` 的 `SAFE`
  就证不出来（要等 narrowing 阶段也补不回来：`narrow([0,∞), [0,∞)) = [0,∞)`）。

### 8.4 测试

- `tests/test_abstint.py`（45 个单元测试）：区间算术与截断除法端点、widen/narrow 的边界、
  CFG 形状、端到端检查状态、精化的三种结局（CONFIRMED/REFUTED/UNKNOWN）、
  "检查身份用 (kind, line, col) 对齐"的回归用例、函数调用内联（嵌套 / 局部数组 / 递归拒绝）、
  迭代加深（unroll 截断 → 翻倍 → REFUTED / CONFIRMED、到上限停在 UNKNOWN）、
  未初始化（may / definite / 已定义不报 / 参数已定义 / 循环里先读后写 / 被调函数局部）、
  语法覆盖（`ConstructTests`：for / do-while / break / continue / 三目 / `%` / `!` / 3 参数）等；
- `tools/fuzz_soundness.py`：随机生成带小循环的程序，对输入网格 `[-4,4]²` 逐个具体执行，
  检查 `SAFE`/`REFUTED` 结论是否与具体执行冲突、`CONFIRMED` 的 witness 是否全部可复现。
  以 200 个随机程序运行（350 个检查点、165 个 confirmed、35 个 refuted）：**0 冲突**。
- 开发中由上述测试/自检抓出并修掉的问题：
  ① 检查在抽象求值与符号求值中的序号可能因短路 `&&` 错位——改为按源码 (行, 列) 对齐检查身份，
  并加回归用例；② 不支持的运算符在求值阶段才报错导致未捕获异常——统一捕获并给出可读错误；
  ③ must/may definedness 分析的入口结点若同时是循环头（函数第一条语句就是 `while`），
  要把入口参数当作虚拟前驱参与 ∩ / ∪ 才正确；④ witness 具体复现时若先读到未初始化变量，
  该复现标为 inconclusive 而不是失败。

### 8.5 特性覆盖对照

"支持的子集"里每类语法和检查在测试里都有落点（单元测试在 `tests/test_abstint.py`，
基准在 `benchmarks/`）：

| 特性 | 基准 | 单元测试 |
|---|---|---|
| 数组越界（写 / 读） | 01, 06, 07, 09, 11–13, 19, 21, 22, 32 | `test_safe_loop_is_proved` 等 |
| 除零 / 取模 | 02–05, 10, 16–18, 28, 29 | `test_division_warning_and_error`、`test_mod_records_div_check` |
| `assert`（验证 + assume） | 08, 15, 20, 31 | `test_assert_refines_following_state`、`test_assert_confirmed_with_witness` |
| 未初始化读取 | 23, 25（24 为不报的对照） | `UninitTests`（6 个） |
| `if/else`、`while`、死分支 | 01–17, 21, 22 | `test_dead_branch_has_no_checks` |
| `for` / `do-while` / `break` / `continue` | 26, 27, 30, 33 | `test_for_continue`、`test_do_while`、`test_break_needs_smt_to_refute` |
| 三目 `?:` | 28 | `test_ternary_and_disequality` |
| `&&` / `||` / `!` 短路 | 11, 16, 29 | `test_refuted_short_circuit`、`test_not_operator_guard` |
| `+=`、`++` | 30 | `test_for_continue`（`i++` 步进） |
| 函数调用（内联 / 嵌套 / 递归拒绝） | 18, 19, 20 | `CallTests`（4 个） |
| 迭代加深 | 21, 22 | `DeepeningTests`（4 个） |
| 多参数（3 个） | — | `test_three_parameters` |
| 检查身份对齐 / 不合法输入 | — | `test_check_identity_uses_source_position`、`RunnerTests` |

另外 `bench` 强制"每个检查点都有 `//@ expect` 标注、每条标注都对应到一个检查点"，
防止基准虚标或漏标。

---

## 9. 局限性与后续工作

- **有界**：`REFUTED` 的完备性限于 `unroll` 界内。迭代加深（8 → 16 → 32 → 64）能覆盖
  中等长度的循环，再深的循环仍会停在 `UNKNOWN`；进一步可对"规律循环"做归纳或加速。
- **非关系区间域**：不能表达 `x−y`、`x+y` 这类关系；可扩展八边形域（±x±y ≤ c）
  或多面体域，把 `09/11/12` 这类误报在抽象层就消掉。
- **规模**：路径数指数增长，以 `max_states=20000` 截断；未做状态合并、去重或
  循环摘要。
- **语言子集**：无指针、位运算、全局变量、结构体；数组元素读在具体解释器里
  按 0 处理（只影响复现，不影响抽象结论）。
- **过程间只做内联**：递归不支持；函数调用只能出现在 `x = f(…)`、`f(…);`、`return f(…)`
  三种位置；调用点多时 CFG 线性膨胀。
- **未初始化检查的边界**：must/may definedness 是布尔分析，不送 SMT 精化；不跟踪数组元素
  与结构体字段。
- **整数语义**：按数学整数（与课程一致），不建模 32 位溢出。
- **SAFE 的可靠性**：抽象解释是上近似，`SAFE` 结论是可靠的；`REFUTED` 在"展开界内"
  是完备的；`UNKNOWN` 不下结论。

---

## 10. 复现

```bash
pip install -r requirements.txt

python -m abstint check benchmarks/09_fp_relational_index.c    # 单文件：误报被 REFUTED
python -m abstint check benchmarks/05_bug_div_loop.c           # 单文件：CONFIRMED + witness
python -m abstint bench benchmarks                             # 混淆矩阵
python -m abstint bench benchmarks --md docs/bench_results.md  # 重新生成结果表
python -m unittest discover -v                                 # 45 个单元测试
python tools/fuzz_soundness.py --n 100                         # 随机程序 + 具体执行对拍
```

也可以 `pip install -e .` 安装出 `abstint` 命令行。

可选参数：`--no-smt`（只看抽象解释）、`--unroll N`（初始循环展开界）、
`--max-unroll N`（迭代加深上限）、`--entry NAME`（入口函数名）、`check --json`。

---

## 11. 开发过程：两个阶段

项目按两个阶段推进，每个阶段都以"实现 → 测试 → 发现问题并修正"收尾。

### 阶段一：核心分析器（区间抽象解释 + SMT 精化）

- 前端：pycparser 解析 → 去注释（保持行号）→ 把 if / while / for / do-while / break / continue
  下降为以 guard 节点和带条件边为核心的 CFG；
- 抽象域与不动点：区间格、阈值 widening、narrowing、条件精化，RPO 工作表求解；
- 检查与精化：越界 / 除零 / assert 三类检查；对 WARNING / ERROR 做有界符号探索 + Z3 判定；
  具体解释器复现 witness；
- 评测：17 个基准（`01`–`17`），抽象解释与精化前后的混淆矩阵——精确率从 0.538 升到 1.000。

这一阶段也留下了明确的"待办清单"：区间域的非关系误报只能靠 SMT 排；循环展开界是硬编码的，
界不够就停在 `UNKNOWN`；只有三类检查；没有过程间分析；没有系统性的健壮性测试。

### 阶段二：过程间、检查面扩展与健壮性

- **过程间**：非递归函数调用内联（基准 `18`–`20`）；
- **迭代加深**：把"展开界不够就 `UNKNOWN`"改成"自动翻倍重试"（基准 `21`–`22`），
  `refine` 的结果带 `limit` 字段区分 `unroll` / `budget` / `solver` 三种截断来源；
- **新的检查类型**：未初始化变量读取（must / may definedness 数据流，基准 `23`–`25`）；
  具体解释器也跟踪定义性，便于对拍；
- **覆盖补全**：`for` / `do-while` / `break` / `continue` / 三目 / `+=` / `++` / `%` / `||` / `!`
  等此前只在冒烟测试里出现的语法，补上了基准（`26`–`33`）和单元测试，并整理出特性覆盖
  对照表（8.5）；
- **健壮性与测试**：`tools/fuzz_soundness.py` 随机程序 + 具体执行对拍；修复了检查身份在短路
  求值下按序号错位、求值阶段 `Unsupported` 未捕获两个问题；单元测试从 21 个补到 45 个；
- **打包**：`pyproject.toml`，`pip install -e .` 得到 `abstint` 命令行。

阶段二结束时：33 个基准、33 个检查点，精确率 0.583 → 1.000、召回率 1.000，0 个 `UNKNOWN`；
45 个单元测试与随机对拍全部通过。

---

*本报告与代码均为作者原创；使用的第三方库为 pycparser（BSD）与 Z3（MIT）。*
