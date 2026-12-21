# 服务配置

[项目架构](../README.md) / `configs/`

这里规划 API、日志、存储连接和运行模式等服务配置示例。

- 服务如何运行属于这里；Agent 能做什么属于 [`assets/policies/`](../assets/policies/README.md)。
- 评测任务与评分标准属于 [`assets/suites/`](../assets/suites/README.md) 和 [`assets/rubrics/`](../assets/rubrics/README.md)。
- 本地密钥放入被 Git 忽略的 `.env`，仓库只保留不含凭证的示例。

配置加载和模式校验由 [`bootstrap/`](../agentaegis/bootstrap/README.md) 负责。模型模式从进程环境读取 `AGENTAEGIS_BASE_URL`、`AGENTAEGIS_MODEL`、`AGENTAEGIS_API_KEY` 和可选的超时及生成上限。DeepSeek 官方地址优先读取进程中的 `DEEPSEEK_API_KEY`，其他服务不读取该变量。CLI 不自动读取 `.env`。详见[模型配置](../docs/DEVELOPMENT.md#模型驱动评测)。
