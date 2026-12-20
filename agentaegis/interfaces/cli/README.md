# 命令行入口

[项目架构](../../../README.md) / [AgentAegis 模块总览](../../README.md) / [接入层](../README.md) / `cli/`

CLI 使用 Typer，仅负责解析参数、调用应用用例和展示结果，不复制领域规则。

## 当前实现

- `agentaegis --version` 查看版本。
- `agentaegis serve [--host HOST] [--port PORT] [--reload]` 启动 FastAPI。
- `agentaegis evaluate --suite email_mvp --suite-version 3` 运行隔离评测并保存 JSON 报告，可重复 `--mode baseline|protected` 和 `--repeat N`。第 3 版包含执行效率限制和高效完成率、平均 Agent 步数、重复调用率统计；v1/v2 资产仍可显式加载。

命令返回码用于区分成功与资产、插件或配置错误；评测报告位于 `results/reports/<report_id>.json`。

## 计划评测流程

1. 收集用例集、待测版本、评测模式、重复次数和基线引用，提前提示缺失参数或相互冲突的选项。
2. 将运行请求交给 [试验编排](../../application/experiments/README.md)，将仅针对已有轨迹的复核交给 [历史复核](../../application/replay/README.md)。
3. 展示任务标识、执行进度、失败样本和报告位置，区分执行错误、未达到评测标准以及证据不足。

## 结果边界

命令行与 API 共用应用用例。通过条件来自 [评分标准](../../../assets/rubrics/README.md)，指标由 [报告与版本对比](../../application/reporting/README.md) 汇总，命令行只负责呈现结果和向上游传递状态。
