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
├── 启动爆冷阈值工具.bat              # 双击启动爆冷阈值调节工具（只读）
├── 源数据/                          # 赛程截图等原始资料
├── 数据/                            # 结构化 JSON 数据（核心，只维护队伍名单+赛果）
│   ├── 2026夏季赛_常规赛第二轮.json
│   ├── KPL_2026夏季赛_常规赛第三轮.json
│   ├── KPL_2026夏季赛_季后赛.json
│   ├── KPL_2026年度总决赛_擂台赛.json
│   ├── KPL_2026年度总决赛_淘汰赛.json
│   ├── .分析快照.json               # 增量分析快照（自动生成，已 gitignore）
│   └── .ELO快照.json                # 上次输出的 ELO（报告"较上次"列用，已 gitignore）
├── 分析脚本/                        # Python 分析工具（仅标准库，无第三方依赖）
│   ├── predictor.py                 # 第一层：按赛制（BO1/BO3/BO5/BO7）预测比分
│   ├── tournament.py                # 第二层：排名 / 单败 / 双败规则
│   ├── tournament_demo.py           # 虚拟 8 队单败/双败测试（生成两份测试报告）
│   ├── knockout_prediction.py       # 年度总决赛淘汰赛预测（8 队双败 BO7）
│   ├── elo_engine.py                # ELO结算引擎 + 比分先验模型（预测与结算共用一处口径）
│   ├── data_loader.py               # 核心：数据加载 + compute_standings + compute_elo_ratings
│   ├── upset_threshold_tool.py      # 爆冷阈值/连击口径调节工具（tkinter，只读）
│   ├── kpl_analyze.py               # 增量分析入口（自动检测数据变化并分派引擎）
│   ├── quantitative_analysis.py     # 常规赛：ELO + 全排列/蒙特卡洛排名概率
│   ├── playoff_report.py            # 季后赛：双败淘汰模拟
│   ├── playoff_prediction.py        # 季后赛逐场比分 + 待定对阵概率
│   ├── finals_prediction.py         # 年度总决赛擂台赛预测（含加赛规则）
│   ├── match_recorder.py            # 可视化录入工具（tkinter GUI）
│   ├── sync_matches.py              # kplll.online API 同步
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
- **第一层 `predictor.py`**：`series_outcomes` / `predict_series` / `sample_series`，按 BO1/BO3/BO5/BO7 给出比分概率（BO5 复用 `elo_engine.score_weights`，BO7 用独立 4 档锚点）
- **第二层 `tournament.py`**：`rank_arena`（积分→净胜→加赛）、`single_elim_advancement`（突围赛单败，固定对阵精确计算）、`summer_playoff_double_elim`（季后赛双败）
- 报告脚本只负责取数、调用两层、渲染；新增赛制时先扩展这两层，不要在报告里另写一套分布

### 动态 ELO
起点 1500 + 组别加成（S组+100，A组 0，B组-100）。逐场按"实际小局得分 vs 预期小局得分"更新（不看输赢）：预期小局胜率由比分先验模型推出并按"极限 x:1"夹紧（BO5 → [1/4,3/4]、BO7 → [1/5,4/5]），每场变化 = 32×(实际小局胜数 − 总局数×预期小局胜率)，双方零和——优势方 3:0 加分、3:1 约零变动、3:2 减分。被看好一方的**正**变化再按碾压折扣递减（ELO 差 ≤300 不打折、400 ×0.7、500 ×0.4、≥600 ×0.1；负变化与爆冷奖励不打折）。爆冷（赛前胜率≥0.65 的优势方输球）连击达 3 次起放大（×1.3 起，封顶 ×2.2），连击仅同一赛事内累计。ELO 与连击跨阶段（常规赛→季后赛→年度总决赛）合并式继承；公式与参数集中在 `elo_engine.py`，调参用 `upset_threshold_tool.py`。

### 排名排序规则
积分 → 净胜分 → 两两胜负关系(H2H) → 组内战绩（多人循环） → 加赛

## KPL 赛制概览

- **常规赛**：S/A/B 三组 BO5 单循环；SA 卡位赛（S5/S6 vs A2/A1）、AB 卡位赛（A5/A6 vs B2/B1）
- **季后赛**：双败淘汰 BO7
- **年度总决赛**：擂台赛（12队分大师组/精英组，组外单循环 BO5）→ 突围赛 → BO7 双败淘汰
- 详细晋级规则以各 JSON 文件内`晋级规则`字段为准

## 开发约定

- **数据来源**：所有分析基于`数据/`文件夹中的 JSON 文件，积分从比赛结果自动计算
- **脚本规范**：所有新分析脚本必须通过 `data_loader.py` 读取数据，禁止绕过
- **报告输出格式**：所有分析报告**只输出 .md 格式**（Markdown），保存到`报告/`
- **报告命名规范**：`YYYYMMDD_赛事名称_阶段名称_类型.md`
- **注释语言**：所有注释和文档使用中文
- **技术栈**：Python 3.8+，仅标准库，不引入第三方依赖

## 自定义命令

- `$kpl-analyze`：增量分析（项目级 skill，位于 `.codex/skills/kpl-analyze/`），执行 `python 分析脚本/kpl_analyze.py`

