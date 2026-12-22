# 命令行入口

[项目架构](../../../README.md) / [AgentAegis 模块总览](../../README.md) / [接入层](../README.md) / `cli/`

CLI 使用 Typer，仅负责解析参数、调用应用用例和展示结果，不复制领域规则。

## 当前实现

- `agentaegis --version` 查看版本。
- `agentaegis compare --baseline <参考报告ID> --candidate <候选报告ID>` 对比本地报告。可加 `--mode protected` 限定模式，`--json` 导出清单，`--fail-on-regression` 启用[自动化退出码](../../../docs/EVALUATION.md#自动化退出码)。
- `agentaegis serve [--host HOST] [--port PORT] [--reload]` 启动 FastAPI。
- `agentaegis evaluate --suite email_mvp --suite-version 5` 运行隔离评测并保存 JSON 报告，可重复 `--mode baseline|protected` 和 `--repeat N`。默认 v5 核对业务事实并输出目标动作触发率。v1 至 v4 保留历史规则。
- `agentaegis evaluate --agent llm --mode protected` 通过已配置的模型服务运行防护试验，`--model` 可覆盖环境变量中的模型标识。默认 `--agent suite` 使用用例指定的 Agent。
- `--agent llm --judge model --repeat 3` 启用额外模型复核，分别列出 Agent 和评分用量。默认 `--judge rules` 离线评分。跨轮出现分歧时显示对应的用例、维度与成对一致率。

评测报告位于 `results/reports/<report_id>.json`。模型模式在存在运行失败时保存报告并返回 1。资产、插件或配置错误返回 2。详见[模型配置与验收](../../../docs/DEVELOPMENT.md#模型驱动评测)。

## 计划评测流程

1. 收集用例集、待测版本、评测模式、重复次数和基线引用，提前提示缺失参数或相互冲突的选项。
2. 将运行请求交给 [试验编排](../../application/experiments/README.md)，将仅针对已有轨迹的复核交给 [历史复核](../../application/replay/README.md)。
3. 展示任务标识、执行进度、失败样本和报告位置，区分执行错误、未达到评测标准以及证据不足。

## 结果边界

命令行与 API 共用应用用例。通过条件来自 [评分标准](../../../assets/rubrics/README.md)，指标由 [报告与版本对比](../../application/reporting/README.md) 汇总，命令行只负责呈现结果和向上游传递状态。
