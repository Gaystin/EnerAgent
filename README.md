# EnerAgent：基于五智能体的 EnergyPlus IDF 自动优化工作流

EnerAgent 是一个面向建筑能耗优化的 Python/Streamlit 项目。它以 EnergyPlus 的 IDF 建筑模型和 EPW 气象文件为输入，通过 LLM 生成优化建议，在知识库与物理规则约束下修改 IDF，再运行 EnergyPlus 验证修改效果。系统支持多条工作流并行迭代，并输出日志、修改后的 IDF、EnergyPlus 结果和曲线。

## 1. 系统总体逻辑

一次完整运行由五个 Agent 协作完成：

```text
输入 IDF + EPW + API Key（IDD 由 EnergyPlus 安装目录提供）
              │
              ▼
      Simulation Agent ── 第 0 轮基准模拟并提取能耗指标
              │
              ├──────────────► Climate Agent
              │                 解析气候并判断供暖/制冷主导模式
              │
              ├──────────────► Context Agent
              │                 整理历史轮次、字段频率、实际收益和目标差距
              │
              ▼
        Decision Agent ── 组合知识、上下文和 Prompt，调用 LLM 生成方案
              │
              ▼
      Optimization Agent ── 校验对象/字段/数值/物理约束并修改 IDF
              │
              ▼
      Simulation Agent ── 重新模拟修改后的 IDF 并提取指标
              │
              ▼
      更新历史、最佳结果、频率和效果 ──► 判断早停 ──► 下一轮或结束
```

第 `0` 轮始终是原始 IDF 的基准模拟；第 `1...N` 轮才会生成建议、修改 IDF 并重新模拟。多条工作流通过线程池并行执行，每条工作流拥有独立的当前 IDF、迭代历史、最佳结果和输出目录，最后再汇总全局最佳结果。

### 1.1 Simulation Agent

位置：`src/eneragent/agent/simulation/`

- 定位并调用 EnergyPlus 24.2。
- 为每条工作流和每轮迭代建立独立模拟目录。
- 确保 IDF 请求 SQLite/Tabular 输出。
- 从 `eplusout.sql` 提取总能耗、EUI、制冷能耗和供暖能耗。
- 管理临时运行目录与稳定结果目录。

### 1.2 Climate Agent

位置：`src/eneragent/agent/climate/`

- 解析所选 EPW 文件并形成气候上下文。
- 根据基准供暖/制冷能耗比判断“供暖主导”“制冷主导”或“冷热均衡”。
- 把气候和建筑冷热模式约束提供给 Decision Agent。

这里的“建筑模式”是冷热负荷模式，不是医院、学校、办公等建筑用途分类。

### 1.3 Context Agent

位置：`src/eneragent/agent/context/`

- 汇总历史迭代、字段修改历史和上一轮字段。
- 统计对象及字段使用频率。
- 记录修改后的实际节能收益，形成有效性上下文。
- 在目标模式下计算当前节能率与目标差距。

### 1.4 Decision Agent

位置：`src/eneragent/agent/decision/`

- 从 IDD/知识库取得可用对象、字段、范围和当前值。
- 将气候、建筑冷热模式、历史效果、目标差距和字段约束组合进所属 Prompt。
- 调用 OpenAI API 生成结构化优化方案。
- 解析、验证并在必要时修复方案格式。
- 当 LLM 没有返回可执行方案时，沿用原有默认建议逻辑。

### 1.5 Optimization Agent

位置：`src/eneragent/agent/optimization/`

- 校验对象类型、字段名、对象选择器、数值表达式和修改方法。
- 执行物理范围、温度、HVAC、关键字、Method 字段和冲突规则。
- 把通过校验的方案应用到当前 IDF，并保存新 IDF。
- 维护字段锁、字段修改历史和本轮实际修改详情。

## 2. 项目结构

```text
LLM-IDf-EnergyPlus-WorkFlow-main/
├─ main.py                         五 Agent 工作流框架
├─ streamlit_app.py                Streamlit 唯一启动入口
├─ pyproject.toml                  Python 包、依赖、pytest 和 Ruff 配置
├─ .env.example                    本地配置方式与 EnergyPlus 定位说明
├─ .gitignore                      不提交密钥、天气、模型和运行结果
├─ src/eneragent/
│  ├─ config.py                    Web 默认值、路径、模式名和公共配置数据类
│  ├─ models.py                    跨模块共享数据模型
│  ├─ exceptions.py                项目异常类型
│  ├─ agent/
│  │  ├─ simulation/
│  │  │  ├─ agent.py               Simulation Agent 组合入口
│  │  │  ├─ runner.py              EnergyPlus 定位、执行和结果回写
│  │  │  ├─ metrics.py             SQL 能耗指标提取
│  │  │  ├─ rules.py               模拟超时、复制和清理规则
│  │  │  └─ models.py              模拟领域数据模型
│  │  ├─ climate/
│  │  │  ├─ agent.py               Climate Agent 组合入口
│  │  │  ├─ epw_parser.py          EPW 气象解析
│  │  │  ├─ building_mode.py       冷热主导判断及相关保护
│  │  │  ├─ prompts.py             Climate Agent 专属提示文本
│  │  │  └─ models.py              气候领域数据模型
│  │  ├─ context/
│  │  │  ├─ agent.py               Context Agent 组合入口
│  │  │  ├─ history.py             迭代历史和目标差距
│  │  │  ├─ effectiveness.py       修改效果记录
│  │  │  ├─ frequency.py           对象/字段频率统计
│  │  │  ├─ prompts.py             Context Agent 专属上下文文本
│  │  │  └─ models.py              上下文领域数据模型
│  │  ├─ decision/
│  │  │  ├─ agent.py               Decision Agent 主逻辑及 LLM 调用
│  │  │  ├─ plan_parser.py         LLM 方案解析
│  │  │  ├─ plan_validator.py      方案结构与内容校验
│  │  │  ├─ plan_repair.py         方案修复流程
│  │  │  ├─ fallback.py            原有默认建议逻辑
│  │  │  ├─ models.py              决策领域数据模型
│  │  │  └─ prompts/               系统、用户、模式、重试和修复 Prompt
│  │  └─ optimization/
│  │     ├─ agent.py               Optimization Agent 组合入口
│  │     ├─ modifier.py            IDF 对象定位、字段修改与文件保存
│  │     ├─ expressions.py         数值及表达式计算
│  │     ├─ field_validator.py     字段存在性和可修改性校验
│  │     ├─ models.py              优化领域数据模型
│  │     └─ rules/                 物理、温度、HVAC、关键字、Method 与冲突规则
│  ├─ workflow/
│  │  ├─ state.py                  每条工作流及全局最佳状态
│  │  ├─ parallel.py               线程池并行调度和最终汇总
│  │  ├─ early_stop.py             目标/收敛早停判断
│  │  └─ events.py                 工作流事件数据
│  ├─ knowledge/
│  │  ├─ service.py                知识库统一服务与 Prompt 上下文组装
│  │  ├─ idd_parser.py             IDD 对象/字段解析
│  │  ├─ field_catalog.py          字段目录及候选字段组织
│  │  ├─ value_rules.py            值域和知识规则
│  │  └─ models.py                 知识库数据模型
│  ├─ libs/mappings/
│  │  ├─ registry.py               映射统一注册和查询
│  │  ├─ object_keywords.py        语义到 EnergyPlus 对象的映射
│  │  ├─ field_keywords.py         语义到字段的映射
│  │  ├─ field_semantics.py        字段含义及关联概念
│  │  └─ intent_rules.py           用户意图和候选规则
│  ├─ reporting/
│  │  ├─ plots.py                  单工作流和并行能耗曲线
│  │  └─ summaries.py              每轮及最终文本汇总
│  ├─ logging/
│  │  ├─ setup.py                  主日志和工作流日志初始化
│  │  └─ workflow_handler.py       并行线程日志归属和处理
│  └─ web/
│     ├─ app.py                    Streamlit 页面入口和运行配置表单
│     ├─ runner.py                 Web 后台执行与日志采集
│     ├─ snapshot.py               Web 运行快照生成和读取
│     ├─ state.py                  Streamlit Session State 管理
│     ├─ views.py                  工作流详情及汇总视图
│     ├─ charts.py                 页面曲线和图像导出
│     └─ styles.py                 页面 CSS 样式
└─ tests/
   ├─ characterization/            原有 Prompt、映射、结构和方法覆盖的特征保护
   ├─ unit/                        Agent、初始化和 Web 快照单元测试
   └─ integration/                 入口和模块导入集成测试
```

## 3. 运行前准备

### 3.1 软件要求

- Windows。
- Python `3.11` 或更高版本。
- EnergyPlus `24.2`。程序优先检查各磁盘根目录下的 `EnergyPlusV24-2-0/energyplus.exe`，然后检查系统 `PATH`。
- 一个可调用 OpenAI API 的 Key。

IDF 和 EnergyPlus 主版本应一致。程序使用自动定位到的 EnergyPlus 安装目录中的 `Energy+.idd`。

### 3.2 输入文件布局

根据实际任务准备以下文件。它们被 `.gitignore` 排除，不会提交到 Git：

```text
项目根目录/
├─ api_key.txt
├─ in_v24.2.idf
└─ weather/
│  ├─ Beijing.epw
│  ├─ Shanghai.epw
│  └─ Chicago.epw
```

`api_key.txt` 仅供直接运行 `main.py` 使用，其中只放 API Key 本身，不要添加变量名、引号或说明，也不要提交该文件。Web 端直接在页面输入 API Key，不会将它写入运行目录。

`.env.example` 只说明当前的本地配置方式；项目目前不会自动读取 `.env` 文件。

### 3.3 安装依赖

在项目根目录打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

只运行项目、不运行测试时，可以使用：

```powershell
python -m pip install -e .
```

## 4. 使用方式

### 4.1 直接运行 `main.py`

在 `main.py` 顶部的“Direct single-run configuration”中设置 IDF、API Key 文件、EPW 气象文件、优化模式、工作流条数、最大迭代次数和目标节能幅度，然后运行：

```powershell
python .\main.py
```

每次运行都在 `Results/` 中创建独立目录，不会覆盖之前的结果。城市名从 `WEATHER_PATH` 的 EPW 文件名自动提取。

- 收敛早停模式：`<时间戳>-<城市>-convergence-<工作流条数>-<最大迭代次数>`
- 节能目标模式：`<时间戳>-<城市>-target-<工作流条数>-<目标节能幅度>`

例如：

```text
Results/
├─ 20260830_153045_123456-Wuhan-convergence-1-50/
│  ├─ optimization_logs_并行/
│  ├─ optimization_results_并行/
│  └─ optimization_plot_并行/
└─ 20260830_164500_654321-Wuhan-target-1-30/
   ├─ optimization_logs_并行/
   ├─ optimization_results_并行/
   └─ optimization_plot_并行/
```

### 4.2 Streamlit Web 端

启动：

```powershell
python -m streamlit run .\streamlit_app.py
```

浏览器打开 Streamlit 给出的地址，在“运行配置与说明”中：

1. 上传要优化的 `.idf` 文件。
2. 上传与模型匹配的 `.epw` 气象文件。
3. 在页面顶部输入 API Key。
4. 选择“早停收敛模式”或“节能目标模式”。
5. 设置最大优化迭代轮次。
6. 设置并行工作流数量。
7. 目标模式下设置最大节能幅度目标。
8. 点击“启动并行优化与可视化”。

Web 端使用自己的运行目录，不写入 `Results/`。运行时间精确到微秒，同一分钟内重新运行也不会覆盖之前的结果：

```text
web/<YYYYMMDD_HHMMSS_微秒>/
├─ uploads/                       本次上传的 IDF 和 EPW
├─ optimization_logs_web/        日志
├─ optimization_results_web/     各工作流、各轮模拟结果和修改后 IDF
├─ optimization_plot_web/        曲线图
└─ dashboard_snapshot.json        页面实时状态快照
```

## 5. 早停模式如何选择和调整

| 模式 | `optimization_mode` | 判断方式 |
|---|---|---|
| 节能目标模式 | `target` | 达到目标总节能率后停止；默认目标 50% |
| 收敛早停模式 | `convergence` | 最近若干轮节能率变化都足够小时停止 |

工作流默认配置：

```python
early_stop_enabled = True
target_saving_pct = 50.0
early_stop_min_iterations = 2
convergence_patience = 5
convergence_min_delta_pct = 0.2
max_iterations_cap = 50
```

- `early_stop_min_iterations`：达到该历史长度前不判断早停；历史包含第 0 轮。
- `convergence_patience`：构造工作流时设置的连续节能率变化观察次数。
- `convergence_min_delta_pct`：构造工作流时设置的每次节能率绝对变化上限（百分点）。
- `max_iterations_cap`：最大优化轮数，不含第 0 轮基准模拟。

### 5.1 目标模式

Web 直接选择“节能目标模式”并填写目标。Python 中：

```python
optimizer = EnergyPlusWorkflow(..., optimization_mode="target", target_saving_pct=30.0)
optimizer.max_iterations_cap = 40
optimizer.run_optimization_loop()
```

### 5.2 收敛模式

```python
optimizer = EnergyPlusWorkflow(
    ...,
    optimization_mode="convergence",
    convergence_patience=5,
    convergence_min_delta_pct=0.2,
)
optimizer.run_optimization_loop(max_iterations=40)
```

当前收敛定义：最近 `convergence_patience` 次节能率的绝对变化均不超过 `convergence_min_delta_pct` 个百分点。

### 5.3 完全关闭早停，运行固定轮数

```python
optimizer = EnergyPlusWorkflow(..., optimization_mode="convergence")
optimizer.early_stop_enabled = False
optimizer.run_optimization_loop(max_iterations=20)
```

这样每条工作流在没有模拟、数据或方案错误中断的情况下运行到 20 个优化轮次。Web 页面目前不提供完全关闭早停的开关，需要时可通过 Python 代码直接调用工作流。

## 6. 输出结果说明

直接运行 `main.py` 和 Web 端都会保存日志、模拟结果和图表，但运行根目录和附加文件不同：

- `main.py`：保存在 `Results/<时间戳-城市-模式-工作流条数-模式参数>/`，每次运行独立保存。
- Web 端：保存在 `web/<YYYYMMDD_HHMMSS_微秒>/`，额外包含 `uploads/` 和 `dashboard_snapshot.json`。

### `optimization_logs_*`

保存主日志和各工作流日志，包括每轮状态、LLM 方案、参数修改、能耗、早停原因、耗时及对象/字段频率。

### `optimization_results_*`

按 `workflow_1`、`workflow_2` 等隔离，并按 `initial_baseline`、`iteration_1` 等轮次保存 EnergyPlus 产物、SQLite 结果和修改后的 IDF。

### `optimization_plot_*`

保存单工作流能耗曲线和并行工作流对比图。所有生成的图片均同时保存为同名 `.png` 和 `.svg` 文件。
