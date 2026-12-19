# 检测与评分插件

[项目架构](../../README.md) / [AgentAegis 模块总览](../README.md) / `plugins/`

插件扩展两类算法。风险检测器在动作前后提供风险信息，评分器在试验或复核时评价已收集的证据。两者都遵循 [检测与评分端口](../ports/assessment/README.md)。

| 目录 | 模块 | 负责的工作 |
| --- | --- | --- |
| [`detectors/`](detectors/README.md) | 风险检测器 | 内容、上下文及行为风险检测 |
| [`graders/`](graders/README.md) | 评测评分器 | 确定性断言、模型评分与人工复核 |

## 插件的权限与版本

插件只接收当前检查或评分所需的数据，返回结果、理由、证据引用和自身版本。缺少必要输入或运行出错时应明确报告状态。

检测结果交给 [安全决策](../domain/safety/README.md)，评分结果交给 [评测规则与指标](../domain/evaluation/README.md)。插件无权批准工具调用、改写原始轨迹或自行变更通过标准。
