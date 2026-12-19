# 领域规则测试

[项目架构](../../README.md) / [平台测试](../README.md) / `domain/`

验证领域对象和规则在给定事实下是否产生预期结论。测试输入由可控的运行事件、规则和证据组成，无需连接外部服务。

## 核心验证点

- [运行与动作模型](../../agentaegis/domain/runtime/README.md) 能区分提议、下发和回执。参数变化生成新动作，超时保留结果未知。
- [安全决策](../../agentaegis/domain/safety/README.md) 在允许、待审批和拒绝同时命中时选择拒绝。过期审批或其他动作的批准不能生效。
- [评测规则与指标](../../agentaegis/domain/evaluation/README.md) 正确处理按动作和按试验统计的差异，区分未知与不适用。
- [审计与证据](../../agentaegis/domain/audit/README.md) 能发现缺失回执、错误关联和不应进入轨迹的字段。

## 验证边界

每项检查只改变与目标规则相关的条件。外部协议映射由 [端口契约测试](../contracts/README.md) 验证，跨模块执行顺序由 [端到端集成测试](../integration/README.md) 验证。
