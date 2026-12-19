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

## 验证

```bash
pytest
ruff check agentaegis tests
mypy agentaegis
npm --prefix web run build
```

当前自动化只覆盖工程骨架。业务用例实现后，应分别补充领域、应用、端口契约、接口和端到端测试。
