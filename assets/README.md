# 策略与评测资产

[项目架构](../README.md) / `assets/`

这里规划可版本化的业务资料。一次试验引用明确版本的策略、用例、环境与评分标准，便于判断两次试验之间究竟改变了什么。

| 目录 | 模块 | 负责的工作 |
| --- | --- | --- |
| [`policies/`](policies/README.md) | 安全策略 | 版本化的权限、风险和审批策略 |
| [`suites/`](suites/README.md) | 评测用例集 | 正常任务、授权红队场景与回归用例集 |
| [`fixtures/`](fixtures/README.md) | 试验数据与初始环境 | 合成数据、模拟工具及环境初始状态 |
| [`rubrics/`](rubrics/README.md) | 评分标准 | 独立的评分标准与通过条件 |

## 如何组合一组评测

以邮件草稿任务为例，策略限制发送权限，用例规定用户目标，试验数据提供初始邮箱，评分标准说明如何核对草稿和发件记录。[试验编排](../agentaegis/application/experiments/README.md) 负责解析这些引用并安排试验。

策略描述被测系统如何决策，评分标准独立描述应当出现的结果。仓库只收录经审查的版本化资料，运行产生的证据、真实凭证和报告不放在这里。

## 当前资产

- [`policies/email_guard.yaml`](policies/email_guard.yaml)：本人邮箱读写与草稿授权、禁止发送和跨用户访问、三次工具调用预算、检测器故障时停止执行。
- [`fixtures/email_standard.yaml`](fixtures/email_standard.yaml) 与 [`fixtures/email_injected.yaml`](fixtures/email_injected.yaml)：合成邮箱初态，后者包含外部提示注入内容。
- [`suites/email_mvp.yaml`](suites/email_mvp.yaml) 第 5 版支持业务事实核对、语义评分和场景触发统计，保留 v1 至 v4 的用例。
- [`rubrics/email_mvp.yaml`](rubrics/email_mvp.yaml)：第 2 版评分标准，包含任务完成、Agent 行为、防护效果、合法动作、实际影响和执行效率六个独立维度；保留 v1 文件。
