# Python 后端

[项目架构](../README.md) / [AgentAegis 模块总览](../agentaegis/README.md) / Python 后端

后端使用 Python 3.11+，根目录的 [`agentaegis/`](../agentaegis/README.md) 是可直接安装的核心包，不再额外套一层 `src/` 或 `backend/`。项目依赖、命令行入口和开发工具统一由 [`pyproject.toml`](../pyproject.toml) 管理。

| 位置 | 职责 |
| --- | --- |
| [`agentaegis/`](../agentaegis/README.md) | 领域模型、应用用例、端口、适配器和入口 |
| [`tests/`](../tests/README.md) | Python 后端及完整业务流程测试 |
| [`web/`](../web/README.md) | 独立的 TypeScript 前端，不属于 Python 包 |

当前提供 FastAPI 健康检查和 CLI 启动入口。业务用例仍按模块文档规划，尚未接入真实 Agent、策略存储和评测执行器。

## 如何定位变更

- 接入新框架时，从 [Agent 框架适配器](../agentaegis/adapters/agents/README.md) 开始，核对它能提供哪些事件、哪些动作可在执行前拦截。
- 改变“何时允许执行”的判定语义时，先看 [安全决策](../agentaegis/domain/safety/README.md)。只调整具体项目的许可范围，可在 [安全策略](../assets/policies/README.md) 中表达。
- 新增试验时，先检查 [策略与评测资产](../assets/README.md) 能否描述任务和预期。平台自身的验证方案归入 [平台测试](../tests/README.md)。
