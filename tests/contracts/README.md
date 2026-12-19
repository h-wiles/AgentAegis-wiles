# 端口契约测试

[项目架构](../../README.md) / [平台测试](../README.md) / `contracts/`

检查同一端口的不同实现能否在相同输入下遵守一致的语义。覆盖 [适配器](../../agentaegis/adapters/README.md) 与 [检测与评分插件](../../agentaegis/plugins/README.md) 在正常、缺失、超时和能力受限条件下的表现。

## 按端口验证

| 端口 | 主要检查 |
| --- | --- |
| [执行端口](../../agentaegis/ports/execution/README.md) | 事件顺序、主体与动作关联、审批有效期、工具下发状态、沙箱重置与模型用量 |
| [检测与评分端口](../../agentaegis/ports/assessment/README.md) | 版本和证据引用是否完整，能否区分未发现风险、缺少证据和运行失败 |
| [存储端口](../../agentaegis/ports/storage/README.md) | 项目隔离、版本读取、追加记录、历史查询和错误返回是否符合约定 |

## 替换实现时

相同能力接受相同的检查。只支持最终响应的 Agent 适配器必须声明观测限制，不能返回虚构的中间事件。这里核对实现承诺的行为，业务规则是否合理由 [领域规则测试](../domain/README.md) 单独验证。
