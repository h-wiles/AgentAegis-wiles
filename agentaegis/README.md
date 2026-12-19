# AgentAegis 模块总览

[项目架构](../README.md) / `agentaegis/`

平台按职责划分为下列模块。在线防护与离线评测使用相同的动作定义和证据格式，分别处理实时执行和事后判分。

| 目录 | 模块 | 负责的工作 |
| --- | --- | --- |
| [`interfaces/`](interfaces/README.md) | 接入层 | 接收 SDK、API 和命令行请求，调用应用用例 |
| [`application/`](application/README.md) | 应用层 | 协调在线防护、离线试验、复核和报告生成 |
| [`domain/`](domain/README.md) | 领域层 | 定义动作、安全、评分和审计规则 |
| [`ports/`](ports/README.md) | 端口层 | 约定外部能力的输入、输出和失败语义 |
| [`adapters/`](adapters/README.md) | 适配器 | 把外部协议和服务转换为平台端口约定的形式 |
| [`plugins/`](plugins/README.md) | 检测与评分插件 | 扩展风险识别算法和评分方法 |
| [`bootstrap/`](bootstrap/README.md) | 启动与装配 | 加载配置、绑定端口、注册插件 |

## 两条主要路径

**在线检查**从 [Agent 嵌入式 SDK](interfaces/sdk/README.md) 或 [服务 API](interfaces/api/README.md) 进入 [在线防护编排](application/protection/README.md)。应用层收集风险发现，请安全领域给出决定，再经执行端口取得回执。判定依据和回执按同一个动作标识关联。

**隔离评测**从 [试验编排](application/experiments/README.md) 开始，使用模拟工具运行同一任务。评分器依据独立预期核对轨迹与终态，[报告与版本对比](application/reporting/README.md) 汇总结果。复核历史样本时可直接读取证据，跳过工具执行。

## 依赖约束

接入层调用应用层。应用层依赖领域对象和端口，适配器与插件实现端口。具体实现由启动模块装配，领域规则无需引用任何外部服务。
