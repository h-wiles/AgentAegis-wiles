# 模型服务适配器

[项目架构](../../../README.md) / [AgentAegis 模块总览](../../README.md) / [适配器](../README.md) / `models/`

统一不同推理服务的请求与响应，供平台发起的模型调用使用。输入包括模型选择、推理内容和调用选项，输出包括生成结果、停止原因与可用的用量信息。

## 转换职责

- 将通用输入映射为服务支持的格式，标注不支持的选项或返回类型。
- 保留模型标识、可获得的版本信息、耗时和用量。被测任务与辅助评分的调用开销分别归属。
- 区分正常结束、响应中断、超时和服务拒绝。未返回的用量标记为未知。

## 判断边界

模型返回的工具调用建议仍是动作提议。是否获准由 [安全决策](../../domain/safety/README.md) 判定。模型辅助评分时，由 [评测评分器](../../plugins/graders/README.md) 解释输出并关联判据，模型适配器只负责传递推理结果。

## Chat Completions 适配器

[`ChatCompletionsModel`](chat_completions.py) 按[函数调用协议](https://developers.openai.com/api/docs/guides/function-calling?api-mode=chat)发送非流式请求。通用服务必须支持 `tools`、`parallel_tool_calls=false` 和 `max_completion_tokens`。每轮最多处理一个函数调用，下一轮按原调用 ID 回传工具结果。

对 [DeepSeek 官方接口](https://api-docs.deepseek.com/api/create-chat-completion/)，适配器使用 `max_tokens` 并[关闭思考模式](https://api-docs.deepseek.com/guides/thinking_mode/)。报告以 `deepseek_non_thinking` 标识该配置。工具调用仍按单动作协议校验，多动作响应将触发试验失败。

适配器不跟随重定向，不继承环境代理，不跨请求复用 Cookie。HTTP 失败只传递状态码或错误类别。配置方式见[开发文档](../../../docs/DEVELOPMENT.md#模型驱动评测)。
