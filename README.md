# Team Memory Hub (TMH)

AI 上下文记忆管理与分发系统 | AI Context Memory Management & Distribution System

---

## 简介 | Introduction

**Team Memory Hub** 是一个为 AI 辅助开发团队设计的记忆管理系统。它帮助团队积累、组织和检索项目经验、架构决策、编码规范等知识，使 AI 助手能够基于团队积累的上下文提供更精准的帮助。

**Team Memory Hub** is a memory management system designed for AI-assisted development teams. It helps teams accumulate, organize, and retrieve project experiences, architectural decisions, coding standards, and other knowledge, enabling AI assistants to provide more accurate help based on accumulated team context.

---

## 核心功能 | Key Features

### 记忆管理 | Memory Management
- 三层作用域：私有 / 项目 / 团队
- 质量生命周期：社区 -> 验证 -> 置顶 / 过时 -> 归档
- 版本历史追踪
- Markdown 文件 + SQLite 索引的双重存储

### 搜索引擎 | Search Engine
- 混合搜索：语义向量 + 关键词 FTS5
- 可配置权重的得分融合
- 多维度过滤（作用域、分类、标签、项目）

### 记忆整合 | Memory Consolidation
- 自动检测重复和相似记忆
- LLM 辅助合并建议生成
- 人工审核 + 一键合并流程

### 自动维护 | Auto Curation
- 重复检测（相似度 > 0.92）
- 过时检测（180天未访问）+ 自动归档
- 质量分数刷新
- 文件完整性校验（SHA256）
- 孤立文件清理

### Web Dashboard
- 系统概览面板
- 记忆浏览器（HTMX 动态过滤）
- 合并建议审核
- 搜索调试工具

### SSE 实时事件 | Real-time Events
- 基于 Server-Sent Events 的实时推送
- 按团队 / 事件类型过滤
- 内存事件总线（publish/subscribe）

### RBAC 权限 | Role-Based Access Control
- 四级角色层次：管理员 > 维护者 > 成员 > 观察者
- 私有记忆隔离
- JWT + API Key 双重认证

---

## Three-Scope Design | 三层作用域设计
- **Private**: Personal memories visible only to the owner
- **Project**: Shared within a project team
- **Team**: Organization-wide knowledge base

## Quality Lifecycle | 质量生命周期
```
community -> verified -> pinned
                \-> stale -> archived
```

---

## 技术栈 | Tech Stack

| 组件 Component | 技术 Technology |
|---|---|
| Backend | Python 3.11+, FastAPI, Uvicorn |
| Database | SQLite (WAL mode) + aiosqlite |
| Search | FTS5 + Semantic Embeddings |
| Auth | JWT + API Keys (bcrypt) |
| Dashboard | Jinja2 + HTMX + Pico CSS |
| Embedding | OpenAI / Gemini / Ollama |
| LLM | Claude / Gemini / Rules Engine |

---

## 快速开始 | Quick Start

### 安装 | Installation

```bash
# Clone and install
git clone <repo-url>
cd team-memory-hub
pip install -e ".[dev]"

# Initialize data directories
python data/init.py

# Run the server
uvicorn team_memory_hub.server.app:create_app --factory --reload
```

### Docker 部署 | Docker Deployment

```bash
# Start with Docker Compose
docker-compose up -d

# The server will be available at http://localhost:8000
# API docs at http://localhost:8000/docs
# Dashboard at http://localhost:8000/dashboard/
```

### 配置 | Configuration

创建 `tmh.toml` 文件或使用环境变量：

Create a `tmh.toml` file or use environment variables:

```toml
[server]
host = "0.0.0.0"
port = 8000
data_dir = "./data"

[auth]
jwt_secret = "your-secret-key"

[database]
path = "./data/team_memory.db"

[embedding]
provider = "openai_compatible"
model = "nomic-embed-text"
base_url = "http://localhost:11434"
```

环境变量覆盖 | Environment variable overrides:
- `TMH_SERVER_HOST`, `TMH_SERVER_PORT`
- `TMH_JWT_SECRET`
- `TMH_DATABASE_PATH`
- `TMH_EMBEDDING_PROVIDER`, `TMH_EMBEDDING_MODEL`, `TMH_EMBEDDING_BASE_URL`
- `TMH_LOG_LEVEL`

---

## API 文档 | API Documentation

启动服务器后访问：

After starting the server, visit:

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **OpenAPI JSON**: http://localhost:8000/openapi.json

### 主要端点 | Key Endpoints

| 端点 Endpoint | 说明 Description |
|---|---|
| `POST /api/auth/token` | 登录获取 JWT |
| `POST /api/auth/register` | 注册新用户 |
| `GET/POST /api/memories` | 记忆 CRUD |
| `GET /api/search` | 混合搜索 |
| `GET /api/context/agent` | AI 上下文组装 |
| `GET /api/consolidation/suggestions` | 合并建议 |
| `GET /api/events/stream` | SSE 事件流 |
| `GET /dashboard/` | Web 仪表板 |

---

## 项目结构 | Project Structure

```
src/team_memory_hub/
  config.py              # Configuration loading
  core/
    memory_store.py      # Memory CRUD with consistency
    memory_file_store.py # Markdown file management
    memory_consolidator.py # Merge detection & execution
    curation.py          # Auto maintenance tasks
    audit.py             # Audit logging
    rbac.py              # Role-based access control
    write_queue.py       # Async write batching
  server/
    app.py               # FastAPI application factory
    dependencies.py      # Auth & DI dependencies
    event_bus.py         # SSE event bus
    routes/              # API route modules
  providers/
    embedding/           # Embedding providers
    llm/                 # LLM providers (Claude, Gemini, Rules)
  dashboard/
    templates/           # Jinja2 HTML templates
  storage/
    database.py          # Async SQLite manager
    models.py            # Pydantic data models
    migrations/          # Schema migrations
```

---

## 测试 | Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=team_memory_hub

# Run specific test module
pytest tests/test_consolidation.py
pytest tests/test_sse.py
pytest tests/test_curation.py
pytest tests/test_e2e.py
```

---

## 许可证 | License

MIT
