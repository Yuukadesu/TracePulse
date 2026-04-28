# TracePulse

按 `DEV_DOC.md` 实现的合规 AI 技术资讯订阅助手（MVP）。

## 核心约束（MVP）
- 严格遵守 `robots.txt`
- **link-only**：不保存正文全文、不输出原文引用/逐句翻译/大段复述
- 输出为结构化 JSON，并附来源链接

## 安装

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 关于导入路径（src layout）

本项目采用 `src/` 目录结构（代码在 `src/tracepulse/`）。直接运行 `tests/*.py` 或 `scripts/*.py` 时，需要确保解释器能找到 `src`：

- 命令行：在命令前加 `PYTHONPATH=src`
- PyCharm：把 `src` 标记为 **Sources Root**（推荐），或在 Run Configuration 里设置环境变量 `PYTHONPATH=src`

## 运行（APScheduler 常驻）

```bash
cp .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY / JWT_SECRET / SMTP 等
PYTHONPATH=src python -m tracepulse.scheduler.runner
```

## 开发脚本（手动/造数据）

```bash
# 手动跑一次增量抓取+推送（不会常驻）
PYTHONPATH=src .venv/bin/python scripts/run_once_manual.py

# 插入一条“增量更新”测试数据（Kimi K3.0 测试稿）
PYTHONPATH=src .venv/bin/python scripts/insert_fake_incremental_item.py --no-translate

# 插入 3 条“回填/补齐”测试数据（Kimi K4/5/6 测试稿）
PYTHONPATH=src .venv/bin/python scripts/insert_fake_kimi_backfill_items.py --no-translate
```

## 运行后端 API（FastAPI）

```bash
# 需要在 .env 配置 JWT_SECRET
PYTHONPATH=src python -m uvicorn tracepulse.api.main:app --reload --port 8000
```

也可以用一键启动脚本（会自动把 `src/` 加入 `sys.path`）：

```bash
.venv/bin/python scripts/start_backend.py --reload --port 8000
```

仅启动 API，不运行内置 scheduler（禁用定时抓取/推送）：

```bash
.venv/bin/python scripts/start_backend.py --reload --port 8000 --no-scheduler
```

## 运行前端（React）

```bash
cd ui
npm install
# 可选：配置 API 地址（默认同源）
echo 'VITE_API_BASE=http://localhost:8000' > .env.local
npm run dev
```

## 配置
- 站点配置：`src/tracepulse/config/sources.yaml`
- 用户订阅：`src/tracepulse/config/users.json`
- 环境变量：在项目根目录创建 `.env`（参考 `.env.example`）

## 输出
- 默认输出目录：`out/updates/`（按 `user_id` 分文件）
- SQLite：`data/tracepulse.sqlite3`

