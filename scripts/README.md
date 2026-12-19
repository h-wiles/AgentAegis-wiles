# 开发脚本

[项目架构](../README.md) / `scripts/`

这里存放开发、检查和数据准备脚本，例如环境校验、资产检查或本地测试数据生成。

脚本只负责参数解析和调用，不复刻业务规则。可复用逻辑应放在 [`agentaegis/`](../agentaegis/README.md)，平台测试放在 [`tests/`](../tests/README.md)。

当前没有必须执行的脚本。
