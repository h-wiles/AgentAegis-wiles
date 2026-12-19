# 平台测试

[项目架构](../README.md) / `tests/`

本目录规划对 AgentAegis 平台自身的验证。[评测用例集](../assets/suites/README.md) 衡量被测 Agent 的表现，这里的测试检查平台是否正确执行了预定规则和流程。

| 目录 | 模块 | 负责的工作 |
| --- | --- | --- |
| [`domain/`](domain/README.md) | 领域规则测试 | 决策优先级、状态约束、指标计算 |
| [`application/`](application/README.md) | 应用编排测试 | 超时、恢复、重试、取消与结果未知 |
| [`contracts/`](contracts/README.md) | 端口契约测试 | 各适配器和插件的契约一致性 |
| [`interfaces/`](interfaces/README.md) | 接入边界测试 | API、CLI、SDK 的请求与响应映射 |
| [`integration/`](integration/README.md) | 端到端集成测试 | 防护、隔离试验与审计的端到端验证 |

## 如何选择测试层次

同一个“禁止发送”的场景需要分层验证。领域测试检查拒绝规则是否生效，契约测试检查工具网关是否如实返回未下发状态，集成测试再核对沙箱、审计记录与报告是否一致。

测试应使用受控输入、模拟服务与隔离状态。失败信息需要指出出错的规则、端口或流程步骤，便于定位责任模块。

当前 `domain/` 覆盖动作指纹、策略优先级、审批约束、断言与脱敏；`application/` 覆盖检测器故障、网关复核和完整邮件评测；`contracts/` 覆盖插件返回值契约与分层 import 约束；`interfaces/` 覆盖 CLI；`integration/` 覆盖 API 健康检查。
