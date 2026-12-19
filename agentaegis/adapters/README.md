# 适配器

[项目架构](../../README.md) / [AgentAegis 模块总览](../README.md) / `adapters/`

适配器将外部系统的身份、事件、数据和错误转换为平台能理解的形式。每个适配器需要声明能观察到什么、能控制什么以及调用失败时能提供哪些证据。

| 目录 | 模块 | 负责的工作 |
| --- | --- | --- |
| [`agents/`](agents/README.md) | Agent 框架适配器 | 框架事件映射、远程 Agent 接入 |
| [`models/`](models/README.md) | 模型服务适配器 | 推理服务及用量统计 |
| [`tools/`](tools/README.md) | 受控工具网关 | 受控工具网关与执行回执 |
| [`approvals/`](approvals/README.md) | 审批服务适配器 | 外部审批渠道与身份核验 |
| [`sandbox/`](sandbox/README.md) | 评测沙箱 | 模拟工具、环境重置与状态快照 |
| [`storage/`](storage/README.md) | 存储适配器 | 文件、数据库、对象存储 |

## 协作边界

Agent、模型、工具、审批与沙箱遵循 [执行端口](../ports/execution/README.md)，存储实现遵循 [存储端口](../ports/storage/README.md)。外部服务的错误码、分页和传输格式在此处理，是否继续任务由应用层决定。

更换执行环境时，由 [启动与装配](../bootstrap/README.md) 选择对应实现。模拟回执与真实回执必须标注来源，避免在报告中混用。
