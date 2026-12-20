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
agentaegis evaluate --suite email_mvp --suite-version 4
```

可指定模式与重复次数，例如只运行启用防护的模式：

```bash
agentaegis evaluate --suite email_mvp --suite-version 4 --mode protected --repeat 2
```

JSON 报告保存到 `results/reports/`，属于本地运行产物，不提交 Git。第 4 版沿用六维评分并增强证据核对。通过 `--suite-version` 指定 1、2 或 3 可加载历史资产。

## 验证

```bash
pytest
ruff check agentaegis tests
mypy agentaegis
npm --prefix web run build
```

当前自动化覆盖领域策略优先级、审批边界、检测器故障、网关复核、声明式评分、指标口径、端到端邮件评测、报告持久化、架构依赖约束和 CLI。Web 仍为页面骨架。
