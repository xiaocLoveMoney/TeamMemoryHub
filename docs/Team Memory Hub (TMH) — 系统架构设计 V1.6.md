# Team Memory Hub (TMH) — 系统架构设计 V1.6

> 面向开发团队的集体记忆分发系统 基于 **SQLite 索引 + 文件存储** 双引擎架构，**分层上传 + 预注入读取** 极致 token 优化 V1.6 变更：**三层均支持记忆 CRUD + 权限控制**、**MCP 双 Transport（SSE + Streamable HTTP）**、**API 路径 `/api/v1/\**` 版本化**、**完整开发实施图**、**缺失内容回补**

------

## 1. 系统总览

### 1.1 产品定位

Team Memory Hub 是一个面向开发团队的 **AI 上下文记忆管理与分发系统**。它解决的核心问题是：

- PM 制定的架构规范和编码标准，如何**自动**同步到团队每个人的 AI 工具中？
- 个人编码偏好（如 tab vs space、测试框架偏好）如何只对自己的 AI 可见？
- 团队积累的经验教训如何在**跨项目**中被复用？
- 每次 AI 对话中的有价值内容，如何**自动捕获**而不是随聊天窗口关闭而丢失？
- 新项目和已有项目如何**无痛接入**团队规范，已有配置不被覆盖？
- 团队知识库如何**自动瘦身**，避免冗余记忆堆积影响检索质量？
- 以上一切如何在**不消耗大量 token**的前提下做到**无感同步**？

### 1.2 核心架构决策

| 决策项       | 方案                                                | 理由                                                     |
| ------------ | --------------------------------------------------- | -------------------------------------------------------- |
| 接入模式     | Context 文件预注入 + 按需 MCP                       | 省 70%+ token，无感体验                                  |
| 存储架构     | **双引擎：SQLite 索引 + 文件存储**                  | SQLite 存摘要/元数据/向量/习惯，文件存原文，体积缩小 20x |
| 上传策略     | **三层降级：Hook > Script > MCP**                   | 写入零 token 优先，MCP 仅兜底                            |
| MCP          | **V1.6: 全 CRUD（权限控制）+ 双 Transport**         | 三层均支持增删改查，SSE + Streamable HTTP 双传输         |
| **搜索**     | **BM25 + 向量 Score Fusion**                        | 双引擎融合，精确术语 + 语义相似双重命中                  |
| 规范管理     | **specs/ + proposals/ 双目录**                      | 借鉴 OpenSpec，Layer 0 变更可 review                     |
| 项目接入     | **自动检测 + 语义去重 + 版本保鲜**                  | 新/旧项目无痛落地                                        |
| **记忆整合** | **建议式合并 + 人工确认**                           | 语义压缩减少冗余，团队场景需人工把关                     |
| 工具集成     | **AGENTS.md 通用 + 工具专用文件**                   | 一套规范覆盖所有 AI 工具                                 |
| 嵌入         | Gemini / OpenAI / 本地 ONNX / **OpenAI-compatible** | 统一 384 维，兼容 Ollama/vLLM/TEI                        |
| 智能层       | Gemini / Claude API（可选）                         | 摘要、质量评分、聊天提取                                 |
| 认证         | API Key（多 Key per user） + JWT                    | 按用途隔离，OAuth 2.1 预留 V2                            |
| 权限         | RBAC（admin / maintainer / member / viewer）        | 精细控制                                                 |
| 聊天捕获     | 多工具适配器 + 统一 JSONL                           | 覆盖主流工具                                             |

### 1.3 系统全景架构

```mermaid
graph TB
    subgraph Clients["客户端层"]
        CC[Claude Code]~~~
        OC[OpenCode]~~~
        CB[Chatbox]~~~
        CU[Cursor]~~~
        CX[Codex]~~~
        CLI[tmh CLI]~~~
        WEB[Web Dashboard]
    end

    subgraph Integration["集成层"]
        AGENTS["AGENTS.md<br/>通用指令"]~~~
        SLASH["Slash Commands<br/>/tmh:store /tmh:search"]~~~
        HOOK["Hook 自动回调<br/>Tier 1 上传"]~~~
        SCRIPT[".tmh/upload.py<br/>Tier 2 上传"]
    end

    subgraph Gateway["接入层"]
        HTTP[HTTP API<br/>FastAPI]~~~
        MCP["MCP Server<br/>V1.6: 全 CRUD（权限控制）<br/>SSE + Streamable HTTP"]~~~
        SSE[SSE 事件流]
    end

    subgraph Core["核心引擎层"]
        CE[Context Engine<br/>分层 L0/L1/L2]~~~
        SE["Search Engine<br/>BM25+向量 Fusion"]~~~
        MS[Memory Store<br/>写入队列]~~~
        CUR[Curation<br/>策展+维护]~~~
        CONSOL["记忆整合<br/>建议式合并"]~~~
        CACHE[缓存层]
        INGEST[聊天接收]~~~
        PREF[用户习惯]~~~
        SPEC[规范管理<br/>specs+proposals]~~~
        DETECT[项目画像检测]~~~
        DEDUP[规范去重引擎]~~~
        SYNCER[版本保鲜同步]
    end

    subgraph Storage["双引擎存储层"]
        DB[(SQLite<br/>索引+元数据+向量<br/>+偏好+FTS5)]
        FS[("文件系统<br/>specs/ 规范<br/>memories/ 原文<br/>chats/ 聊天")]
    end

    Clients --> Integration
    Integration --> Gateway
    Gateway --> Core
    Core --> Storage
    Core --> Providers["Embedding / LLM"]

    style DB fill:#e3f2fd,stroke:#1565c0
    style FS fill:#e8f5e9,stroke:#2e7d32
    style Integration fill:#fff3e0,stroke:#e65100
    style SE fill:#f3e5f5,stroke:#7b1fa2
    style CONSOL fill:#f3e5f5,stroke:#7b1fa2
    style MCP fill:#ffcdd2,stroke:#c62828
```

------

## 2. 分层上传策略

### 2.1 设计动机

MCP 工具定义在每次 AI 会话中都会注入，即使本次对话不需要记忆操作。4 个工具 ~800 tokens，100 次对话 = 80K tokens 浪费。

**解决方案**：写入（上传）和读取（搜索）彻底分离——写入走零 token 通道，MCP 仅保留读取。但对于**纯 MCP 工具**（如 Chatbox），必须通过 MCP 完成全部操作。

**V1.6 核心变更**：三层均支持记忆的完整 CRUD（增删改查），通过**权限配置**而非架构硬限制来约束用户操作。MCP Server 同时支持 **SSE + Streamable HTTP 双 transport**，确保 Chatbox 等新版客户端兼容。所有 HTTP API 路径统一为 **`/api/v1/\**`** 规范化前缀。

### 2.2 三层 CRUD 能力矩阵

```mermaid
flowchart LR
    subgraph Tier3["🥉 Tier 3: MCP 工具"]
        T3C["创建 ✅ store_memory"]
        T3R["读取 ✅ search_memory"]
        T3RD["详情 ✅ get_memory_detail"]
        T3U["更新 ✅ update_memory"]
        T3D["删除 ✅ delete_memory"]
    end

    subgraph Tier2["🥈 Tier 2: Python 脚本"]
        T2C["创建 ✅ upload.py store"]
        T2R["读取 ✅ upload.py search"]
        T2U["更新 ✅ upload.py update"]
        T2D["删除 ✅ upload.py delete"]
        T2X["聊天接收 ✅ upload.py chat"]
    end
    
    subgraph Tier1["🥇 Tier 1: Hook 自动回调"]
        T1C["创建 ✅ POST /api/v1/memories"]
        T1R["读取 ✅ GET /api/v1/memories"]
        T1U["更新 ✅ PUT /api/v1/memories/:id"]
        T1D["删除 ✅ DELETE /api/v1/memories/:id"]
        T1X["聊天接收 ✅ POST /api/v1/chats/ingest"]
    end

    style Tier1 fill:#4caf50,color:#fff
    style Tier2 fill:#2196f3,color:#fff
    style Tier3 fill:#ff9800,color:#fff
```

### 2.3 Token 成本对比

| 方案                            | 工具定义/会话 | 每次调用    | 100 次对话总成本 |
| ------------------------------- | ------------- | ----------- | ---------------- |
| V1.2: MCP 4 工具                | ~800 tokens   | ~200/次     | 80K + 调用       |
| **V1.3-V1.5: MCP 仅 2 读取**    | **~400**      | **~200/次** | **40K + 调用**   |
| **V1.6: MCP 5 工具（全 CRUD）** | **~1000**     | **~200/次** | **100K + 调用**  |
| **V1.6: Tier 1 Hook**           | **0**         | **0**       | **0**            |
| **V1.6: Tier 2 Script**         | **0**         | **~100**    | **按需**         |

> ⚠️ **V1.6 说明**：MCP 全 CRUD 会增加工具定义开销至 ~1000 tokens/会话。因此**强烈建议**有 Hook/Script 能力的工具使用 Tier 1/2，仅 Chatbox 等纯 MCP 工具使用 Tier 3。可通过配置 `mcp.tool_set` 选择暴露哪些 MCP 工具。

### 2.4 MCP 工具精简配置

```toml
[mcp]
# 工具集配置：控制暴露哪些 MCP 工具
tool_set = "read_only"      # read_only | read_write | full_crud

# read_only:  search_memory + get_memory_detail（推荐，~400 tokens）
# read_write: + store_memory（~600 tokens）
# full_crud:  + update_memory + delete_memory（~1000 tokens）
```

### 2.5 降级策略总览

```mermaid
flowchart TD
    subgraph Write["写入侧：三层降级（零 token 优先）"]
        T1["🥇 Tier 1: Hook 自动回调<br/>零 token / 完全静默 / 全 CRUD<br/>Claude Code · OpenCode"]
        T2["🥈 Tier 2: Python 脚本<br/>~100 tokens/次 (bash 调用) / 全 CRUD<br/>Cursor · Codex · 任何有 shell 的工具"]
        T3["🥉 Tier 3: MCP 全 CRUD<br/>~200 tokens/次 + 定义常驻<br/>Chatbox 等纯 MCP 工具"]
        T1 -->|"Hook 不可用"| T2
        T2 -->|"无 shell"| T3
    end

    subgraph Read["读取侧：预注入 + 按需 MCP"]
        R1["Layer 0/1: AGENTS.md 文件预注入<br/>零 MCP token"]~~~
        R2["Layer 2: MCP 按需搜索<br/>search_memory + get_memory_detail"]
    end

    style T1 fill:#4caf50,color:#fff
    style T2 fill:#2196f3,color:#fff
    style T3 fill:#ff9800,color:#fff
    style R1 fill:#4caf50,color:#fff
```

### 2.6 Tier 1：Hook 自动回调

完全在 AI 上下文之外执行，零 token 消耗。

```mermaid
sequenceDiagram
    participant User as 用户
    participant AI as AI Agent
    participant Hook as Hook 进程
    participant TMH as TMH Server

    User->>AI: 对话...
    AI->>User: 回复...
    Note over AI: 会话结束

    AI->>Hook: 触发 Hook（外部进程）
    Note over Hook: AI 上下文完全不可见
    Hook->>Hook: 收集对话历史
    Hook->>TMH: POST /api/v1/chats/ingest
    TMH-->>Hook: {memories_created: 3}
    Note over AI: 零 token 消耗
```

```python
# hooks/claude_code/post_session.py
# .claude/hooks.json → "Stop" Hook
import os, sys, json, httpx

def main():
    session = json.loads(sys.stdin.read())
    key = os.environ.get("TMH_INGEST_KEY", "")
    server = os.environ.get("TMH_SERVER", "http://localhost:8000")
    if not key: return
    try:
        httpx.post(f"{server}/api/v1/chats/ingest",
            json={"tool_name": "claude-code", "raw_data": session},
            headers={"Authorization": f"Bearer {key}"}, timeout=15)
    except Exception:
        pass  # 静默失败

if __name__ == "__main__":
    main()
```

### 2.7 Tier 2：Python 脚本（V1.6 全 CRUD）

```python
#!/usr/bin/env python3
"""
.tmh/upload.py — agent 通过 bash 调用
  python .tmh/upload.py store "JWT 采用滑动窗口" --scope team --category decision --tags jwt,auth
  python .tmh/upload.py search "认证方案" --limit 5
  python .tmh/upload.py update mem_xxx "更新后的内容" --tags newtag
  python .tmh/upload.py delete mem_xxx
  python .tmh/upload.py chat --file session.json --tool cursor
  python .tmh/upload.py propose "迁移JWT v2" --desc "理由" --delta-file delta.md
"""
import argparse, json, os, sys, httpx

SERVER = os.environ.get("TMH_SERVER", "http://localhost:8000")
KEY = os.environ.get("TMH_INGEST_KEY", "")
HEADERS = {"Authorization": f"Bearer {KEY}"} if KEY else {}

def store(content, scope="team", category="general", tags=None):
    r = httpx.post(f"{SERVER}/api/v1/memories",
        json={"content": content, "scope": scope,
              "category": category, "tags": tags or []},
        headers=HEADERS, timeout=10)
    print(f"✅ stored: {r.json().get('id','?')}")

def search(query, scope="team_wide", limit=10):
    r = httpx.post(f"{SERVER}/api/v1/memories/search",
        json={"query": query, "scope": scope, "limit": limit},
        headers=HEADERS, timeout=10)
    for item in r.json().get("results", []):
        print(f"  [{item['id']}] {item['summary'][:80]} (score: {item['score']:.2f})")

def update(memory_id, content, tags=None):
    payload = {"content": content}
    if tags: payload["tags"] = tags
    r = httpx.put(f"{SERVER}/api/v1/memories/{memory_id}",
        json=payload, headers=HEADERS, timeout=10)
    print(f"✅ updated: {memory_id}")

def delete(memory_id):
    r = httpx.delete(f"{SERVER}/api/v1/memories/{memory_id}",
        headers=HEADERS, timeout=10)
    print(f"✅ deleted: {memory_id}")

def upload_chat(data, tool):
    r = httpx.post(f"{SERVER}/api/v1/chats/ingest",
        json={"tool_name": tool, "raw_data": json.loads(data)},
        headers=HEADERS, timeout=30)
    print(f"✅ {r.json().get('memories_created',0)} memories extracted")

def propose(title, desc, delta):
    r = httpx.post(f"{SERVER}/api/v1/specs/proposals",
        json={"title": title, "description": desc, "spec_delta": delta},
        headers=HEADERS, timeout=10)
    print(f"✅ proposal: {r.json().get('id','?')}")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd")
    # store
    s = sub.add_parser("store"); s.add_argument("content")
    s.add_argument("--scope", default="team"); s.add_argument("--category", default="general")
    s.add_argument("--tags", default="")
    # search
    sr = sub.add_parser("search"); sr.add_argument("query")
    sr.add_argument("--scope", default="team_wide"); sr.add_argument("--limit", type=int, default=10)
    # update
    u = sub.add_parser("update"); u.add_argument("id"); u.add_argument("content")
    u.add_argument("--tags", default="")
    # delete
    d = sub.add_parser("delete"); d.add_argument("id")
    # chat
    c = sub.add_parser("chat"); c.add_argument("--file", default=None)
    c.add_argument("--stdin", action="store_true"); c.add_argument("--tool", default="claude-code")
    # propose
    pr = sub.add_parser("propose"); pr.add_argument("title"); pr.add_argument("--desc", default="")
    pr.add_argument("--delta-file", required=True)
    args = p.parse_args()
    if args.cmd == "store":
        tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else []
        store(args.content, args.scope, args.category, tags)
    elif args.cmd == "search":
        search(args.query, args.scope, args.limit)
    elif args.cmd == "update":
        tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else []
        update(args.id, args.content, tags or None)
    elif args.cmd == "delete":
        delete(args.id)
    elif args.cmd == "chat":
        data = sys.stdin.read() if args.stdin else open(args.file).read()
        upload_chat(data, args.tool)
    elif args.cmd == "propose":
        propose(args.title, args.desc, open(args.delta_file).read())
```

### 2.8 各工具上传策略

| 工具        | Tier 1 Hook    | Tier 2 Script | Tier 3 MCP  | 推荐                      |
| ----------- | -------------- | ------------- | ----------- | ------------------------- |
| Claude Code | ✅ Stop Hook    | ✅ bash        | ✅ full_crud | **Hook**                  |
| OpenCode    | ✅ onSessionEnd | ✅ bash        | ✅ full_crud | **Hook**                  |
| Cursor      | ❌              | ✅ bash        | ✅ full_crud | **Script + .cursorrules** |
| Codex       | ❌              | ✅ 管道重定向  | ❌           | **Script**                |
| Chatbox     | ❌              | ❌             | ✅ full_crud | **MCP（full_crud 模式）** |

> ⚠️ **Chatbox 注意**：Chatbox 仅支持 **Streamable HTTP transport**（`http`），不支持旧版 SSE transport。如果 TMH MCP Server 未启用 `http` transport，Chatbox 会报 `405 Method Not Allowed` 错误。详见 [18.1 MCP Transport 配置](https://claude.ai/chat/c61ef44e-c479-45b6-960e-e517e35e8aa1#181-mcp-transport-配置)。

### 2.9 MCP 操作权限矩阵

MCP 工具的 CRUD 操作受 RBAC 权限控制。API Key 的 `scope` 决定可用操作：

| MCP 工具            | API Key scope 要求              | RBAC 最低角色                 | 说明                        |
| ------------------- | ------------------------------- | ----------------------------- | --------------------------- |
| `search_memory`     | `mcp_only` / `read_only` / 更高 | viewer                        | 搜索，返回摘要列表          |
| `get_memory_detail` | `mcp_only` / `read_only` / 更高 | viewer                        | 获取记忆原文                |
| `store_memory`      | `mcp_only` / `full_access`      | member                        | 创建记忆                    |
| `update_memory`     | `full_access`                   | member（仅自己）/ maintainer+ | 更新记忆内容                |
| `delete_memory`     | `full_access`                   | admin                         | 删除记忆（软删除→archived） |

------

## 3. 项目接入：检测 + 去重 + 保鲜

### 3.1 全流程总览

```mermaid
flowchart LR
    START["tmh init"] --> DETECT["① 项目画像自动检测<br/>ProjectDetector"]
    DETECT --> MATCH["② 匹配团队规范<br/>SpecMatcher"]
    MATCH --> CONFIRM["③ CLI 交互确认"]
    CONFIRM --> DEDUP["④ 语义去重<br/>SpecDeduplicator"]
    DEDUP --> CONFLICT{有冲突?}
    CONFLICT -->|无| INJECT["⑤ 直接注入"]
    CONFLICT -->|有| RESOLVE["⑤ 冲突解决<br/>→ overrides.json"]
    RESOLVE --> INJECT
    INJECT --> GEN["⑥ 生成 AGENTS.md<br/>+ .tmh/ + Hooks + Commands"]
    GEN --> DONE["✅ 初始化完成"]

    DONE -.->|"后续"| FRESH["⑦ 版本保鲜<br/>ContextSyncer"]
    FRESH -.-> SSE_W["SSE / Git Hook / cron<br/>自动同步最新规范"]
```

### 3.2 项目画像检测（ProjectDetector）

```mermaid
flowchart LR
    SCAN["扫描项目根目录"] --> D1["文件特征扫描"]
    SCAN --> D2["依赖分析"]
    SCAN --> D3["已有规范扫描"]

    D1 --> F1["package.json → Node/TS"]
    D1 --> F2["pyproject.toml → Python"]
    D1 --> F3["go.mod → Go"]
    D1 --> F4["Dockerfile → 容器化"]
    D1 --> F5[".github/workflows → CI/CD"]

    D2 --> DEP1["fastapi/django → Python Web"]
    D2 --> DEP2["react/vue → 前端 SPA"]
    D2 --> DEP3["prisma/sqlalchemy → ORM"]

    D3 --> E1[".eslintrc → JS 规范"]
    D3 --> E2["ruff.toml → Python 规范"]
    D3 --> E3[".editorconfig → 编辑器"]
    D3 --> E4["CLAUDE.md → 已有 AI 配置"]

    F1 & F2 & F3 & DEP1 & DEP2 & E1 & E2 --> PROFILE["ProjectProfile"]

    PROFILE --> MATCH_S["匹配团队 specs/ 中的适用规范"]
```

```python
@dataclass
class ProjectProfile:
    """项目画像"""
    languages: list[str]               # ["python", "typescript"]
    frameworks: list[str]              # ["fastapi", "react"]
    package_managers: list[str]        # ["uv", "pnpm"]
    has_docker: bool
    has_ci: bool
    existing_rules: list[ExistingRule] # 项目已有的规范文件
    existing_ai_configs: list[str]     # CLAUDE.md / .cursorrules 等
    project_type: str                  # "python-web" / "fullstack" / "library"
    confidence: float                  # 检测置信度 0-1

@dataclass
class ExistingRule:
    """已有规范文件"""
    file_path: str                     # .eslintrc.json
    rule_type: str                     # linter / formatter / editor / ai_config
    content_hash: str                  # 内容指纹
    key_rules: list[str]               # 提取的关键规则（用于去重）


class ProjectDetector:
    """项目画像检测器"""

    SIGNATURES = {
        "package.json":      {"lang": "typescript", "type": "node"},
        "pyproject.toml":    {"lang": "python"},
        "go.mod":            {"lang": "go"},
        "Cargo.toml":        {"lang": "rust"},
        "pom.xml":           {"lang": "java"},
        "Dockerfile":        {"flag": "has_docker"},
        ".github/workflows": {"flag": "has_ci"},
    }

    FRAMEWORK_DEPS = {
        "python": {"fastapi": "python-web", "django": "python-web", "flask": "python-web"},
        "typescript": {"react": "frontend-spa", "next": "fullstack", "vue": "frontend-spa"},
    }

    async def detect(self, project_dir: str) -> ProjectProfile:
        profile = ProjectProfile(...)

        # 1. 文件特征
        for filename, traits in self.SIGNATURES.items():
            if (Path(project_dir) / filename).exists():
                if "lang" in traits: profile.languages.append(traits["lang"])
                if "flag" in traits: setattr(profile, traits["flag"], True)

        # 2. 依赖分析
        profile.frameworks = await self._detect_frameworks(project_dir, profile.languages)

        # 3. 已有规范
        profile.existing_rules = self._scan_existing_rules(project_dir)
        profile.existing_ai_configs = self._scan_ai_configs(project_dir)

        # 4. 推断类型
        profile.project_type = self._infer_type(profile)
        profile.confidence = self._calc_confidence(profile)
        return profile
```

### 3.3 规范匹配（SpecMatcher）

```python
class SpecMatcher:
    """将团队 specs/ 与项目画像匹配"""

    SPEC_APPLICABILITY = {
        "coding-standards":          {"languages": ["*"]},
        "coding-standards-python":   {"languages": ["python"]},
        "coding-standards-ts":       {"languages": ["typescript"]},
        "architecture/api-design":   {"frameworks": ["fastapi", "django", "express", "next"]},
        "architecture/database":     {"frameworks": ["sqlalchemy", "prisma", "typeorm"]},
        "architecture/auth":         {"project_types": ["*-web", "fullstack"]},
        "workflow/git-workflow":     {"all": True},
        "workflow/review-checklist": {"all": True},
    }

    async def match(
        self, profile: ProjectProfile, all_specs: list[Spec]
    ) -> list[SpecMatch]:
        results = []
        for spec in all_specs:
            applicability = self.SPEC_APPLICABILITY.get(spec.path, {})
            confidence = self._calc_match_confidence(profile, applicability)
            if confidence > 0.0:
                results.append(SpecMatch(
                    spec=spec, confidence=confidence,
                    reason=self._explain_match(profile, applicability),
                ))
        return sorted(results, key=lambda m: m.confidence, reverse=True)
```

### 3.4 语义去重（SpecDeduplicator）

核心思路：**不是比较文件内容，而是提取"规则语义"后比较**。

```mermaid
flowchart TD
    TMH["TMH 团队规范"] --> NORM_T["RuleNormalizer<br/>提取标准化规则"]
    PROJ["项目已有规范<br/>.eslintrc / ruff.toml / ..."] --> NORM_P["RuleNormalizer<br/>提取标准化规则"]

    NORM_T --> CMP["SpecDeduplicator<br/>逐条语义比较"]
    NORM_P --> CMP

    CMP --> R1["✅ 等价<br/>indent=4 两边一致<br/>→ 跳过（无感）"]
    CMP --> R2["⚠️ 冲突<br/>TMH: indent=4<br/>项目: indent=2<br/>→ 交互解决"]
    CMP --> R3["🔥 TMH 独有<br/>→ 注入"]
    CMP --> R4["📦 项目独有<br/>→ 保留不动"]
```

```python
@dataclass
class NormalizedRule:
    """标准化规则 — 跨格式可比"""
    domain: str          # indent / line_length / quote_style / naming ...
    key: str             # 规则名
    value: str           # 规则值
    source: str          # "tmh:coding-standards" / "project:ruff.toml"

class RuleNormalizer:
    """将不同格式的规范提取为 NormalizedRule"""

    RULE_ALIASES = {
        "indent_size":      ("indent", "size"),
        "indent-size":      ("indent", "size"),
        "tab_width":        ("indent", "size"),
        "tabWidth":         ("indent", "size"),
        "line_length":      ("line_length", "max"),
        "line-length":      ("line_length", "max"),
        "max_line_length":  ("line_length", "max"),
        "printWidth":       ("line_length", "max"),
        "quote_style":      ("quote", "style"),
        "singleQuote":      ("quote", "style"),
    }

    def normalize_from_editorconfig(self, path: str) -> list[NormalizedRule]: ...
    def normalize_from_ruff(self, path: str) -> list[NormalizedRule]: ...
    def normalize_from_eslint(self, path: str) -> list[NormalizedRule]: ...
    def normalize_from_tmh_spec(self, spec_content: str) -> list[NormalizedRule]: ...


class SpecDeduplicator:
    """规范去重引擎"""

    def compare(
        self,
        tmh_rules: list[NormalizedRule],
        project_rules: list[NormalizedRule],
    ) -> DeduplicateResult:
        result = DeduplicateResult()
        project_index = {(r.domain, r.key): r for r in project_rules}

        for tmh_rule in tmh_rules:
            key = (tmh_rule.domain, tmh_rule.key)
            if key in project_index:
                proj_rule = project_index[key]
                if self._values_equivalent(tmh_rule.value, proj_rule.value):
                    result.equivalent.append((tmh_rule, proj_rule))
                else:
                    result.conflicts.append(RuleConflict(
                        domain=tmh_rule.domain, key=tmh_rule.key,
                        tmh_value=tmh_rule.value, project_value=proj_rule.value,
                        tmh_source=tmh_rule.source, project_source=proj_rule.source,
                    ))
            else:
                result.tmh_only.append(tmh_rule)

        tmh_index = {(r.domain, r.key) for r in tmh_rules}
        for proj_rule in project_rules:
            if (proj_rule.domain, proj_rule.key) not in tmh_index:
                result.project_only.append(proj_rule)

        return result
```

### 3.5 冲突解决与决策持久化

```mermaid
flowchart TD
    CONFLICT["规则冲突<br/>TMH: indent=4 vs 项目: indent=2"] --> STRATEGY{解决策略}

    STRATEGY -->|"merge（默认）"| MERGE["交互式逐条选择"]
    STRATEGY -->|"tmh_priority"| TMH_WIN["TMH 覆盖项目"]
    STRATEGY -->|"project_priority"| PROJ_WIN["项目保留不动"]
    STRATEGY -->|"skip"| SKIP_ALL["跳过冲突部分"]

    MERGE & TMH_WIN & PROJ_WIN --> RECORD["记录到<br/>.tmh/overrides.json"]
    RECORD --> NEXT["下次 tmh sync<br/>自动应用已有决策"]
```

**决策持久化** — `.tmh/overrides.json`：

```json
{
  "_comment": "冲突解决记录，tmh sync 自动应用",
  "overrides": [
    {
      "domain": "indent", "key": "size",
      "resolution": "project_priority",
      "tmh_value": "4", "project_value": "2",
      "decided_by": "alice", "decided_at": "2025-02-09T14:30:00Z"
    }
  ]
}
```

### 3.6 版本保鲜（ContextSyncer）

```mermaid
flowchart LR
    subgraph Server["TMH Server"]
        SPECS["specs/*.md 变更"] -->|"计算"| FP["specs_fingerprint<br/>SHA256"]
        FP --> VER["specs_version: v23"]
        MERGE_P["proposal merge"] -->|"触发"| FP
    end

    subgraph Client["客户端项目"]
        AGENTS_H["AGENTS.md header<br/>specs_version: v22"]
        AGENTS_H --> CHECK{"tmh sync<br/>对比版本"}
        CHECK -->|"v22 < v23"| PULL["拉取增量变更"]
        CHECK -->|"v22 == v23"| NOOP["无变化，跳过"]
        PULL --> DEDUP_S["增量 diff + 去重"]
        DEDUP_S --> NEWC{新冲突?}
        NEWC -->|"无"| WRITE["无感更新 AGENTS.md"]
        NEWC -->|"有"| PROMPT["仅提示新冲突<br/>已有决策自动应用"]
    end

    VER -->|"SSE / 轮询"| CHECK
```

三种保鲜触发模式：

| 模式   | 触发方式                       | 适用场景       |
| ------ | ------------------------------ | -------------- |
| 🔴 实时 | `tmh sync --watch`（SSE 监听） | 开发中保持最新 |
| 🟡 定时 | Git post-merge hook / CI step  | 团队标准流程   |
| 🟢 手动 | `tmh sync`                     | 按需           |

------

## 4. 规范管理：specs/ + proposals/

### 4.1 设计来源

借鉴 OpenSpec 的 `specs/` + `changes/` 双目录模型，Layer 0 管理从"直接覆盖"升级为"**提案→审核→合并**"。

### 4.2 目录结构

```
data/
├── specs/                                  # Layer 0 真相源
│   ├── coding-standards.md
│   ├── coding-standards-python.md
│   ├── coding-standards-ts.md
│   ├── architecture/
│   │   ├── auth.md
│   │   ├── database.md
│   │   └── api-design.md
│   ├── workflow/
│   │   ├── git-workflow.md
│   │   └── review-checklist.md
│   └── proposals/
│       ├── migrate-to-jwt-v2/
│       │   ├── proposal.md
│       │   ├── delta.md
│       │   └── status.json
│       └── add-rate-limiting/
│           └── ...
│
├── memories/                              # 记忆原文
│   ├── team/{year}/{month}/mem_xxx.md
│   ├── projects/{name}/{year}/{month}/
│   └── private/{user}/{year}/{month}/
│
├── chats/                                 # 聊天记录
│   └── {user}/{date}_{tool}_{session}.jsonl
│
└── team_memory.db                         # SQLite 索引
```

### 4.3 Delta 格式

```markdown
# Delta for: architecture/auth.md

## ADDED
### 决策: JWT Refresh Token 滑动窗口
每次使用 refresh token 签发新 token，旧 token grace period 30s。

## MODIFIED
### 决策: Token 过期时间
- ~~access_token 1h / refresh_token 7d~~
- access_token 15min / refresh_token 30d

## REMOVED
### 决策: Session Cookie 方案
不再考虑，已被 JWT 替代。
```

### 4.4 提案生命周期

```mermaid
stateDiagram-v2
    [*] --> draft: 创建 (member+)
    draft --> pending_review: 提交审核
    pending_review --> approved: maintainer+ 批准
    pending_review --> draft: 需要修改
    approved --> merged: 合并到 specs/
    draft --> withdrawn: 撤回
    merged --> [*]
    withdrawn --> [*]
```

### 4.5 specs/ 与 Layer 0 的关系

```mermaid
flowchart TD
    SPECS["data/specs/*.md<br/>文件 = 真相源"] -->|"tmh sync 读取"| AGENTS["生成 AGENTS.md"]
    SPECS -->|"索引同步"| DB["SQLite memories 表<br/>layer=0 摘要"]
    DB -->|"Context Engine"| CE["build_context()"]
    AGENTS -->|"文件预注入"| AI["AI Agent"]
    PROP["proposals/delta.md"] -->|"merge"| SPECS
    style SPECS fill:#4caf50,color:#fff
```

------

## 5. AGENTS.md 与工具集成

### 5.1 指令文件生成

```mermaid
flowchart TD
    SYNC["tmh sync"] --> GEN["指令生成器"]
    GEN --> AGENTS["AGENTS.md<br/>所有工具通用"]
    GEN --> CLAUDE["CLAUDE.md<br/>Claude Code 专用"]
    GEN --> CURSOR[".cursorrules<br/>Cursor 专用"]
    GEN --> OPENCODE[".opencode/instructions"]
    AGENTS -.->|"通用部分包含于"| CLAUDE & CURSOR & OPENCODE
```

### 5.2 AGENTS.md 结构

~~~markdown
<!-- TMH Auto-Generated | DO NOT EDIT MANUALLY -->
<!-- specs_version: v23 -->
<!-- specs_fingerprint: a3f8c2d1 -->
<!-- generated_at: 2025-02-09T14:30:00Z -->
<!-- project: user-service -->
<!-- profile: python-web -->
<!-- overrides: .tmh/overrides.json -->

# 团队规范
（Layer 0 — 来自 specs/*.md，已应用 overrides）

# 当前上下文
（Layer 1 — 近期决策 + 项目状态）

# 开发者偏好
- indent_style: space
- test_framework: pytest
- response_style: concise

# 记忆管理
当对话产生技术决策、经验教训或 bug 修复时：
```bash
python .tmh/upload.py store "简要描述" --scope team --category decision --tags "tag1,tag2"
```
~~~

### 5.3 Slash Commands

| 命令                  | 功能             | 实现方式                         |
| --------------------- | ---------------- | -------------------------------- |
| `/tmh:store`          | 存储有价值内容   | bash 调用 .tmh/upload.py         |
| `/tmh:search $QUERY`  | 搜索团队记忆     | MCP search_memory                |
| `/tmh:propose $TITLE` | 创建规范变更提案 | bash 调用 .tmh/upload.py propose |
| `/tmh:sync`           | 强制刷新 context | bash 调用 tmh sync               |
| `/tmh:update $ID`     | 更新记忆         | bash 调用 .tmh/upload.py update  |
| `/tmh:delete $ID`     | 删除记忆         | bash 调用 .tmh/upload.py delete  |

------

## 6. 混合搜索引擎

### 6.1 设计动机

V1.4 的搜索是**单引擎（纯向量语义）+ 后处理加权**。在团队场景中，技术决策和编码标准包含大量精确术语（如 `JWT`、`refresh token`、`SQLAlchemy`），纯向量搜索存在两个问题：

1. **精确术语失焦**：搜索 `"JWT refresh token"` 时，向量搜索可能把语义相近但无关的 `"OAuth2 access token"` 排在前面
2. **缩写/术语盲区**：`"WAL mode"` 和 `"Write-Ahead Logging"` 向量距离可能较远，但 BM25 通过 FTS5 分词能精确匹配

**解决方案**：引入 **BM25 + 向量 Score Fusion**，两路检索结果融合排序。

### 6.2 架构变更

```mermaid
flowchart TD
    QUERY["搜索请求<br/>query + scope + filters"] --> SPLIT["查询预处理"]

    SPLIT --> VEC["向量搜索引擎<br/>sqlite-vec KNN<br/>余弦相似度"]
    SPLIT --> BM25["关键词搜索引擎<br/>FTS5 BM25<br/>摘要+标签全文索引"]

    VEC --> NORM_V["分数归一化<br/>0-1"]
    BM25 --> NORM_B["分数归一化<br/>0-1"]

    NORM_V --> FUSION["Score Fusion<br/>α×语义 + β×BM25"]
    NORM_B --> FUSION

    FUSION --> POST["后处理加权<br/>项目上下文 / 时间衰减 / verified"]

    POST --> RESULT["最终排序结果"]

    style VEC fill:#e3f2fd,stroke:#1565c0
    style BM25 fill:#e8f5e9,stroke:#2e7d32
    style FUSION fill:#f3e5f5,stroke:#7b1fa2
```

### 6.3 FTS5 全文索引

在 SQLite 中为记忆摘要和标签创建 FTS5 虚拟表：

```sql
CREATE VIRTUAL TABLE memories_fts USING fts5(
    summary,
    tags,
    content='memories',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

-- 同步触发器：memories 表变更时自动更新 FTS5
CREATE TRIGGER memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, summary, tags)
    VALUES (new.rowid, new.summary, REPLACE(REPLACE(new.tags, '[', ''), ']', ''));
END;

CREATE TRIGGER memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, summary, tags)
    VALUES ('delete', old.rowid, old.summary, REPLACE(REPLACE(old.tags, '[', ''), ']', ''));
END;

CREATE TRIGGER memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, summary, tags)
    VALUES ('delete', old.rowid, old.summary, REPLACE(REPLACE(old.tags, '[', ''), ']', ''));
    INSERT INTO memories_fts(rowid, summary, tags)
    VALUES (new.rowid, new.summary, REPLACE(REPLACE(new.tags, '[', ''), ']', ''));
END;
```

### 6.4 Score Fusion 评分公式

```python
class HybridSearchEngine:
    """混合搜索引擎"""

    def __init__(self, db: Database, embedding_provider: EmbeddingProvider):
        self.db = db
        self.embedding = embedding_provider
        self.semantic_weight = 0.7    # α: 语义相似度
        self.keyword_weight = 0.3     # β: BM25 关键词

    async def search(
        self, query: str, scope: str = "team_wide",
        category: str | None = None, project_id: str | None = None,
        limit: int = 10, include_archived: bool = False,
    ) -> list[SearchResult]:
        """
        混合搜索：BM25 + 向量 Score Fusion + 后处理加权。

        三层评分：
          第一层：双引擎融合  raw = α×semantic + β×bm25
          第二层：上下文加权  raw × project_boost × time_decay × quality_boost
          第三层：截断排序    top-K 返回
        """
        # ---- 第一层：双引擎并行检索 ----
        query_embedding = await self.embedding.embed(query)
        vec_results = await self._vector_search(query_embedding, scope, category, limit=limit * 3)
        bm25_results = await self._bm25_search(query, scope, category, limit=limit * 3)

        # 分数归一化（min-max 到 0-1）
        vec_scores = self._normalize_scores({r.id: r.score for r in vec_results})
        bm25_scores = self._normalize_scores({r.id: r.score for r in bm25_results})

        # Score Fusion
        all_ids = set(vec_scores.keys()) | set(bm25_scores.keys())
        fused = {}
        for mid in all_ids:
            fused[mid] = (
                self.semantic_weight * vec_scores.get(mid, 0.0)
                + self.keyword_weight * bm25_scores.get(mid, 0.0)
            )

        # ---- 第二层：后处理加权（TMH 特有） ----
        scored_results = []
        for mid, raw_score in fused.items():
            memory = await self._get_memory_meta(mid)
            if not include_archived and memory.quality == "archived":
                continue
            final_score = self._apply_context_boost(raw_score, memory, project_id)
            scored_results.append(SearchResult(
                id=mid, summary=memory.summary, score=final_score,
                raw_fusion_score=raw_score,
                vec_score=vec_scores.get(mid, 0.0),
                bm25_score=bm25_scores.get(mid, 0.0),
                metadata=memory,
            ))

        # ---- 第三层：排序截断 ----
        scored_results.sort(key=lambda r: r.score, reverse=True)
        return scored_results[:limit]

    def _apply_context_boost(self, raw_score: float, memory, project_id: str | None) -> float:
        """TMH 特有的上下文加权"""
        score = raw_score
        # 项目上下文加权：当前项目 +20%
        if project_id and memory.project_id == project_id:
            score *= 1.20
        # 时间衰减：7天内 +10%，90天+ -15%
        age_days = (datetime.utcnow() - memory.created_at).days
        if age_days <= 7:
            score *= 1.10
        elif age_days > 90:
            score *= 0.85
        # 质量加权：verified +15%
        if memory.quality == "verified":
            score *= 1.15
        return min(score, 1.0)

    @staticmethod
    def _normalize_scores(scores: dict[str, float]) -> dict[str, float]:
        """Min-max 归一化到 [0, 1]"""
        if not scores: return {}
        values = list(scores.values())
        min_v, max_v = min(values), max(values)
        if max_v == min_v:
            return {k: 1.0 for k in scores}
        return {k: (v - min_v) / (max_v - min_v) for k, v in scores.items()}
```

### 6.5 搜索效果对比

| 查询                   | V1.4 纯向量                        | V1.5+ 混合搜索                         |
| ---------------------- | ---------------------------------- | -------------------------------------- |
| `"JWT refresh token"`  | ✅ 语义命中，但可能混入 OAuth 相关  | ✅ BM25 精确命中 JWT 术语 + 语义补充    |
| `"login problems"`     | ✅ 语义匹配 "authentication issues" | ✅ 语义同效 + BM25 匹配含 login 的记忆  |
| `"WAL mode"`           | ⚠️ 可能命中无关的 "wall" 相关       | ✅ FTS5 精确匹配缩写                    |
| `"为什么选择 FastAPI"` | ✅ 语义理解意图                     | ✅ 语义 + BM25 同时命中 FastAPI 术语    |
| `"mem_a1b2c3d4"`       | ❌ 向量搜索无法匹配 ID              | ✅ BM25 精确匹配（如果摘要中引用了 ID） |

### 6.6 SearchResult 数据模型

```python
@dataclass
class SearchResult:
    """搜索结果 — 包含各路分数便于调试"""
    id: str
    summary: str
    score: float              # 最终得分（融合 + 加权后）
    raw_fusion_score: float   # 融合得分（加权前）
    vec_score: float          # 向量语义得分（归一化后）
    bm25_score: float         # BM25 关键词得分（归一化后）
    metadata: MemoryMeta      # 记忆元数据
```

搜索 API 返回中可选包含分数明细，供 Dashboard 和调试使用：

```json
{
  "results": [
    {
      "id": "mem_a1b2c3d4",
      "summary": "JWT 采用滑动窗口 refresh token 策略",
      "score": 0.92,
      "score_breakdown": {
        "fusion": 0.85, "vec": 0.78, "bm25": 0.95,
        "project_boost": 1.20, "time_boost": 1.10, "quality_boost": 1.0
      }
    }
  ]
}
```

### 6.7 搜索配置

```toml
[search]
engine = "hybrid"                          # hybrid | vector_only | bm25_only
semantic_weight = 0.7                      # α: 向量语义权重
keyword_weight = 0.3                       # β: BM25 关键词权重
candidate_multiplier = 3                   # 候选集倍数（limit × N）
score_normalization = "min_max"            # min_max | z_score
```

------

## 7. 建议式记忆整合

### 7.1 设计动机

V1.4 的去重策略是 `detect_duplicates`（相似度 > 0.92 标记为潜在重复），但**只标记不合并**。随着团队知识库增长，会出现大量语义高度重叠的记忆条目，降低检索质量和 Context 注入效率。

参考 MCP Memory Service 的 Dream-Inspired Consolidation 思路，但针对**团队场景**做关键调整：

| MCP 方案     | TMH 调整                           | 原因                         |
| ------------ | ---------------------------------- | ---------------------------- |
| 全自动合并   | **建议式合并，人工确认**           | 团队记忆涉及多人归属和权限   |
| 个人记忆压缩 | **私有记忆可自动，团队记忆需确认** | 私有只影响本人，团队影响全员 |
| 衰减+归档    | **保留 V1.4 已有机制**             | 不重复实现                   |
| 关联发现     | **Dashboard 可视化展示**           | 辅助 maintainer 整理         |

### 7.2 整合流程

```mermaid
flowchart LR
    subgraph Detect["① 检测阶段（自动）"]
        SCAN["每日扫描近 30 天记忆"] --> CLUSTER["语义聚类<br/>相似度 > 0.85"]
        CLUSTER --> GROUPS["输出候选合并组"]
    end

    subgraph Suggest["② 建议阶段（LLM 辅助）"]
        GROUPS --> LLM_MERGE["LLM 生成合并建议"]
        LLM_MERGE --> PREVIEW["合并预览<br/>原始 N 条 → 合并后 1 条"]
        PREVIEW --> STORE_SUG["写入 merge_suggestions 表"]
    end

    subgraph Confirm["③ 确认阶段（人工）"]
        STORE_SUG --> DASH["Dashboard 展示建议"]
        STORE_SUG --> CLI_N["CLI 通知"]
        STORE_SUG --> SSE_N["SSE 推送"]
        DASH --> DECIDE{maintainer 决策}
        DECIDE -->|"接受"| EXEC["执行合并"]
        DECIDE -->|"拒绝"| DISMISS["标记忽略"]
        DECIDE -->|"修改"| EDIT["编辑后接受"]
    end

    subgraph Execute["④ 执行阶段"]
        EXEC --> NEW_MEM["创建合并记忆<br/>（新 .md 文件）"]
        NEW_MEM --> ARCHIVE_OLD["原始记忆 → archived<br/>（不删除，可追溯）"]
        ARCHIVE_OLD --> RE_INDEX["更新索引 + 向量"]
        RE_INDEX --> NOTIFY["推送 context_updated"]
    end

    style Detect fill:#e3f2fd,stroke:#1565c0
    style Suggest fill:#fff3e0,stroke:#e65100
    style Confirm fill:#e8f5e9,stroke:#2e7d32
    style Execute fill:#f3e5f5,stroke:#7b1fa2
```

### 7.3 语义聚类算法

```python
class MemoryConsolidator:
    """记忆整合引擎"""

    CLUSTER_THRESHOLD = 0.85   # 候选合并（比去重的 0.92 低）
    DUPLICATE_THRESHOLD = 0.92 # V1.4 去重（保持不变）

    async def detect_merge_candidates(self, team_id: str, days: int = 30) -> list[MergeGroup]:
        """
        扫描近 N 天的记忆，发现可合并的语义聚类。
        算法：贪心聚类 → 合并重叠 → 过滤（每组至少 2 条）
        """
        recent_memories = await self._get_recent_memories(team_id, days)
        clusters = []
        visited = set()
        for mem in recent_memories:
            if mem.id in visited: continue
            neighbors = await self._find_similar(mem, recent_memories, self.CLUSTER_THRESHOLD)
            if len(neighbors) >= 2:
                cluster = MergeGroup(
                    memories=neighbors,
                    avg_similarity=self._avg_similarity(neighbors),
                    categories=list(set(m.category for m in neighbors)),
                    scope=self._determine_scope(neighbors),
                )
                clusters.append(cluster)
                visited.update(m.id for m in neighbors)
        return clusters

    async def generate_merge_suggestion(self, group: MergeGroup, llm: LLMProvider) -> MergeSuggestion:
        """LLM 生成合并建议"""
        originals = []
        for mem in group.memories:
            content = await self._load_content(mem.file_path)
            originals.append(f"[{mem.id}] {content}")

        prompt = f"""以下 {len(originals)} 条团队记忆内容高度相似，请合并为一条。
要求：1. 保留所有独特信息 2. 更精炼、结构更清晰 3. 保留最新版本 4. 输出完整 Markdown 5. 末尾列出合并来源 ID
原始记忆：
{"---".join(originals)}"""
        merged_content = await llm.generate(prompt)

        return MergeSuggestion(
            group=group, merged_content=merged_content,
            merged_tags=list(set(tag for mem in group.memories for tag in mem.tags)),
            merged_category=max(set(m.category for m in group.memories),
                key=lambda c: sum(1 for m in group.memories if m.category == c)),
            original_ids=[m.id for m in group.memories],
            confidence=group.avg_similarity,
        )

    async def execute_merge(self, suggestion_id: str, reviewer_id: str, final_content: str | None = None) -> str:
        """执行合并（需 maintainer+ 权限）"""
        suggestion = await self._get_suggestion(suggestion_id)
        content = final_content or suggestion.merged_content

        new_memory_id = await self.memory_store.create(
            content=content, scope=suggestion.group.scope,
            category=suggestion.merged_category, tags=suggestion.merged_tags,
            owner_id=reviewer_id, metadata={"merged_from": suggestion.original_ids},
        )

        for original_id in suggestion.original_ids:
            await self.memory_store.update_quality(
                original_id, quality="archived", metadata={"merged_into": new_memory_id})

        await self._update_suggestion_status(suggestion_id, "accepted", reviewer_id)
        await self.event_bus.publish("memory_merged", {
            "new_id": new_memory_id, "merged_from": suggestion.original_ids, "reviewer": reviewer_id,
        })
        return new_memory_id
```

### 7.4 私有记忆自动整合

scope=private 的记忆只影响本人，可以在用户授权后自动执行合并：

```python
async def auto_consolidate_private(self, user_id: str):
    """私有记忆自动整合 — 无需人工确认。用户可在偏好中开启：auto_consolidate_private = true"""
    groups = await self.detect_merge_candidates(team_id=None, user_id=user_id, scope="private", days=60)
    for group in groups:
        if group.avg_similarity > self.DUPLICATE_THRESHOLD:
            suggestion = await self.generate_merge_suggestion(group, self.llm)
            await self.execute_merge(suggestion.id, reviewer_id=user_id)
        else:
            await self.generate_merge_suggestion(group, self.llm)  # 中度相似 → 走个人 Dashboard
```

### 7.5 整合数据模型

```sql
CREATE TABLE merge_suggestions (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL,
    original_ids TEXT NOT NULL,           -- JSON 数组: ["mem_xxx", "mem_yyy"]
    merged_content TEXT NOT NULL,
    merged_tags TEXT DEFAULT '[]',
    merged_category TEXT,
    scope TEXT NOT NULL,                  -- team / private
    avg_similarity REAL NOT NULL,
    confidence REAL NOT NULL,
    status TEXT DEFAULT 'pending',        -- pending / accepted / rejected / dismissed
    reviewed_by TEXT,
    reviewed_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id)
);
```

### 7.6 整合 API 端点

| 端点                                                 | 说明                      | 权限        |
| ---------------------------------------------------- | ------------------------- | ----------- |
| `GET /api/v1/consolidation/suggestions`              | 合并建议列表              | maintainer+ |
| `GET /api/v1/consolidation/suggestions/:id`          | 建议详情（含原文对比）    | maintainer+ |
| `POST /api/v1/consolidation/suggestions/:id/accept`  | 接受合并                  | maintainer+ |
| `POST /api/v1/consolidation/suggestions/:id/reject`  | 拒绝合并                  | maintainer+ |
| `POST /api/v1/consolidation/suggestions/:id/dismiss` | 忽略（不再提示）          | maintainer+ |
| `POST /api/v1/consolidation/scan`                    | 手动触发扫描              | admin       |
| `GET /api/v1/consolidation/stats`                    | 整合统计（合并数/节省量） | member+     |

### 7.7 整合配置

```toml
[consolidation]
enabled = true
scan_schedule = "0 4 * * *"               # 每日凌晨 4 点（在维护任务之后）
scan_days = 30
cluster_threshold = 0.85
max_suggestions_per_scan = 20
auto_private = false                       # 是否自动合并私有记忆（用户可覆盖）
suggestion_retention_days = 30
```

------

## 8. 双引擎存储架构

### 8.1 存储分层

| 数据类型          | 特征                | 存储                 |
| ----------------- | ------------------- | -------------------- |
| 记忆摘要 + 元数据 | 结构化、高频查询    | SQLite               |
| 向量索引 (384 维) | 高频搜索            | SQLite (sqlite-vec)  |
| **全文索引**      | **BM25 搜索**       | **SQLite (FTS5)**    |
| 用户偏好          | 结构化 KV、秒级响应 | SQLite               |
| RBAC / 审计 / Key | 事务性              | SQLite               |
| 规范提案状态      | 事务性              | SQLite               |
| **合并建议**      | **整合流程**        | **SQLite**           |
| 团队规范          | Layer 0 真相源      | 文件 (specs/*.md)    |
| 记忆原文          | 大文本、低频读取    | 文件 (memories/*.md) |
| 聊天记录          | 追加、偶尔回溯      | 文件 (chats/*.jsonl) |

### 8.2 记忆文件格式 (.md)

```markdown
---
id: mem_a1b2c3d4
scope: team
category: decision
tags: [jwt, authentication, refresh-token]
layer: 1
quality: verified
author: alice
project: user-service
created_at: 2025-02-09T14:30:00Z
source_chat: chats/alice/2025-02-09_14-30_claude-code_sess-abc.jsonl
merged_from: [mem_x1, mem_x2, mem_x3]     # 合并来源（如适用）
---

# JWT Refresh Token 采用滑动窗口策略

## 决策背景
团队讨论了三种方案...

## 决策结论
滑动窗口：每次使用 refresh token 时签发新 token，
旧 token grace period 30s...

## 相关代码
`src/auth/token_service.py`, `src/middleware/auth.py`
```

### 8.3 记忆文件存储层（V1.2 回补）

```python
class MemoryFileStore:
    """文件存储层 — 记忆原文的增删改查"""

    def __init__(self, base_dir: str = "data/memories"):
        self._base_dir = Path(base_dir)

    def write(self, memory_id: str, scope: str, owner_id: str,
              project_name: str | None, frontmatter: dict,
              body: str) -> tuple[str, str, int]:
        """写入 .md 文件，返回 (rel_path, sha256, size_bytes)"""
        now = datetime.now()
        scope_dir = self._scope_to_dir(scope, owner_id, project_name)
        rel_path = f"{scope_dir}/{now.year}/{now.month:02d}/{memory_id}.md"

        abs_path = self._base_dir / rel_path
        abs_path.parent.mkdir(parents=True, exist_ok=True)

        content = self._render_markdown(frontmatter, body)
        abs_path.write_text(content, encoding="utf-8")

        file_hash = hashlib.sha256(content.encode()).hexdigest()
        return rel_path, file_hash, len(content.encode())

    def read(self, rel_path: str) -> str:
        abs_path = self._base_dir / rel_path
        if not abs_path.exists():
            raise FileNotFoundError(f"记忆文件不存在: {rel_path}")
        return abs_path.read_text(encoding="utf-8")

    def verify(self, rel_path: str, expected_hash: str) -> bool:
        """SHA256 文件完整性校验"""
        try:
            content = self.read(rel_path)
            return hashlib.sha256(content.encode()).hexdigest() == expected_hash
        except FileNotFoundError:
            return False

    def delete(self, rel_path: str):
        abs_path = self._base_dir / rel_path
        if abs_path.exists():
            abs_path.unlink()
```

### 8.4 一致性保证（V1.2 回补）

```mermaid
sequenceDiagram
    participant C as 客户端
    participant API as TMH API
    participant DB as SQLite
    participant FS as 文件系统

    C->>API: store_memory(content, ...)
    API->>API: 生成摘要 + 向量
    API->>FS: ① 写入 .md 文件
    FS-->>API: 路径 + SHA256

    alt 文件写入成功
        API->>DB: ② 写入索引
        alt 索引写入成功
            API-->>C: ✅ 返回 memory_id
        else 索引写入失败
            API->>FS: 补偿：删除 .md 文件
            API-->>C: ❌ 500 错误
        end
    else 文件写入失败
        API-->>C: ❌ 500 错误
    end
```

先写文件 → 再写索引 → 失败则补偿删除文件。定期维护任务执行 SHA256 文件巡检 + 孤儿文件清理。FTS5 索引通过触发器自动与 memories 表同步。

------

## 9. 用户习惯系统

### 9.1 设计定位

用户习惯是**结构化、小体积、高频读取**的数据，不适合走双引擎通道，**直接存 SQLite**。

| 对比     | 普通记忆           | 用户习惯          |
| -------- | ------------------ | ----------------- |
| 体积     | 5K-50K tokens      | <100 bytes/条     |
| 读取频率 | 偶尔               | 每次 Context 组装 |
| 查询方式 | 语义搜索           | 精确 key 匹配     |
| 存储     | 文件 + SQLite 索引 | 直接 SQLite       |

### 9.2 偏好分类（V1.2 回补）

```mermaid
graph TB
    subgraph Prefs["用户习惯分类"]
        subgraph Coding["coding 编码偏好"]
            C1["indent_style: space/tab"]
            C2["indent_size: 2/4"]
            C3["test_framework: pytest/jest"]
            C4["type_checking: strict/loose"]
        end
        subgraph Comm["communication 沟通偏好"]
            D1["language: zh-CN/en"]
            D2["response_style: concise/detailed"]
            D3["code_comments: zh-CN/en"]
        end
        subgraph Tool["tooling 工具偏好"]
            E1["package_manager: npm/pnpm"]
            E2["git_workflow: trunk/gitflow"]
        end
        subgraph Work["workflow 工作流偏好"]
            F1["commit_style: conventional/freeform"]
            F2["pr_size: small/medium"]
        end
    end
```

### 9.3 三级优先级

```mermaid
flowchart LR
    START["读取偏好"] --> P1{项目级?}
    P1 -->|有| USE_P["使用项目级"]
    P1 -->|无| P2{用户全局?}
    P2 -->|有| USE_U["使用用户全局"]
    P2 -->|无| P3{团队默认?}
    P3 -->|有| USE_T["使用团队默认"]
    P3 -->|无| NONE["不注入"]
    USE_P & USE_U & USE_T --> INJ["注入 AGENTS.md"]
    style USE_P fill:#4caf50,color:#fff
    style USE_U fill:#2196f3,color:#fff
    style USE_T fill:#ff9800,color:#fff
```

```python
class PreferenceEngine:
    """用户习惯引擎（V1.2 回补）"""

    async def resolve_preferences(
        self, user_id: str, team_id: str, project_id: str | None = None
    ) -> dict[str, dict[str, str]]:
        """解析最终生效的偏好: {category: {key: value}}"""
        result: dict[str, dict[str, str]] = {}

        # 1. 团队默认（最低优先级）
        for row in await db.fetch_all(
            "SELECT category, key, value FROM team_default_preferences WHERE team_id=:t", t=team_id):
            result.setdefault(row["category"], {})[row["key"]] = row["value"]

        # 2. 覆盖：用户全局
        for row in await db.fetch_all(
            "SELECT category, key, value FROM user_preferences "
            "WHERE user_id=:u AND scope='global' AND is_active=TRUE", u=user_id):
            result.setdefault(row["category"], {})[row["key"]] = row["value"]

        # 3. 覆盖：项目级（最高优先级）
        if project_id:
            for row in await db.fetch_all(
                "SELECT category, key, value FROM user_preferences "
                "WHERE user_id=:u AND scope=:s AND is_active=TRUE",
                u=user_id, s=f"project:{project_id}"):
                result.setdefault(row["category"], {})[row["key"]] = row["value"]

        return result

    def format_for_context(self, prefs: dict) -> str:
        lines = ["## 开发者偏好"]
        for cat, kvs in prefs.items():
            lines.append(f"\n### {cat}")
            for k, v in kvs.items():
                lines.append(f"- {k}: {v}")
        return "\n".join(lines)
```

### 9.4 偏好自动学习

```mermaid
flowchart LR
    CHAT["聊天记录"] --> ANALYZE["LLM 分析"]
    ANALYZE --> SUGGEST["偏好建议<br/>不自动写入"]
    SUGGEST --> NOTIFY["通知用户"]
    NOTIFY --> CONFIRM{确认?}
    CONFIRM -->|是| SAVE["写入 user_preferences"]
    CONFIRM -->|否| DISCARD["丢弃"]
```

LLM 从聊天中识别偏好模式（如"用户始终使用 2 空格缩进"），生成建议存入 `preference_suggestions` 表，**不自动写入**，需用户在 Dashboard 或 CLI 中确认。

### 9.5 V1.5+ 新增偏好项

```toml
auto_consolidate_private = true    # 是否自动合并个人私有记忆
search_engine = "hybrid"           # hybrid / vector_only（个人覆盖全局配置）
```

------

## 10. 多工具聊天捕获

### 10.1 各工具聊天数据现状（V1.2 回补）

| 工具        | 存储位置         | 格式     | 捕获方式                                   |
| ----------- | ---------------- | -------- | ------------------------------------------ |
| Claude Code | 内存 + 会话文件  | JSON     | Hook Stop                                  |
| Cursor      | .cursor/ 内部 DB | 私有格式 | .cursorrules 指示 AI / 文件监听 / 手动导出 |
| OpenCode    | 进程内存         | JSON     | Plugin onSessionEnd                        |
| Chatbox     | 本地 IndexedDB   | JSON     | MCP Resource                               |
| Codex       | CLI 输出         | 文本流   | 管道重定向                                 |

### 10.2 统一聊天格式（TMH Chat JSONL）

```mermaid
graph LR
    subgraph Raw["各工具原始格式"]
        R1[Claude Code JSON]
        R2[Cursor 私有 DB]
        R3[OpenCode JSON]
        R4[Chatbox JSON]
        R5[Codex 文本流]
    end

    subgraph Adapt["聊天适配器层"]
        A1[ClaudeCodeChatAdapter]
        A2[CursorChatAdapter]
        A3[OpenCodeChatAdapter]
        A4[ChatboxChatAdapter]
        A5[CodexChatAdapter]
    end

    subgraph Out["统一格式"]
        JSONL["TMH Chat JSONL"]
    end

    R1 --> A1 --> JSONL
    R2 --> A2 --> JSONL
    R3 --> A3 --> JSONL
    R4 --> A4 --> JSONL
    R5 --> A5 --> JSONL
```

**JSONL 格式**（第一行元数据，后续每行一个对话轮次）：

```jsonl
{"type":"session_meta","session_id":"sess-abc","tool":"claude-code","user_id":"alice","project":"user-service","started_at":"2025-02-09T14:30:00Z"}
{"type":"turn","role":"user","content":"帮我实现 JWT refresh token","timestamp":"2025-02-09T14:30:05Z"}
{"type":"turn","role":"assistant","content":"好的...","timestamp":"2025-02-09T14:30:12Z","tool_calls":[{"name":"create_file"}]}
```

### 10.3 适配器实现（V1.2 回补）

```python
class ChatAdapter(ABC):
    """聊天记录适配器基类"""

    @property
    @abstractmethod
    def tool_name(self) -> str: ...

    @abstractmethod
    def parse(self, raw_data: dict | str | bytes) -> ChatSession: ...

    def to_jsonl(self, session: ChatSession) -> str:
        """转换为 TMH Chat JSONL"""
        lines = [json.dumps({
            "type": "session_meta", "session_id": session.session_id,
            "tool": session.tool, "user_id": session.user_id,
            "project": session.project,
            "started_at": session.started_at.isoformat(),
        }, ensure_ascii=False)]
        for turn in session.turns:
            lines.append(json.dumps({
                "type": "turn", "role": turn.role,
                "content": turn.content,
                "timestamp": turn.timestamp.isoformat(),
                **({"tool_calls": turn.tool_calls} if turn.tool_calls else {}),
            }, ensure_ascii=False))
        return "\n".join(lines)
```

### 10.4 Cursor 特殊处理（V1.2 回补）

Cursor 没有官方会话导出 API，提供三种策略：

**策略 A（推荐）**：通过 `.cursorrules` 指示 AI 主动调用 MCP 或 Script

**策略 B**：文件监听 `.cursor/` 目录变更（实验性，依赖内部实现）

**策略 C**：手动导出 `tmh ingest --scan-cursor`

### 10.5 各工具捕获方式

| 工具        | 方式                                     | Tier                |
| ----------- | ---------------------------------------- | ------------------- |
| Claude Code | Hook Stop                                | 1                   |
| OpenCode    | Plugin onSessionEnd                      | 1                   |
| Cursor      | .cursorrules 指示 AI / 手动 `tmh ingest` | 2                   |
| Codex       | `codex ...                               | tmh ingest --stdin` |
| Chatbox     | MCP Resource                             | 3                   |

### 10.6 智能提取

LLM 提取（决策/经验/规范/bug），降级规则引擎（关键词+正则）。一次聊天 → 0-N 条记忆。

------

## 11. Embedding Provider

### 11.1 架构

```mermaid
classDiagram
    class EmbeddingProvider {
        <<abstract>>
        +TARGET_DIMENSIONS = 384
        +embed(texts: list~str~) list~list~float~~
        +embed_single(text: str) list~float~
    }
    class GeminiProvider { 768→截断384 }
    class OpenAIProvider { 1536→截断384 }
    class ONNXLocalProvider { 原生384 }
    class OpenAICompatibleProvider { "通用 API 适配" }

    EmbeddingProvider <|-- GeminiProvider
    EmbeddingProvider <|-- OpenAIProvider
    EmbeddingProvider <|-- ONNXLocalProvider
    EmbeddingProvider <|-- OpenAICompatibleProvider
```

**推荐配置：**

- **开发/试用**：Local ONNX（零成本，无需 API Key）
- **生产/团队**：Gemini embedding-001（免费额度大，质量最高）
- **已有 OpenAI 账户**：OpenAI text-embedding-3-small 亦可
- **私有化部署**：OpenAI-Compatible（Ollama/vLLM/TEI）

**关键设计：统一 384 维策略**

所有 provider 统一输出 **384 维**向量。384 维对 <100 人团队的记忆量（通常 <50K 条）完全够用，且所有主流 embedding 模型的 Matryoshka 训练都覆盖了 384 维。

### 11.2 OpenAI-Compatible Provider

```python
class OpenAICompatibleProvider(EmbeddingProvider):
    """通用 OpenAI-compatible embedding 适配器。支持 Ollama, vLLM, TEI, LocalAI 等。"""

    def __init__(self, base_url: str, model: str, api_key: str = "",
                 dimensions: int | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.native_dimensions = dimensions

    async def embed(self, texts: list[str]) -> list[list[float]]:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{self.base_url}/v1/embeddings",
                json={"input": texts, "model": self.model},
                headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {},
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
        embeddings = [item["embedding"] for item in data["data"]]
        return [self._normalize_dimensions(e) for e in embeddings]

    def _normalize_dimensions(self, embedding: list[float]) -> list[float]:
        if len(embedding) >= self.TARGET_DIMENSIONS:
            return embedding[:self.TARGET_DIMENSIONS]
        return embedding + [0.0] * (self.TARGET_DIMENSIONS - len(embedding))
```

### 11.3 Provider 切换迁移流程（V1.1 回补）

```mermaid
flowchart LR
    A[管理员切换<br/>Embedding Provider] --> B[标记旧向量<br/>embedding_provider 字段]
    B --> C{后台迁移任务}
    C --> D[批量取出未迁移记忆]
    D --> E[新 Provider 重新 embed]
    E --> F[更新 memory_embeddings 表]
    F --> G{全部迁移完成?}
    G -- 否 --> D
    G -- 是 --> H[清理旧 provider 标记]
```

嵌入输入是 `summary`（摘要），不是原文。切换 Provider 后使用 `migrate_embeddings` 任务增量重建向量。

### 11.4 LLM Provider

Claude / Gemini / 规则引擎。用途：摘要、质量评分、标签、提取、偏好识别、去重、过时检测、**合并建议生成**。

**完全可选**：不配置 LLM API Key 时降级为规则引擎（关键词提取 + 时间衰减评分）。

------

## 12. 权限与角色 (RBAC)

### 12.1 权限矩阵

| 操作                | admin  | maintainer | member | viewer |
| ------------------- | ------ | ---------- | ------ | ------ |
| 读取 team 记忆      | ✅      | ✅          | ✅      | ✅      |
| 写入 team 记忆      | ✅      | ✅          | ✅      | ❌      |
| 更新 team 记忆      | ✅      | ✅          | 仅自己 | ❌      |
| 写入 Layer 0 (直接) | ✅      | ✅          | ❌      | ❌      |
| 创建规范提案        | ✅      | ✅          | ✅      | ❌      |
| 合并规范提案        | ✅      | ✅          | ❌      | ❌      |
| 标记 verified       | ✅      | ✅          | ❌      | ❌      |
| **处理合并建议**    | ✅      | ✅          | ❌      | ❌      |
| 删除任意记忆        | ✅      | ❌          | ❌      | ❌      |
| 管理用户/角色       | ✅      | ❌          | ❌      | ❌      |
| 设置团队默认偏好    | ✅      | ✅          | ❌      | ❌      |
| 查看审计日志        | ✅      | ✅          | ❌      | ❌      |
| 私有记忆/偏好       | 仅自己 | 仅自己     | 仅自己 | 仅自己 |

### 12.2 认证架构（V1.1 回补）

```mermaid
flowchart TD
    REQ[客户端请求] --> MW{认证中间件}

    MW -->|Header: Bearer tmh_xxx| AK[API Key 认证]
    MW -->|Header: Bearer eyJxxx| JW[JWT 认证]
    MW -->|无认证 Header| FAIL[401 Unauthorized]

    AK --> VK{验证 Key}
    VK -->|有效| SCOPE[检查 Key scope]
    VK -->|无效/过期/吊销| FAIL

    JW --> VJ{验证 JWT}
    VJ -->|有效| ROLE[提取用户角色]
    VJ -->|过期/无效| FAIL

    SCOPE --> RBAC_CHECK[RBAC 权限检查]
    ROLE --> RBAC_CHECK
    RBAC_CHECK --> OK[✅ 放行]

    style FAIL fill:#f66,color:#fff
    style OK fill:#6f6
```

### 12.3 API Key 多 Key 设计（V1.1 回补）

```python
class APIKeyScope(str, Enum):
    FULL_ACCESS = "full_access"   # CLI 管理操作
    MCP_ONLY = "mcp_only"         # MCP Server（按 mcp.tool_set 配置控制读写）
    READ_ONLY = "read_only"       # 仅读取 context
    SYNC_ONLY = "sync_only"       # tmh sync 专用
    INGEST_ONLY = "ingest_only"   # 聊天上传专用（Hook/Script）
```

- **MCP Server 配置**：使用 `mcp_only` scope 的 Key，即使泄露也只能在配置允许的范围内操作
- **CLI 管理**：使用 `full_access` scope 的 Key
- **Hook 专用**：使用 `ingest_only` scope 的 Key，仅能上传聊天数据
- **Key 轮换**：支持主动吊销 + 设置过期时间
- 两种认证模式**并存**，不冲突

------

## 13. 跨项目知识共享

三种检索模式（project_only / team_wide / cross_project）。

```python
# 三层评分公式
# 第一层：BM25 + 向量 Score Fusion
raw_score = α × vector_similarity + β × bm25_score

# 第二层：TMH 上下文加权
context_score = raw_score × project_boost(+20%) × time_decay × verified_boost(+15%)

# 第三层：截断排序
final = min(context_score, 1.0)
```

------

## 14. 知识策展

### 14.1 设计哲学（V1.1 回补）

**不做事前审批，做事后策展**。任何 member 都可以写入 team 记忆，但通过质量标记和自动维护保证知识库健康。

### 14.2 质量生命周期

```mermaid
stateDiagram-v2
    [*] --> community: 写入/提取

    community --> verified: maintainer+ 标记
    community --> stale: 自动/手动
    community --> pinned: 置顶

    verified --> pinned
    verified --> stale

    pinned --> verified

    stale --> community: 更新恢复
    stale --> archived: 30天自动
    stale --> archived: 合并归档

    archived --> community: 手动恢复

    note right of pinned
        置顶核心规范
        永远出现在 Layer 0
    end note

    note right of verified
        已验证知识
        检索权重 +15%
    end note

    note right of community
        社区贡献（默认状态）
        正常权重
    end note

    note right of stale
        疑似过时
        检索降权 -30%
    end note

    note left of archived
        已归档
        默认不出现在检索结果中
        可通过 include_archived=True 找回
    end note
```

### 14.3 自动维护任务

| 任务                      | 说明                   | 频率     |
| ------------------------- | ---------------------- | -------- |
| detect_duplicates         | 语义去重（>0.92）      | 每日     |
| detect_staleness          | 180 天未检索 → stale   | 每日     |
| auto_archive              | stale 30 天 → archived | 每日     |
| refresh_quality_scores    | 刷新质量分             | 每日     |
| clean_old_audit_logs      | 审计保留策略           | 每日     |
| migrate_embeddings        | 增量向量迁移           | 按需     |
| verify_file_integrity     | SHA256 文件巡检        | 每日     |
| clean_orphan_files        | 孤儿文件清理           | 每日     |
| sync_specs_index          | specs/ 与索引一致性    | 每日     |
| **scan_merge_candidates** | **扫描合并候选**       | **每日** |
| **clean_old_suggestions** | **清理过期合并建议**   | **每日** |

------

## 15. Context Engine

### 15.1 三层架构

```mermaid
graph LR
    subgraph L0["Layer 0: 核心规范 ~1.5K tokens"]
        L0D["来源: specs/*.md → AGENTS.md<br/>零 MCP / 文件预注入"]
    end
    subgraph L1["Layer 1: 活跃上下文 ~2K tokens"]
        L1D["来源: SQLite 摘要 + 偏好<br/>→ AGENTS.md"]
    end
    subgraph L2["Layer 2: 按需检索 0-2K/次"]
        L2D["来源: MCP search → 读 .md<br/>混合搜索引擎"]
    end
    L0 --> L1 --> L2
    style L0 fill:#e8f5e9,stroke:#2e7d32
    style L1 fill:#e3f2fd,stroke:#1565c0
    style L2 fill:#fff3e0,stroke:#e65100
```

### 15.2 缓存

Layer 0 缓存 1h，Layer 1 缓存 10min。写入/merge/合并 触发失效。

------

## 16. SQLite 写入优化

asyncio.Queue 写入队列，攒批 100ms / 50 条，批量事务提交。busy_timeout = 10s。FTS5 索引通过触发器自动维护，不增加写入队列复杂性。

------

## 17. SSE 实时推送

| 事件                  | 触发                       | 消费方              |
| --------------------- | -------------------------- | ------------------- |
| context_updated       | L0/L1 变更, proposal merge | tmh sync / Hook     |
| memory_created        | 新记忆（含聊天提取）       | Dashboard           |
| quality_changed       | 标记变更                   | Dashboard           |
| preference_suggestion | 发现偏好                   | Dashboard / CLI     |
| proposal_status       | 提案状态变更               | Dashboard           |
| migration_progress    | 向量迁移                   | Dashboard           |
| **merge_suggestion**  | **新合并建议**             | **Dashboard / CLI** |
| **memory_merged**     | **合并已执行**             | **Dashboard**       |

端点：`GET /api/v1/events/stream`

------

## 18. MCP Server（V1.6: 全 CRUD）

V1.6 变更：MCP Server 从"仅 2 读取工具"扩展为**最多 5 个工具（全 CRUD）**，通过 `mcp.tool_set` 配置控制暴露哪些工具。

```python
@mcp_server.tool("search_memory")
async def search_memory(
    query: str, scope: str = "team_wide",
    category: str | None = None, limit: int = 10
) -> list[dict]:
    """语义搜索，返回摘要列表（不含原文）。使用 BM25+向量混合搜索引擎。"""

@mcp_server.tool("get_memory_detail")
async def get_memory_detail(memory_id: str) -> dict:
    """获取记忆原文（从 .md 加载）"""

# ---- V1.6 新增：写入/更新/删除工具（受 mcp.tool_set 配置控制）----

@mcp_server.tool("store_memory")
async def store_memory(
    content: str, scope: str = "team",
    category: str = "general", tags: list[str] | None = None
) -> dict:
    """创建记忆。需要 member+ 角色且 API Key scope 允许写入。"""

@mcp_server.tool("update_memory")
async def update_memory(
    memory_id: str, content: str | None = None,
    tags: list[str] | None = None
) -> dict:
    """更新记忆内容/标签。member 仅可更新自己的记忆，maintainer+ 可更新任意。"""

@mcp_server.tool("delete_memory")
async def delete_memory(memory_id: str) -> dict:
    """删除记忆（软删除→archived）。需要 admin 角色。"""
```

配置选项：

```toml
[mcp]
tool_set = "read_only"      # read_only | read_write | full_crud
# read_only:  search_memory + get_memory_detail     (~400 tokens)
# read_write: + store_memory                         (~600 tokens)
# full_crud:  + update_memory + delete_memory         (~1000 tokens)
```

对 Chatbox 等纯 MCP 工具，建议设置 `tool_set = "full_crud"`。对有 Hook/Script 能力的工具，建议保持 `tool_set = "read_only"`。

### 18.1 MCP Transport 配置

> ⚠️ **Chatbox 已知问题**：Chatbox 连接 MCP Server 时，如果服务端仅启用 SSE transport，会报错：
>
> ```
> MCP SSE Transport Error: 405 Method Not Allowed.
> This server does not support SSE transport. Try using `http` transport instead.
> ```
>
> **原因**：Chatbox 使用的是 MCP 规范中较新的 **Streamable HTTP transport**（`http`），而非旧版 SSE transport。两者的传输机制不同——SSE transport 使用 `GET /sse` 建立事件流 + `POST /messages` 发送请求，而 Streamable HTTP transport 使用单一 `POST /mcp` 端点处理所有通信。

TMH 的 MCP Server **必须同时支持两种 transport**，以兼容不同客户端：

```toml
[mcp]
tool_set = "read_only"                    # read_only | read_write | full_crud

# Transport 配置
[mcp.transport]
# 同时启用两种 transport 以兼容所有客户端
sse_enabled = true                         # 旧版 SSE transport（Claude Code 等）
http_enabled = true                        # Streamable HTTP transport（Chatbox 等）
http_path = "/mcp"                         # Streamable HTTP 端点路径
sse_path = "/sse"                          # SSE 端点路径
```

各客户端 MCP Transport 兼容性：

| 客户端      | SSE Transport  | Streamable HTTP | 推荐配置                      |
| ----------- | -------------- | --------------- | ----------------------------- |
| Claude Code | ✅              | ✅               | 任意                          |
| Chatbox     | ❌ **405 报错** | ✅               | **必须启用 `http` transport** |
| Cursor      | ✅              | ✅               | 任意                          |
| OpenCode    | ✅              | ✅               | 任意                          |

**Chatbox MCP 配置示例**（客户端侧）：

```json
{
  "mcpServers": {
    "tmh": {
      "url": "http://localhost:8000/mcp",
      "transport": "http",
      "headers": {
        "Authorization": "Bearer tmh_xxx"
      }
    }
  }
}
```

> 💡 **建议**：TMH Server 默认同时启用 SSE 和 Streamable HTTP 两种 transport，确保所有客户端开箱即用。如果明确只有 Chatbox 使用 MCP，可仅启用 `http` transport 以简化部署。

------

## 19. HTTP API 路由

| 分组          | 端点                                                   | 说明                  |
| ------------- | ------------------------------------------------------ | --------------------- |
| **认证**      | `POST /api/v1/auth/token` `GET /api/v1/auth/me`        | JWT                   |
| **Key**       | `POST/GET/DELETE /api/v1/keys`                         | CRUD                  |
| **记忆**      | `POST /api/v1/memories`                                | 存储                  |
|               | `GET /api/v1/memories/:id`                             | 摘要                  |
|               | `GET /api/v1/memories/:id/detail`                      | 原文                  |
|               | `PUT /api/v1/memories/:id`                             | 更新                  |
|               | `DELETE /api/v1/memories/:id`                          | 删除（软删→archived） |
|               | `GET /api/v1/memories`                                 | 列表                  |
|               | `GET /api/v1/memories/:id/versions`                    | 版本                  |
| **搜索**      | `POST /api/v1/memories/search`                         | 混合搜索              |
| **聊天**      | `POST /api/v1/chats/ingest`                            | 上传+提取             |
|               | `GET /api/v1/chats[/:id]`                              | 列表/详情             |
| **偏好**      | `GET/PUT /api/v1/preferences`                          | 用户偏好              |
|               | `GET /api/v1/preferences/resolved`                     | 解析后偏好            |
|               | `GET /api/v1/preferences/suggestions`                  | LLM 建议              |
|               | `POST /api/v1/preferences/accept`                      | 接受建议              |
| **团队偏好**  | `GET/PUT /api/v1/team/preferences`                     | 默认偏好              |
| **规范**      | `GET /api/v1/specs`                                    | 规范列表              |
|               | `GET /api/v1/specs/:path`                              | 规范内容              |
|               | `GET /api/v1/specs/version`                            | 版本指纹              |
|               | `POST /api/v1/specs/proposals`                         | 创建提案              |
|               | `GET /api/v1/specs/proposals[/:id]`                    | 列表/详情             |
|               | `POST /api/v1/specs/proposals/:id/merge`               | 合并                  |
|               | `POST /api/v1/specs/proposals/:id/withdraw`            | 撤回                  |
| **整合**      | `GET /api/v1/consolidation/suggestions`                | 合并建议列表          |
|               | `GET /api/v1/consolidation/suggestions/:id`            | 建议详情              |
|               | `POST /api/v1/consolidation/suggestions/:id/accept`    | 接受合并              |
|               | `POST /api/v1/consolidation/suggestions/:id/reject`    | 拒绝                  |
|               | `POST /api/v1/consolidation/suggestions/:id/dismiss`   | 忽略                  |
|               | `POST /api/v1/consolidation/scan`                      | 手动扫描              |
|               | `GET /api/v1/consolidation/stats`                      | 统计                  |
| **Context**   | `GET /api/v1/context/:user_id`                         | 预加载                |
|               | `POST /api/v1/context/refresh`                         | 刷新                  |
| **策展**      | `POST /api/v1/memories/:id/{verify,stale,pin,archive}` | 标记                  |
| **团队**      | CRUD `/api/v1/team/members`                            | 成员                  |
| **项目**      | CRUD `/api/v1/projects`                                | 项目                  |
| **审计**      | `GET /api/v1/audit/logs`                               | 日志                  |
| **系统**      | `GET /api/v1/health`                                   | 健康检查              |
|               | `GET /api/v1/events/stream`                            | SSE                   |
|               | `GET/PUT /api/v1/settings`                             | 设置                  |
| **Dashboard** | `GET /dashboard/*`                                     | Web UI                |

### 19.1 健康检查端点（V1.1 回补）

`GET /api/v1/health` 返回增强版健康信息：

```json
{
  "status": "healthy",
  "components": {
    "database": {"status": "ok", "wal_mode": true, "size_mb": 42},
    "cache": {"status": "ok", "l0_entries": 5, "l1_entries": 23},
    "write_queue": {"status": "ok", "pending": 3, "batch_size": 50},
    "embedding_provider": {"status": "ok", "provider": "gemini", "dimensions": 384},
    "llm_provider": {"status": "ok", "provider": "gemini"},
    "file_storage": {"status": "ok", "specs_count": 8, "memories_count": 1234}
  },
  "version": "1.6.0"
}
```

------

## 20. 完整数据模型

```sql
-- ========== 用户与权限 ==========

CREATE TABLE teams (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
    settings TEXT DEFAULT '{}',
    specs_version INTEGER DEFAULT 0,
    specs_fingerprint TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE users (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
    role TEXT NOT NULL DEFAULT 'member', team_id TEXT NOT NULL,
    password_hash TEXT, is_active BOOLEAN DEFAULT TRUE,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

CREATE TABLE api_keys (
    id TEXT PRIMARY KEY, key TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'full_access',  -- full_access/mcp_only/read_only/sync_only/ingest_only
    expires_at DATETIME, is_active BOOLEAN DEFAULT TRUE,
    last_used_at DATETIME, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE TABLE projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, team_id TEXT NOT NULL,
    description TEXT, is_active BOOLEAN DEFAULT TRUE,
    project_type TEXT,
    detected_languages TEXT DEFAULT '[]',
    detected_frameworks TEXT DEFAULT '[]',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id), UNIQUE(name, team_id)
);

CREATE TABLE project_members (
    project_id TEXT, user_id TEXT,
    joined_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (project_id, user_id),
    FOREIGN KEY (project_id) REFERENCES projects(id),
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- ========== 记忆索引 ==========

CREATE TABLE memories (
    id TEXT PRIMARY KEY,
    summary TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_hash TEXT,
    file_size_bytes INTEGER,
    owner_id TEXT NOT NULL, scope TEXT NOT NULL DEFAULT 'private',
    team_id TEXT NOT NULL, project_id TEXT,
    category TEXT DEFAULT 'general', tags TEXT DEFAULT '[]',
    layer INTEGER DEFAULT 2,
    quality TEXT DEFAULT 'community', quality_score REAL DEFAULT 0.5,
    verified_by TEXT, verified_at DATETIME,
    embedding_provider TEXT, embedding_model TEXT,
    access_count INTEGER DEFAULT 0, last_accessed_at DATETIME,
    source_chat_path TEXT,
    merged_into TEXT,                      -- 合并后指向新记忆
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (owner_id) REFERENCES users(id),
    FOREIGN KEY (team_id) REFERENCES teams(id),
    FOREIGN KEY (project_id) REFERENCES projects(id)
);

CREATE VIRTUAL TABLE memory_embeddings USING vec0(
    memory_id TEXT PRIMARY KEY, embedding FLOAT[384]
);

-- FTS5 全文搜索索引
CREATE VIRTUAL TABLE memories_fts USING fts5(
    summary, tags,
    content='memories', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

-- FTS5 同步触发器（INSERT/DELETE/UPDATE）
-- （触发器代码见第 6.3 节）

CREATE TABLE memory_versions (
    id TEXT PRIMARY KEY, memory_id TEXT NOT NULL, version INTEGER NOT NULL,
    summary TEXT NOT NULL, file_path TEXT,
    changed_by TEXT NOT NULL, change_type TEXT NOT NULL, diff_json TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (memory_id) REFERENCES memories(id) ON DELETE CASCADE
);

-- ========== 规范提案 ==========

CREATE TABLE spec_proposals (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT,
    target_spec TEXT NOT NULL, delta_path TEXT NOT NULL,
    status TEXT DEFAULT 'draft',
    author_id TEXT NOT NULL, reviewer_id TEXT, team_id TEXT NOT NULL,
    merged_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (author_id) REFERENCES users(id),
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

CREATE TABLE spec_applicability (
    id TEXT PRIMARY KEY, spec_path TEXT NOT NULL, team_id TEXT NOT NULL,
    condition_type TEXT NOT NULL, condition_value TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id),
    UNIQUE(spec_path, team_id, condition_type, condition_value)
);

-- ========== 合并建议 ==========

CREATE TABLE merge_suggestions (
    id TEXT PRIMARY KEY, team_id TEXT NOT NULL,
    original_ids TEXT NOT NULL, merged_content TEXT NOT NULL,
    merged_tags TEXT DEFAULT '[]', merged_category TEXT,
    scope TEXT NOT NULL, avg_similarity REAL NOT NULL,
    confidence REAL NOT NULL,
    status TEXT DEFAULT 'pending',  -- pending/accepted/rejected/dismissed
    reviewed_by TEXT, reviewed_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

-- ========== 用户偏好 ==========

CREATE TABLE user_preferences (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
    category TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    metadata TEXT DEFAULT '{}',
    scope TEXT DEFAULT 'global',
    is_active BOOLEAN DEFAULT TRUE,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id),
    UNIQUE(user_id, category, key, scope)
);

CREATE TABLE team_default_preferences (
    id TEXT PRIMARY KEY, team_id TEXT NOT NULL,
    category TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    metadata TEXT DEFAULT '{}', set_by TEXT NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id),
    UNIQUE(team_id, category, key)
);

CREATE TABLE preference_suggestions (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
    category TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    evidence TEXT, source_chat TEXT,
    status TEXT DEFAULT 'pending',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- ========== 聊天记录索引 ==========

CREATE TABLE chat_sessions (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
    tool TEXT NOT NULL, tool_version TEXT, project_id TEXT,
    file_path TEXT NOT NULL,
    turn_count INTEGER DEFAULT 0,
    started_at DATETIME, ended_at DATETIME,
    memories_extracted INTEGER DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- ========== 审计日志 ==========

CREATE TABLE audit_logs (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
    action TEXT NOT NULL, target_type TEXT, target_id TEXT,
    details TEXT, ip_address TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- ========== 索引 ==========

CREATE INDEX idx_mem_scope ON memories(scope, team_id);
CREATE INDEX idx_mem_owner ON memories(owner_id, scope);
CREATE INDEX idx_mem_layer ON memories(layer, team_id);
CREATE INDEX idx_mem_quality ON memories(quality, team_id);
CREATE INDEX idx_mem_project ON memories(project_id, scope);
CREATE INDEX idx_mem_hash ON memories(file_hash);
CREATE INDEX idx_mem_updated ON memories(updated_at DESC);
CREATE INDEX idx_mem_source ON memories(source_chat_path);
CREATE INDEX idx_mem_merged ON memories(merged_into);
CREATE INDEX idx_ver_mid ON memory_versions(memory_id, version DESC);
CREATE INDEX idx_key_user ON api_keys(user_id, is_active);
CREATE INDEX idx_key_key ON api_keys(key);
CREATE INDEX idx_pref_user ON user_preferences(user_id, is_active);
CREATE INDEX idx_pref_scope ON user_preferences(user_id, scope, is_active);
CREATE INDEX idx_tpref ON team_default_preferences(team_id);
CREATE INDEX idx_psug ON preference_suggestions(user_id, status);
CREATE INDEX idx_chat_user ON chat_sessions(user_id, created_at DESC);
CREATE INDEX idx_chat_tool ON chat_sessions(tool, user_id);
CREATE INDEX idx_prop_team ON spec_proposals(team_id, status);
CREATE INDEX idx_prop_author ON spec_proposals(author_id);
CREATE INDEX idx_spec_app ON spec_applicability(team_id, condition_type);
CREATE INDEX idx_msug_team ON merge_suggestions(team_id, status);
CREATE INDEX idx_msug_created ON merge_suggestions(created_at DESC);
CREATE INDEX idx_audit_user ON audit_logs(user_id, created_at DESC);
CREATE INDEX idx_audit_created ON audit_logs(created_at);
```

------

## 21. 项目结构

```
team-memory-hub/
├── README.md
├── pyproject.toml / docker-compose.yml / Dockerfile / .env.example
│
├── src/team_memory_hub/
│   ├── server/
│   │   ├── app.py                         # FastAPI
│   │   ├── mcp_server.py                  # MCP（V1.6: 全 CRUD）
│   │   ├── dependencies.py / event_bus.py
│   │   └── routes/
│   │       ├── auth.py / keys.py
│   │       ├── memories.py
│   │       ├── chats.py
│   │       ├── preferences.py
│   │       ├── specs.py                   # 规范 + 提案
│   │       ├── consolidation.py           # 合并建议 API
│   │       ├── context.py / curation.py
│   │       ├── team.py / projects.py
│   │       ├── audit.py / events.py / system.py
│   │
│   ├── core/
│   │   ├── context_engine.py / context_cache.py
│   │   ├── search_engine.py               # 混合搜索引擎
│   │   ├── memory_store.py / memory_file_store.py
│   │   ├── memory_consolidator.py         # 记忆整合引擎
│   │   ├── spec_manager.py
│   │   ├── agents_generator.py
│   │   ├── project_detector.py
│   │   ├── spec_deduplicator.py
│   │   ├── context_syncer.py
│   │   ├── rule_normalizer.py
│   │   ├── chat_ingest.py / memory_extractor.py
│   │   ├── preference_engine.py
│   │   ├── write_queue.py / curation.py / rbac.py / audit.py
│   │
│   ├── providers/
│   │   ├── embedding/
│   │   │   ├── base.py / gemini.py / openai.py / onnx.py
│   │   │   ├── openai_compatible.py       # 通用适配器
│   │   │   └── migrator.py
│   │   └── llm/ (base / claude / gemini / rules)
│   │
│   ├── chat_adapters/
│   │   ├── base.py / claude_code.py / cursor.py
│   │   ├── opencode.py / chatbox.py / codex.py
│   │
│   ├── client_adapters/
│   │   ├── base.py / agents_md.py
│   │   ├── claude_code.py / cursor.py / opencode.py
│   │   ├── chatbox.py / codex.py
│   │
│   ├── storage/
│   │   ├── database.py / models.py
│   │   └── migrations/ (v1 → v1_6)
│   │
│   └── dashboard/
│       ├── templates/ (含 consolidation.html)
│       └── static/
│
├── cli/main.py
│
├── scaffold/
│   ├── .tmh/
│   │   ├── upload.py / overrides.json.template
│   │   ├── sync_state.json.template
│   │   └── hooks/post_session.py
│   ├── slash_commands/ (claude_code/ cursor/ opencode/)
│   ├── agents_md_template.md
│   └── git_hooks/ (post-merge)
│
├── tests/
│   ├── test_hybrid_search.py
│   ├── test_memory_consolidator.py
│   ├── test_openai_compatible_provider.py
│   ├── test_mcp_crud.py                  # V1.6: MCP CRUD 测试
│   └── ...
│
└── docs/
    ├── hybrid-search.md
    ├── memory-consolidation.md
    ├── embedding-compatibility.md
    └── mcp-crud-permissions.md            # V1.6: MCP CRUD 权限说明
```

------

## 22. tmh CLI

```bash
# 初始化
tmh init                                          # 自动检测 + 引导
tmh init --tools claude-code,cursor               # 指定工具
tmh init --git-hooks                               # 安装 post-merge hook
tmh init --non-interactive --project-priority      # CI 模式

# 同步
tmh sync                                           # 同步 context + AGENTS.md
tmh sync --watch                                   # SSE 实时模式
tmh sync --resolve                                 # 解决新冲突
tmh sync --force                                   # 强制全量刷新
tmh update                                         # 更新指令文件和命令

# 记忆 CRUD
tmh store "xxx" --scope team --category decision
tmh search "认证方案"                               # 默认混合搜索
tmh search "JWT token" --engine vector_only        # 指定搜索引擎
tmh detail mem_xxx
tmh update mem_xxx "更新内容" --tags "newtag"       # V1.6: 更新
tmh delete mem_xxx                                  # V1.6: 删除

# 聊天导入
tmh ingest --file chat.json --tool cursor
tmh ingest --scan-cursor
tmh ingest --stdin --tool codex < log

# 偏好
tmh prefs list / set / suggestions

# 规范
tmh specs list
tmh specs show architecture/auth
tmh specs propose "标题" --delta delta.md
tmh specs proposals
tmh specs merge <id>
tmh specs withdraw <id>

# 记忆整合
tmh consolidation list
tmh consolidation show <id>
tmh consolidation accept <id>
tmh consolidation reject <id>
tmh consolidation scan
tmh consolidation stats

# 项目检测（调试用）
tmh detect                                         # 显示当前项目画像
tmh detect --match                                 # 显示匹配的规范

# Key / 管理
tmh keys list / create / revoke
tmh admin add-user / set-role / set-team-pref
```

------

## 23. 配置示例

```toml
[server]
host = "0.0.0.0"
port = 8000
secret_key = "your-secret"

[database]
path = "./data/team_memory.db"
wal_mode = true
busy_timeout_ms = 10000

[database.write_queue]
batch_size = 50
flush_interval_ms = 100

[storage]
specs_dir = "./data/specs"
memories_dir = "./data/memories"
chats_dir = "./data/chats"

[embedding]
provider = "gemini"                                # gemini / openai / onnx / openai_compatible
dimensions = 384
[embedding.gemini]
api_key = "AIza..."
model = "gemini-embedding-001"
[embedding.openai]
api_key = "sk-..."
model = "text-embedding-3-small"
[embedding.onnx_local]
model_name = "all-MiniLM-L6-v2"                   # 自动下载 ~25MB
# OpenAI-compatible 配置（Ollama/vLLM/TEI）
# [embedding.openai_compatible]
# base_url = "http://localhost:11434"
# model = "nomic-embed-text"
# api_key = ""

[llm]
provider = "gemini"                                # claude / gemini / none（none 时降级规则引擎）
[llm.claude]
api_key = "sk-ant-..."
model = "claude-haiku-4-5-20251001"
[llm.gemini]
api_key = "AIza..."
model = "gemini-2.5-flash"

[auth]
jwt_secret = "your-jwt-secret"
jwt_expire_minutes = 60
max_api_keys_per_user = 10

[mcp]
tool_set = "read_only"                             # V1.6: read_only | read_write | full_crud

[integration]
generate_agents_md = true
generate_slash_commands = true
tools = ["claude-code", "cursor"]

[ingest]
enabled = true
auto_extract = true
extract_preferences = true
max_chat_size_mb = 10

[preferences]
auto_suggest = true
suggestion_min_evidence = 3

[project_detection]
enabled = true
auto_match_specs = true
match_confidence_threshold = 0.7

[search]
engine = "hybrid"
semantic_weight = 0.7
keyword_weight = 0.3
candidate_multiplier = 3
score_normalization = "min_max"

[consolidation]
enabled = true
scan_schedule = "0 4 * * *"
scan_days = 30
cluster_threshold = 0.85
max_suggestions_per_scan = 20
auto_private = false
suggestion_retention_days = 30

[maintenance]
enabled = true
schedule = "0 3 * * *"
staleness_threshold_days = 180
auto_archive_after_stale_days = 30
duplicate_similarity_threshold = 0.92
audit_retention_days = 365
audit_export_before_clean = true                   # V1.1 回补：清理前导出到 JSON
file_integrity_check = true
orphan_cleanup_days = 7
specs_index_sync = true

[context]
layer0_token_budget = 1500
layer1_token_budget = 2000
default_search_mode = "team_wide"
inject_preferences = true
[context.cache]
layer0_ttl_seconds = 3600
layer1_ttl_seconds = 600

[events]
enabled = true
heartbeat_interval_seconds = 30
```

------

## 24. 技术选型总览

| 组件      | 选型                                     | 理由                                       |
| --------- | ---------------------------------------- | ------------------------------------------ |
| 语言      | Python 3.11+                             | 生态丰富                                   |
| HTTP      | FastAPI                                  | 异步 + SSE + OpenAPI                       |
| MCP       | 官方 Python SDK                          | V1.6: 最多 5 工具（全 CRUD）+ 双 Transport |
| 索引      | SQLite + sqlite-vec + **FTS5**           | 零运维 + 混合搜索                          |
| 文件      | 本地 FS (.md + .jsonl)                   | 人类可读、Git 友好                         |
| 嵌入      | Gemini/OpenAI/ONNX/**OpenAI-compatible** | 统一 384 维 + 兼容扩展                     |
| 智能      | Claude/Gemini/规则引擎                   | 可选增强                                   |
| 认证      | API Key(多Key) + JWT                     | 灵活安全                                   |
| 推送      | SSE                                      | 轻量原生                                   |
| 工具集成  | AGENTS.md + Slash Commands               | 全覆盖                                     |
| CLI       | Click                                    | 标准                                       |
| Dashboard | Jinja2 + HTMX                            | 零构建                                     |
| 图表      | Chart.js                                 | CDN 加载、轻量                             |
| 测试      | pytest + httpx                           | 异步测试                                   |
| 部署      | Docker Compose                           | 一键                                       |
| 包管理    | uv + PyPI                                | 快速安装                                   |

------

## 25. Scope 确认

### ✅ 包含

**核心架构**：HTTP API + MCP (V1.6: 全 CRUD) + Context Engine (L0/L1/L2)、双引擎存储 (SQLite 索引 + 文件原文)、分层上传 (Hook > Script > MCP)

**V1.5 新增**：混合搜索引擎（BM25 + 向量 Score Fusion + 后处理加权）、FTS5 全文索引、建议式记忆整合（语义聚类 + LLM 合并 + 人工确认）、OpenAI-Compatible Embedding Provider、合并建议 API + CLI + Dashboard、整合统计

**V1.6 新增**：三层均支持记忆 CRUD（权限配置控制）、MCP 全 CRUD 工具集（tool_set 配置）、MCP 操作权限矩阵、**MCP 双 Transport 支持（SSE + Streamable HTTP，解决 Chatbox 405 问题）**、**API 路径版本化（`/api/v1/\**`）**、完整项目开发实施图

**V1.6 回补**：MemoryFileStore 实现代码、一致性保证时序图、用户偏好详细分类、ChatAdapter 适配器代码、Cursor 特殊处理策略、各工具聊天数据现状、API Key scope 枚举、认证流程图、Provider 切换迁移流程、策展设计哲学、质量状态详细注释、PreferenceEngine 实现代码、健康检查端点详情、audit_export_before_clean 配置

**既有功能**：specs/ + proposals/（Layer 0 提案制）、项目接入（ProjectDetector / SpecMatcher / SpecDeduplicator / ContextSyncer）、AGENTS.md 通用生成 + Slash Commands + 5 客户端适配、多工具聊天捕获 + LLM 智能提取、用户习惯系统（三级优先级 + 自动建议）、Embedding/LLM Provider + RBAC + 审计、缓存 + 写入队列 + SSE + 版本历史、策展 + 自动维护 (11 项)、CLI + Dashboard + Docker

### ❌ 不包含 (V2+)

- OAuth 2.1 / 移动端 / 多团队 SaaS
- 知识图谱 / 实时协作 / 独立前端
- PostgreSQL + pgvector / Redis
- Local-first 云同步（团队 C/S 架构不适用，V2 用 PG + 边缘缓存）

------

## 附录 A: 全版本变更链

### V1.0 → V1.1

| 变更     | 内容                      |
| -------- | ------------------------- |
| 向量维度 | 768+零填充 → 384 统一截断 |
| API Key  | 单 Key → 多 Key + scope   |
| 缓存     | 无 → L0:1h / L1:10min     |
| 写入队列 | 无 → asyncio.Queue        |
| SSE      | 无 → 实现                 |
| 记忆版本 | 无 → memory_versions      |

### V1.1 → V1.2

| 变更     | 内容                       |
| -------- | -------------------------- |
| 存储     | SQLite 全量 → 双引擎       |
| 聊天捕获 | 无 → 多工具适配 + 智能提取 |
| 用户习惯 | 普通记忆 → 独立偏好系统    |
| MCP      | 3 → 4 (+get_detail)        |

### V1.2 → V1.3

| 变更           | V1.2           | V1.3                           |
| -------------- | -------------- | ------------------------------ |
| 上传策略       | MCP/HTTP 混合  | **三层降级 Hook>Script>MCP**   |
| MCP 工具       | 4 个           | **2 个（仅读取）**             |
| Token 开销     | ~800/会话      | **~400/会话**                  |
| Layer 0 管理   | PUT 覆盖       | **specs/ + proposals/ 提案制** |
| 工具指令       | 各工具单独适配 | **AGENTS.md 通用 + 专用**      |
| Slash Commands | 无             | **/tmh:store search propose**  |

### V1.3 → V1.4

| 变更     | V1.3 | V1.4                            |
| -------- | ---- | ------------------------------- |
| 项目检测 | 无   | **ProjectDetector 自动画像**    |
| 规范去重 | 无   | **SpecDeduplicator 语义去重**   |
| 冲突解决 | 无   | **overrides.json 持久化**       |
| 版本保鲜 | 无   | **ContextSyncer + 指纹 + SSE**  |
| 规范适用 | 无   | **spec_applicability 匹配规则** |
| Git Hook | 无   | **post-merge 自动 sync**        |
| 维护任务 | 8 项 | **9 项 (+specs_index_sync)**    |

### V1.4 → V1.5

| 变更               | V1.4                      | V1.5                                        |
| ------------------ | ------------------------- | ------------------------------------------- |
| **搜索引擎**       | 纯向量语义 + 后处理加权   | **BM25 + 向量 Score Fusion + 后处理加权**   |
| **全文索引**       | 无                        | **FTS5 虚拟表 + 触发器自动同步**            |
| **记忆整合**       | detect_duplicates 仅标记  | **建议式合并：聚类→LLM合并→人工确认**       |
| **Embedding 扩展** | Gemini/OpenAI/ONNX 三选一 | **+OpenAI-compatible (Ollama/vLLM/TEI)**    |
| **维护任务**       | 9 项                      | **11 项 (+scan_merge / clean_suggestions)** |

### V1.5 → V1.6

| #    | 变更              | V1.5                       | V1.6                                                   |
| ---- | ----------------- | -------------------------- | ------------------------------------------------------ |
| 1    | **MCP 工具集**    | 仅 2 读取工具              | **最多 5 工具（全 CRUD，tool_set 配置控制）**          |
| 2    | **三层 CRUD**     | Hook/Script 写入，MCP 只读 | **三层均支持增删改查，权限配置限制操作**               |
| 3    | **权限矩阵**      | 未覆盖 MCP 写入            | **MCP 操作 × API Key scope × RBAC 角色矩阵**           |
| 4    | **MCP Transport** | 仅 SSE transport           | **SSE + Streamable HTTP 双 transport**（兼容 Chatbox） |
| 5    | **API 版本化**    | `/api/**`                  | **`/api/v1/\**` 统一路径前缀**（预留多版本演进）       |
| 6    | **实施计划**      | 增量（基于 V1.4）          | **完整项目全周期开发实施图**                           |
| 7    | **回补内容**      | —                          | **12+ 项从 V1.1-V1.4 回补的缺失内容**                  |

------

## 附录 B: 完整项目开发实施计划

> V1.6 变更：从"增量实施"改为**覆盖整个项目开发阶段**的完整实施图。

```mermaid
gantt
    title TMH V1.6 完整开发实施计划
    dateFormat YYYY-MM-DD
    axisFormat %m/%d

    section Phase 0: 基础设施 (2w)
    项目脚手架 + CI/CD                    :p0a, 2025-03-01, 2d
    SQLite 数据模型 + 迁移框架            :p0b, after p0a, 3d
    FastAPI 骨架 + 认证中间件             :p0c, after p0b, 3d
    RBAC + API Key 多 Key 管理            :p0d, after p0c, 2d
    Docker Compose + .env 配置体系        :p0e, after p0d, 2d

    section Phase 1: 核心存储 (2w)
    Embedding Provider 抽象层             :p1a, after p0e, 3d
    MemoryFileStore 文件存储              :p1b, after p0e, 2d
    MemoryStore + 写入队列                :p1c, after p1a, 3d
    一致性保证（先文件后索引+补偿）       :p1d, after p1b, 2d
    记忆 CRUD API (HTTP)                  :p1e, after p1c, 3d
    记忆版本历史                          :p1f, after p1e, 2d

    section Phase 2: 搜索引擎 (2w)
    sqlite-vec 向量搜索                   :p2a, after p1e, 3d
    FTS5 虚拟表 + 触发器                  :p2b, after p2a, 2d
    HybridSearchEngine 实现               :p2c, after p2b, 3d
    Score Fusion + 归一化                 :p2d, after p2c, 2d
    搜索 API + breakdown 返回             :p2e, after p2d, 1d
    search_engine.py 单元测试             :p2f, after p2e, 2d

    section Phase 3: Context Engine (1.5w)
    Context Engine 三层组装               :p3a, after p2e, 3d
    缓存层（L0:1h / L1:10min）           :p3b, after p3a, 2d
    LLM Provider 摘要/评分/标签           :p3c, after p2a, 3d
    降级规则引擎                          :p3d, after p3c, 2d

    section Phase 4: 上传策略 (1.5w)
    Hook 自动回调（Claude Code）          :p4a, after p3a, 2d
    .tmh/upload.py 全 CRUD 脚本           :p4b, after p4a, 2d
    MCP Server 全 CRUD 工具               :p4c, after p4b, 3d
    tool_set 配置 + 权限校验              :p4d, after p4c, 2d
    Slash Commands                        :p4e, after p4d, 1d

    section Phase 5: 工具集成 (1.5w)
    AGENTS.md 生成器                      :p5a, after p4e, 3d
    5 客户端适配器                        :p5b, after p5a, 3d
    聊天适配器 + JSONL 格式               :p5c, after p5a, 3d
    聊天接收 + 智能提取                   :p5d, after p5c, 2d

    section Phase 6: 用户习惯 (1w)
    偏好引擎三级优先级                    :p6a, after p5d, 3d
    偏好自动学习 + 建议                   :p6b, after p6a, 2d
    偏好注入 AGENTS.md                    :p6c, after p6b, 1d

    section Phase 7: 规范管理 (1.5w)
    specs/ + proposals/ 存储              :p7a, after p6c, 2d
    提案生命周期 API                      :p7b, after p7a, 3d
    specs 版本指纹 + 索引同步             :p7c, after p7b, 2d

    section Phase 8: 项目接入 (1.5w)
    ProjectDetector 自动画像              :p8a, after p7c, 3d
    SpecMatcher + SpecDeduplicator        :p8b, after p8a, 3d
    ContextSyncer 版本保鲜                :p8c, after p8b, 2d
    overrides.json 冲突解决               :p8d, after p8c, 2d

    section Phase 9: 记忆整合 (2w)
    MemoryConsolidator 语义聚类           :p9a, after p8d, 3d
    LLM 合并建议生成                      :p9b, after p9a, 3d
    merge_suggestions 表 + 迁移           :p9c, after p9a, 1d
    整合 API (7 端点)                     :p9d, after p9b, 3d
    私有记忆自动整合                      :p9e, after p9d, 2d
    整合维护任务 (2 项)                   :p9f, after p9e, 1d

    section Phase 10: 知识策展 (1w)
    质量生命周期状态机                    :p10a, after p9f, 2d
    自动维护任务 (11 项)                  :p10b, after p10a, 3d
    SSE 实时推送 (8 事件)                 :p10c, after p10b, 2d

    section Phase 11: Embedding 扩展 (1w)
    OpenAICompatibleProvider              :p11a, after p10c, 2d
    Provider 切换迁移工具                 :p11b, after p11a, 2d
    配置 + 文档                           :p11c, after p11b, 1d

    section Phase 12: CLI + Dashboard (2w)
    tmh CLI 全命令实现                    :p12a, after p11c, 5d
    Web Dashboard (Jinja2+HTMX)           :p12b, after p12a, 5d
    Dashboard 整合页面                    :p12c, after p12b, 2d

    section Phase 13: 测试 + 文档 + 部署 (2w)
    单元测试（核心模块）                  :p13a, after p12c, 4d
    集成测试（端到端流程）                :p13b, after p13a, 3d
    文档（5 篇）                          :p13c, after p13b, 3d
    配置模板 + Docker 镜像                :p13d, after p13c, 2d
```

------

## 附录 C: 设计决策记录

### 为什么选择 Score Fusion 而不是 Re-ranking？

| 方案                       | 优点                           | 缺点                     | TMH 适用性                    |
| -------------------------- | ------------------------------ | ------------------------ | ----------------------------- |
| **Score Fusion（选择）**   | 实现简单、无额外依赖、权重可配 | 两路分数分布不同需归一化 | ✅ SQLite 原生支持，零额外成本 |
| Re-ranking (Cross-encoder) | 精度更高                       | 需要额外模型、增加延迟   | ❌ 团队场景下延迟敏感          |
| Reciprocal Rank Fusion     | 不需要归一化                   | 忽略了分数幅度信息       | ⚠️ 可作为备选                  |

### 为什么记忆整合不全自动？

团队场景下，记忆合并涉及：归属问题（多人记忆归谁）、质量责任（合并后影响全团队）、信息丢失风险（LLM 可能遗漏细节）。私有记忆可自动，团队记忆需人工确认。

### 为什么不引入 Local-first 云同步？

TMH 是 C/S 架构的团队服务，不是个人工具。团队成员的记忆必须经过服务端才能被他人看到，"Local-first" 不适用。V2 SaaS 阶段的解决方案是 PostgreSQL + 边缘缓存。

### V1.6: 为什么三层都支持 CRUD？

V1.3-V1.5 中 MCP 仅支持读取，写入只走 Hook/Script。但 Chatbox 等**纯 MCP 工具**无法使用 Hook 或 Shell，导致用户只能创建记忆而无法更新/删除。V1.6 通过 `mcp.tool_set` 配置和权限矩阵解决这一问题，同时保持对有 Hook/Script 的工具推荐使用零 token 方案。

### V1.6: 为什么需要双 MCP Transport？

MCP 规范定义了两种 HTTP-based transport：**旧版 SSE transport**（`GET /sse` + `POST /messages`）和**新版 Streamable HTTP transport**（单一 `POST /mcp`）。不同客户端实现不同：

| 问题维度       | SSE Transport                   | Streamable HTTP Transport |
| -------------- | ------------------------------- | ------------------------- |
| 连接方式       | 长连接 SSE 事件流               | 标准 HTTP 请求/响应       |
| 支持的客户端   | Claude Code、Cursor 等          | Chatbox 等新版客户端      |
| 服务端复杂度   | 需维护长连接                    | 无状态，更简单            |
| Chatbox 兼容性 | ❌ 返回 `405 Method Not Allowed` | ✅ 正常工作                |

Chatbox 仅实现了 Streamable HTTP transport，若 TMH 只暴露 SSE 端点会导致 Chatbox 无法连接。因此 TMH 必须**同时支持两种 transport**，默认双启用。

### V1.6: 为什么 API 路径加 `/v1/` 前缀？

所有 HTTP API 路径从 `/api/**` 统一为 `/api/v1/**`，主要考虑：

1. **版本演进**：V2 SaaS 阶段可能需要不兼容的 API 变更，`/api/v2/**` 可与 `/api/v1/**` 并行运行
2. **行业标准**：RESTful API 版本化是普遍最佳实践
3. **客户端兼容**：版本化路径让客户端可以明确绑定 API 版本，避免升级时意外破坏

------

## 附录 D: 开发流程闭环验证

> 以下模拟一个**完整的 TMH 使用闭环**，验证所有核心功能路径是否覆盖。

```mermaid
flowchart TD
    subgraph Setup["1️⃣ 团队初始化"]
        S1["admin 部署 TMH (Docker)"] --> S2["admin 创建团队 + 邀请成员"]
        S2 --> S3["admin 上传团队规范到 specs/"]
        S3 --> S4["成员各自创建 API Key"]
    end

    subgraph Init["2️⃣ 项目接入"]
        S4 --> I1["开发者执行 tmh init"]
        I1 --> I2["ProjectDetector 检测项目画像"]
        I2 --> I3["SpecMatcher 匹配适用规范"]
        I3 --> I4["SpecDeduplicator 语义去重"]
        I4 --> I5["处理冲突 → overrides.json"]
        I5 --> I6["生成 AGENTS.md + Hook + .tmh/"]
    end

    subgraph Daily["3️⃣ 日常开发"]
        I6 --> D1["AI 工具读取 AGENTS.md (L0/L1)"]
        D1 --> D2["开发者与 AI 对话"]
        D2 --> D3["对话结束 → Hook 自动上传聊天"]
        D3 --> D4["LLM 智能提取记忆"]
        D4 --> D5["记忆写入 (文件+索引+向量+FTS5)"]
        D5 --> D6["SSE 推送 memory_created"]
    end

    subgraph Search["4️⃣ 记忆检索"]
        D6 --> Q1["AI 工具 MCP search_memory"]
        Q1 --> Q2["混合搜索: BM25+向量 Fusion"]
        Q2 --> Q3["后处理加权 (项目/时间/质量)"]
        Q3 --> Q4["返回结果 + breakdown"]
        Q4 --> Q5["get_memory_detail 获取原文"]
    end

    subgraph CRUD["5️⃣ 记忆管理"]
        Q5 --> C1["通过 Script/MCP 更新记忆"]
        C1 --> C2["记忆版本历史记录"]
        C2 --> C3["通过 Script/MCP 删除记忆 (admin)"]
    end

    subgraph Specs["6️⃣ 规范演进"]
        C3 --> SP1["member 发起 proposal"]
        SP1 --> SP2["maintainer 审核"]
        SP2 --> SP3["合并到 specs/"]
        SP3 --> SP4["ContextSyncer 版本保鲜"]
        SP4 --> SP5["各项目 AGENTS.md 自动更新"]
    end

    subgraph Curation["7️⃣ 知识策展"]
        SP5 --> CU1["maintainer 标记 verified/pinned"]
        CU1 --> CU2["自动维护: 去重/过时/归档"]
        CU2 --> CU3["记忆整合: 聚类→建议→人工确认→合并"]
        CU3 --> CU4["知识库瘦身, 检索质量提升"]
    end

    subgraph Pref["8️⃣ 偏好学习"]
        CU4 --> PR1["LLM 从聊天识别偏好模式"]
        PR1 --> PR2["生成偏好建议"]
        PR2 --> PR3["用户确认 → 写入偏好"]
        PR3 --> PR4["下次 Context 组装注入偏好"]
        PR4 --> D1
    end

    style Setup fill:#e3f2fd,stroke:#1565c0
    style Init fill:#e8f5e9,stroke:#2e7d32
    style Daily fill:#fff3e0,stroke:#e65100
    style Search fill:#f3e5f5,stroke:#7b1fa2
    style CRUD fill:#ffcdd2,stroke:#c62828
    style Specs fill:#e0f7fa,stroke:#00695c
    style Curation fill:#fce4ec,stroke:#880e4f
    style Pref fill:#f1f8e9,stroke:#33691e
```

**闭环验证结果**：

| 步骤 | 核心路径                            | 涉及模块                                  | 是否闭环 |
| ---- | ----------------------------------- | ----------------------------------------- | -------- |
| 1    | 团队初始化 → 规范上传               | Docker + RBAC + specs/                    | ✅        |
| 2    | 项目接入 → 自动检测 → 生成指令文件  | ProjectDetector → SpecMatcher → AGENTS.md | ✅        |
| 3    | 日常开发 → 聊天自动捕获 → 记忆写入  | Hook → ChatAdapter → MemoryStore          | ✅        |
| 4    | 记忆检索 → 混合搜索 → 获取原文      | HybridSearchEngine → MCP                  | ✅        |
| 5    | 记忆 CRUD → 更新/删除 → 版本追溯    | Script/MCP → RBAC → memory_versions       | ✅        |
| 6    | 规范演进 → 提案→审核→合并→同步      | proposals/ → ContextSyncer → AGENTS.md    | ✅        |
| 7    | 知识策展 → 自动维护 → 记忆整合      | Curation → MemoryConsolidator             | ✅        |
| 8    | 偏好学习 → 建议→确认→注入→反馈到 AI | PreferenceEngine → AGENTS.md → AI 对话    | ✅        |

**所有路径形成闭环**：从初始化 → 日常使用 → 知识积累 → 知识整理 → 偏好优化 → 回到日常使用。每个环节都有明确的输入/输出和触发机制，无断点。

------

> xiaoc, Happy coding! 🚀