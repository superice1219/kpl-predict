---
name: /kpl-analyze
description: KPL增量分析 - 检测数据变化，生成排名预测与晋级分析报告(.md)
---

当用户输入 `/kpl-analyze` 时，执行以下操作：

```bash
python 分析脚本/kpl_analyze.py
```

脚本流程：
1. 对比当前JSON与上次快照，检测新增比赛结果
2. 报告受影响的组别
3. 调用 `quantitative_analysis.py` 生成完整分析报告（.md文件）
4. 保存快照供下次对比

输出报告位于 `报告/` 文件夹，包含：
- 各组ELO评分和积分榜
- 剩余赛程预测
- 各组排名概率分布
- 晋级/淘汰分析
