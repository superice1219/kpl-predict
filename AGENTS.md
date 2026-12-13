# AGENTS.md

本文件为 Codex 在本仓库中工作提供指引。

## 项目说明

这是一个**KPL（King Pro League，王者荣耀职业联赛）赛事预测程序**。通过 Codex 对话方式与用户交互，基于动态 ELO 评分和全排列/蒙特卡洛概率计算提供赛事预测分析。

## 文件夹结构

```
KPL Pridict/
├── AGENTS.md                        # Codex 项目指引（本文件）
├── README.md                        # 使用说明
├── 启动录入工具.bat                  # 双击启动录入工具
├── 启动阶段分析.bat                  # 双击启动极简阶段分析工具
├── 启动看板.bat                      # 双击启动本地 Web 数据看板（实时积分榜/ELO折线/对阵图/预测器/报告中心）
├── 启动爆冷阈值工具.bat              # 双击启动爆冷阈值调节工具（只读）
├── 源数据/                          # 赛程截图等原始资料
├── 数据/                            # 结构化 JSON 数据（核心，只维护队伍名单+赛果）
│   ├── 历史赛事/                    # 2024–2026 共 12 届已完结四大赛事合并归档（供 ELO 跨届回放）
│   ├── （进行中阶段 JSON）           # 新赛季进行中阶段放于根目录，完结后归档至 历史赛事/
│   ├── .分析快照.json               # 增量分析快照（自动生成，已 gitignore）
│   └── .ELO快照.json                # 上次输出的 ELO（报告"较上次"列用，已 gitignore）
├── 分析脚本/                        # Python 分析工具（仅标准库，无第三方依赖）
│   ├── season_rules.py              # KPL 全年四大赛事赛程安排、赛制模板与年度总决赛积分规则
│   ├── predictor.py                 # 第一层：按赛制（BO1/BO3/BO5/BO7/BO9）预测比分
│   ├── tournament.py                # 第二层：排名 / 卡位赛 / 单败（单轮与多轮） / 双败（10队与8队）
│   ├── tournament_demo.py           # 虚拟 8 队单败/双败测试（生成两份测试报告）
│   ├── test_season_mechanics.py     # 全年赛程与赛事机制单元测试（unittest）
│   ├── seat_match_prediction.py     # 春/夏季赛卡位赛预测（SA/AB BO7 单败）
│   ├── challenger_cup_prediction.py # 挑战者杯预测（32队单败 BO5/BO7 + 8队双败 BO7/总决赛 BO9）
│   ├── knockout_prediction.py       # 年度总决赛淘汰赛预测（8 队双败 BO7）
│   ├── elo_engine.py                # ELO结算引擎 + 比分先验模型（预测与结算共用一处口径）
│   ├── data_loader.py               # 核心：数据加载 + compute_standings + compute_elo_ratings
│   ├── upset_threshold_tool.py      # 爆冷阈值/连击口径调节工具（tkinter，只读）
│   ├── kpl_analyze.py               # 增量分析入口（自动检测全年四大赛事各阶段并分派引擎）
│   ├── dashboard_server.py          # 本地 Web 数据看板服务（仅标准库，前端位于 分析脚本/web/）
│   ├── quantitative_analysis.py     # 常规赛（春/夏季赛一/二/三轮）：ELO + 全排列/蒙特卡洛排名概率
│   ├── playoff_report.py            # 季后赛（春/夏季赛通用 10 队）：双败淘汰模拟
│   ├── playoff_prediction.py        # 季后赛逐场比分 + 待定对阵概率
│   ├── finals_prediction.py         # 年度总决赛擂台赛预测（含突围赛与加赛规则）
│   ├── match_recorder.py            # 可视化录入工具（tkinter GUI）
│   ├── sync_matches.py              # kplll.online API 同步（支持全年四大赛事与模板生成）
│   ├── sync_history.py              # 2024 起历史四大赛事同步归档工具（写入 数据/历史赛事/）
│   ├── elo_backtest.py              # 2024 起跨届衰减 ELO 回测与新旧口径对比报告生成
│   ├── generate_md_report.py        # 基础积分榜报告
│   └── git_auto.py                  # 手动 git 自动提交工具
└── 报告/                            # 分析报告输出（仅 .md 格式，已 gitignore）
```

## 典型工作流

```
比赛日 → 录入工具或手动更新 JSON → python 分析脚本/kpl_analyze.py（增量分析出报告）
      → git 自动提交留痕
```

## JSON 数据格式

JSON 中**只需维护队伍名单和比赛结果**，积分/净胜分/排名全部由 `data_loader.compute_standings()` 自动计算：

- **队伍名单**：各组字符串列表，如 `"队伍": ["广州TTG", "北京WB", ...]`
- **比赛结果**：`历史比赛结果` 数组，如 `{"日期": "2026-08-27", "队伍1": "上海EDG.M", "队伍2": "杭州LGD.NBW", "比分": "4:1", "组别": "败者组"}`

组别动态识别：脚本自动识别 JSON 中任意含"队伍"列表的键（常规赛 S/A/B 组、季后赛 胜者组/败者组、年度总决赛 大师组/精英组），不硬编码组别。

注意：比赛结果中的`组别`字段可能不准确，实际组别以各组`队伍`列表为准。

**突围赛**并入年度总决赛的擂台赛 JSON：`突围赛` 段保存 6 支参赛队与晋级规则，比赛结果的`组别`写 `突围赛`。`data_loader` 不把`突围赛`当作积分组（淘汰赛不算积分榜），ELO 仍照常延续。

## 使用数据加载器

```python
from 分析脚本.data_loader import KPLDataLoader

loader = KPLDataLoader()
data = loader.load_latest()                    # 加载最新数据
standings = loader.compute_standings()          # 自动计算各组积分榜
matches = loader.get_remaining_matches()        # 获取剩余赛程
h2h = loader.get_h2h_records()                  # 获取各组胜负关系
ratings = loader.compute_elo_ratings()          # 动态 ELO 评分
streaks = loader.last_streaks                   # 本阶段结束时的爆冷连击状态（跨阶段继承用）
```

## 分析方法要点

### 概率计算方法选择
| 剩余场次 | 组合数 | 方法 |
|----------|--------|------|
| ≤9 | ≤1008万 | 全排列（精确） |
| ≥10 | >6000万 | 蒙特卡洛模拟（固定当前 ELO） |

### 预测的两层结构
- **赛程与规则配置 `season_rules.py`**：集中维护全年四大赛事赛程、阶段识别、JSON 模板生成与 2026 年度总决赛积分表（`compute_annual_finals_standings`）
- **第一层 `predictor.py`**：`series_outcomes` / `predict_series` / `sample_series`，基于 `elo_engine` 的 Map-ELO + Beta-Binomial 负二项解析模型，统一导出 BO1/BO3/BO5/BO7/BO9 全部比分与大场胜率（无手工锚点表）
- **第二层 `tournament.py`**：`rank_arena`（积分→净胜→加赛）、`single_elim_advancement`（单轮单败：突围赛/卡位赛）、`seat_match_prediction`（SA/AB 卡位赛）、`multi_round_single_elim`（挑战者杯 32→16 BO5 + 16→8 BO7）、`kpl_playoff_double_elim`（春/夏季赛通用 10 队双败 BO7）、`double_elim_bracket`（8 队双败，支持 `final_best_of=9` 挑战者杯总决赛）
- 报告脚本只负责取数、调用两层、渲染；新增赛制时先扩展这两层，不要在报告里另写一套分布

### 动态 ELO（v4：Map-ELO 统一建模 + 混合更新 + 跨届软重置）
从 2024 春季赛起按四大核心赛事（春季赛/夏季赛/年度总决赛/挑战者杯）逐场累计，取消原 S/A/B 组初始加成：KPL 固定席位统一 1500 起步、K甲及 KPL 临时席位 1400 起步、其他赛道 1300 起步。每进入新一届赛事触发一次**换届软重置（均值回归）**：对所有已登记的 **KPL 与 K甲（含临时席位）** 战队（含当届未参赛队）向各自赛道基线收缩 `E_new = base + λ×(E_old − base)`（默认 `λ = 0.75`，等价于旧届权重按 `λ^k` 衰减），其他非职业赛道不收缩；同一赛事内各阶段（如常规赛→卡位赛→季后赛）连续继承不衰减。ELO 定义为**单小局实力分**（`q1 = 1/(1+10^((E2-E1)/400))`），通过带同场相关性 `ρ = 0.05` 的 **Beta-Binomial 负二项分布**解析导出任意 BO1/BO3/BO5/BO7/BO9 的精确比分与系列赛胜率 `P_series`。每场结算采用**大场胜负 + √N 归一化小局净胜偏差**混合公式：`ΔE1 = 10×(I(s1>s2) − P_series) + (12/√(N/4))×(s1 − N×q1)`，双方严格零和（移除原零触发的连击放大与硬夹紧折扣）。公式与参数集中在 `elo_engine.py`，历史归档位于 `数据/历史赛事/`，回测脚本见 `elo_backtest.py`。

### 排名排序规则
积分 → 净胜分 → 两两胜负关系(H2H) → 组内战绩（多人循环） → 加赛

## KPL 全年赛事体系概览（2026 十周年赛制）

全年按时间顺序包含四大核心赛事，配置集中在 `分析脚本/season_rules.py`：

1. **KPL春季赛（1月14日 – 4月11日，18 队）**：
   - 常规赛第一轮（18 队抽签分 3 组，单循环 BO5 → 各组 1-2 进 S 组、3-4 进 A 组、5-6 进 B 组）
   - 常规赛第二轮（S/A/B 三组单循环 BO5，B3-B6 淘汰）
   - 卡位赛（SA：S5 vs A2, S6 vs A1；AB：A5 vs B2, A6 vs B1，单场 BO7 单败）
   - 常规赛第三轮（S/A 两组单循环 BO5，S1-S4 胜者组，S5-S6 与 A1-A4 败者组，A5-A6 淘汰）
   - 季后赛与总决赛（10 队双败淘汰 BO7 + 巅峰对决）
2. **王者荣耀挑战者杯（4月25日 – 5月23日，32 队跨赛道，2026 年调整至上半年并计入年总积分）**：
   - 第一阶段单败淘汰赛：32 进 16（BO5）→ 16 进 8（BO7），春季赛冠亚军固定种子分列半区，跨级赛道对局适用「挑战者的祝福」
   - 第二阶段双败淘汰赛：8 强重抽签打 BO7 双败淘汰，**总决赛采用 BO9（九局五胜制 + 第 9 局巅峰对决）**
3. **KPL夏季赛（6月17日 – 9月12日，18 队）**：同春季赛完整五阶段（常规赛三轮 + 卡位赛 + 10 队双败季后赛 BO7）
4. **KPL年度总决赛（10月2日 – 11月14日，全年积分前 12 名）**：
   - **年度总积分** = 春季赛积分（100/80/60/60/40/20/10/5）+ 挑战者杯积分（85/60/40/20/10，仅 KPL 队）+ 夏季赛积分（120/100/80/80/50/30/20/10）；同分优先比较夏季赛排名；1-6 名进大师组、7-12 名进精英组
   - 擂台赛（组外单循环 BO5，大师组须执行 7 人大名单全员登场「大师轮换」）→ 突围赛（6 队 BO7 单败，高顺位挑对手）→ 淘汰赛（8 队 BO7 双败，大师组前 2 种子签位）
- 详细晋级规则以 `season_rules.py` 与各 JSON 文件内`赛制说明`/`晋级规则`字段为准

## 开发约定

- **数据来源**：所有分析基于`数据/`文件夹中的 JSON 文件，积分从比赛结果自动计算
- **脚本规范**：所有新分析脚本必须通过 `data_loader.py` 读取数据，禁止绕过
- **报告输出格式**：所有分析报告**只输出 .md 格式**（Markdown），保存到`报告/`
- **报告命名规范**：`YYYYMMDD_赛事名称_阶段名称_类型.md`
- **注释语言**：所有注释和文档使用中文
- **技术栈**：Python 3.8+，仅标准库，不引入第三方依赖

## 自定义命令

- `$kpl-analyze`：增量分析（项目级 skill，位于 `.codex/skills/kpl-analyze/`），执行 `python 分析脚本/kpl_analyze.py`

