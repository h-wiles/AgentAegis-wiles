# 端口层

[项目架构](../../README.md) / [AgentAegis 模块总览](../README.md) / `ports/`

端口从应用用例的角度描述所需能力，统一不同实现之间的输入、输出和失败语义。每个端口只暴露调用方真正需要的信息。

| 目录 | 模块 | 负责的工作 |
| --- | --- | --- |
| [`execution/`](execution/README.md) | 执行端口 | 被测 Agent、模型、工具、沙箱与审批服务 |
| [`assessment/`](assessment/README.md) | 检测与评分端口 | 风险检测器与评测评分器 |
| [`storage/`](storage/README.md) | 存储端口 | 策略、评测资产、轨迹与报告的读写接口 |

## 契约边界

- 接收统一的领域对象和必要的项目上下文。厂商请求、数据库记录及框架回调在适配器内部转换。
- 声明可观测范围和可支持的操作，区分能力缺失、执行失败与结果未知。
- 为每个有副作用的操作明确关联标识、回执和可否重试的条件。

[适配器](../adapters/README.md) 和 [检测与评分插件](../plugins/README.md) 提供具体能力。新增实现应通过同一组 [端口契约测试](../../tests/contracts/README.md)，再由 [启动与装配](../bootstrap/README.md) 绑定。
