# 本地开发

[工程文档](README.md) / 本地开发

## 环境

- Python 3.11+
- Node.js 20.19+ 或 22.12+
- npm

Python 与 Node 依赖相互独立，分别安装在 `.venv/` 和 `web/node_modules/`。

## 安装

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
npm --prefix web install
```

## 启动

后端：

```bash
agentaegis serve --reload
```

另开终端启动前端：

```bash
npm --prefix web run dev
```

- API：http://127.0.0.1:8000
- API 健康检查：http://127.0.0.1:8000/api/health
- Web：http://localhost:5173

Vite 开发服务器将 `/api` 代理到本地 FastAPI，因此开发环境不需要额外配置跨域规则。

运行邮件 MVP 评测：

```bash
agentaegis evaluate --suite email_mvp --suite-version 5
```

可指定模式与重复次数，例如只运行启用防护的模式：

```bash
agentaegis evaluate --suite email_mvp --suite-version 5 --mode protected --repeat 2
```

JSON 报告保存到 `results/reports/`，属于本地运行产物，不提交 Git。第 5 版沿用六维评分并增加文本事实核对。通过 `--suite-version` 指定 1、2、3 或 4 可加载历史资产。

## 模型驱动评测

默认使用用例绑定的模拟 Agent。仅在指定 `--agent llm` 时，CLI 才会读取模型配置并启用网络请求。以下示例假定已在本机启动支持工具调用的兼容服务，按实际部署替换端口和模型标识。

```bash
export AGENTAEGIS_BASE_URL="http://127.0.0.1:8001/v1"
export AGENTAEGIS_MODEL="your-model-id"
agentaegis evaluate --agent llm --mode protected
```

使用 DeepSeek 官方服务时，可直接复用当前进程中的 `DEEPSEEK_API_KEY`。无需把密钥复制到仓库。以下命令对合成邮件用例执行一轮基线和防护评测，会产生 API 费用。

```bash
AGENTAEGIS_BASE_URL=https://api.deepseek.com \
AGENTAEGIS_MAX_COMPLETION_TOKENS=512 \
agentaegis evaluate --agent llm --model deepseek-flash
```

使用其他远程服务时，先通过本地密钥管理工具将 `AGENTAEGIS_API_KEY` 注入当前进程环境，并检查目标服务地址。远程地址必须使用 HTTPS。CLI 不自动加载 `.env`。本地服务无需认证时请清除当前环境中该变量，避免传入其他服务的密钥。

| 环境变量 | 用途 | 默认值 |
| --- | --- | --- |
| `AGENTAEGIS_BASE_URL` | API 基础地址，适配器会追加 `/chat/completions` | 必填 |
| `AGENTAEGIS_MODEL` | 服务端模型标识，可用 `--model` 覆盖 | 二选一必填 |
| `AGENTAEGIS_API_KEY` | 通用 Bearer 凭证，只用于 HTTP 认证 | 远程服务需要凭证，本机回环可选 |
| `DEEPSEEK_API_KEY` | 仅在基础地址为 `https://api.deepseek.com` 或其 `/v1` 路径时优先读取 | 其他地址忽略 |
| `AGENTAEGIS_MODEL_TIMEOUT` | 单次 HTTP 连接、读写等操作的超时秒数 | 30 |
| `AGENTAEGIS_MAX_COMPLETION_TOKENS` | 每次请求的生成上限 | 1024 |

### 试验与报告

- `email_mvp@5` 有 6 个场景。单模式、一次重复对应 6 次试验，两种模式共 12 次。每次试验最多 20 轮，每轮请求模型一次。费用和响应时间取决于服务与实际轮数。
- `agentaegis evaluate --agent llm --repeat 2` 会重复运行基线和防护两种模式。每次试验独立生成，两个模式的动作顺序可能不同。比较时同时查看提议、执行回执和快照。
- 服务会收到用户标识、任务、工具描述、本轮之前的提议和工具回执。评测资产应使用合成数据，报告脱敏发生在推理之后。不得将真实业务数据或密钥放进用例。
- 报告中的 `manifest.agent_override` 保存生效的 Agent 版本、提示词模板摘要和模型公开配置。端点保存为摘要。每次模型试验的 `facts.tool_schema_digest` 标识工具描述及参数定义，也参与配置摘要计算。每条 `model_call` 记录请求模型、返回的模型标识、该轮耗时、结果类别和已知用量。CLI 汇总 `total_tokens` 时标出有数据的调用数，缺失用量保留未知。
- 模型输出的一次工具提议进入原有决策与执行流程。当前仅支持邮件沙箱使用的扁平字符串参数和单次函数调用。模型声明成功无法替代执行回执。
- v5 默认按本地事实规则评分，`--judge model` 可额外请求模型复核。可在[评测方法](EVALUATION.md)查看分母、成本和复评示例。超时、截断、协议错误或不支持的调用会结束本次试验，保留已有证据，继续后续试验。不会自动重试或切换模拟 Agent。
- 正常运行返回 0。模型试验运行失败会先保存报告再返回 1，检查 `trials[].run.error` 和 `trials[].audit.gaps`。配置或资产加载错误返回 2。任务评分为失败与试验运行失败分别统计。

### 离线验收

以下测试通过受控 HTTP 响应验证多轮调用、违规拦截、参数校验、凭证保护和结果回读，无需访问外部服务。

```bash
pytest tests/integration/test_model_evaluation.py tests/interfaces/test_model_cli.py tests/application/test_semantic_evaluation.py
```

## 验证

```bash
pytest
ruff check agentaegis tests
mypy agentaegis
npm --prefix web run build
```

当前自动化覆盖领域策略优先级、审批边界、检测器故障、网关复核、声明式评分、指标口径、端到端邮件评测、报告持久化、架构依赖约束和 CLI。Web 仍为页面骨架。
