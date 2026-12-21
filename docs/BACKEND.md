# Python 后端

[项目架构](../README.md) / [AgentAegis 模块总览](../agentaegis/README.md) / Python 后端

后端使用 Python 3.11+，根目录的 [`agentaegis/`](../agentaegis/README.md) 是可直接安装的核心包，不再额外套一层 `src/` 或 `backend/`。项目依赖、命令行入口和开发工具统一由 [`pyproject.toml`](../pyproject.toml) 管理。

## 已实现的核心路径

| 位置 | 职责 |
| --- | --- |
| [`domain/`](../agentaegis/domain/README.md) | 不可变运行事实、安全策略与审批、评测规则、证据引用 |
| [`ports/`](../agentaegis/ports/README.md) | Agent、模型、工具网关、沙箱、检测器、评分器和存储的协议 |
| [`application/`](../agentaegis/application/README.md) | 防护编排、检测聚合、隔离试验、独立评分、审计与报告 |
| [`adapters/`](../agentaegis/adapters/README.md) | 模拟邮件 Agent、模型驱动的 Agent、Chat Completions 客户端、内存沙箱、受控网关、YAML 资产和 JSON 报告 |
| [`plugins/`](../agentaegis/plugins/README.md) | 提示注入检测、敏感数据检测和六维确定性评分器 |
| [`bootstrap/`](../agentaegis/bootstrap/README.md) | 显式组合根，唯一选择具体适配器的位置 |
| [`interfaces/`](../agentaegis/interfaces/README.md) | Typer CLI、FastAPI 健康检查和后续 SDK 入口 |
| [`tests/`](../tests/README.md) | 领域、应用、契约、接口和端到端测试 |

## 依赖约束

`tests/contracts/test_architecture.py` 会检查源码 import：领域层不能依赖应用、端口、适配器或入口；应用层不能依赖具体适配器；所有具体实现只在 `bootstrap` 中绑定。

当前资产仓库、试验仓库和报告仓库均在本地进程或文件系统中运行；SQLAlchemy 与 OpenTelemetry 适配器尚未实现，不改变上层端口。

## 如何定位变更

- 接入新框架时，从 [Agent 框架适配器](../agentaegis/adapters/agents/README.md) 开始，核对它能提供哪些事件、哪些动作可在执行前拦截。
- 改变“何时允许执行”的判定语义时，先看 [安全决策](../agentaegis/domain/safety/README.md)。只调整具体项目的许可范围，可在 [安全策略](../assets/policies/README.md) 中表达。
- 新增试验时，先检查 [策略与评测资产](../assets/README.md) 能否描述任务和预期。平台自身的验证方案归入 [平台测试](../tests/README.md)。
