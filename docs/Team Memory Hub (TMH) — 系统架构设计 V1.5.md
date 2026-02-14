# Team Memory Hub (TMH) — 系统架构设计 V1.5

> 面向开发团队的集体记忆分发系统 基于 **SQLite 索引 + 文件存储** 双引擎架构，**分层上传 + 预注入读取** 极致 token 优化 V1.5 新增：**混合搜索引擎（BM25 + 向量 Score Fusion）**、**建议式记忆整合**、**Embedding 兼容性扩展**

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
| MCP          | **仅保留 2 个读取工具**                             | 写入全部走 Hook/Script，定义开销 ~800→~400 tokens        |
| **搜索**     | **V1.5: BM25 + 向量 Score Fusion**                  | **双引擎融合，精确术语 + 语义相似双重命中**              |
| 规范管理     | **specs/ + proposals/ 双目录**                      | 借鉴 OpenSpec，Layer 0 变更可 review                     |
| 项目接入     | **自动检测 + 语义去重 + 版本保鲜**                  | 新/旧项目无痛落地                                        |
| **记忆整合** | **V1.5: 建议式合并 + 人工确认**                     | **语义压缩减少冗余，团队场景需人工把关**                 |
| 工具集成     | **AGENTS.md 通用 + 工具专用文件**                   | 一套规范覆盖所有 AI 工具                                 |
| 嵌入         | Gemini / OpenAI / 本地 ONNX / **OpenAI-compatible** | 统一 384 维，**V1.5: 兼容 Ollama/vLLM/TEI**              |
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
        MCP[MCP Server<br/>仅 2 读取工具]~~~
        SSE[SSE 事件流]
    end

    subgraph Core["核心引擎层"]
        CE[Context Engine<br/>分层 L0/L1/L2]~~~
        SE["Search Engine<br/>V1.5: BM25+向量 Fusion"]~~~
        MS[Memory Store<br/>写入队列]~~~
        CUR[Curation<br/>策展+维护]~~~
        CONSOL["V1.5: 记忆整合<br/>建议式合并"]~~~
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
```

------

## 2. 分层上传策略

### 2.1 设计动机

MCP 工具定义在每次 AI 会话中都会注入，即使本次对话不需要记忆操作。4 个工具 ~800 tokens，100 次对话 = 80K tokens 浪费。

**解决方案**：写入（上传）和读取（搜索）彻底分离——写入走零 token 通道，MCP 仅保留读取。

```mermaid
flowchart TD
    subgraph Write["写入侧：三层降级（零 token 优先）"]
        T1["🥇 Tier 1: Hook 自动回调<br/>零 token / 完全静默<br/>Claude Code · OpenCode"]
        T2["🥈 Tier 2: Python 脚本<br/>~100 tokens/次 (bash 调用)<br/>Cursor · Codex · 任何有 shell 的工具"]
        T3["🥉 Tier 3: MCP store_memory<br/>~200 tokens/次 + 定义常驻<br/>仅 Chatbox 等纯 MCP 工具"]
        T1 -->|"Hook 不可用"| T2
        T2 -->|"无 shell"| T3
    end

    subgraph Read["读取侧：预注入 + 按需 MCP"]
        R1["Layer 0/1: AGENTS.md 文件预注入<br/>零 MCP token"]~~~
        R2["Layer 2: MCP 按需搜索<br/>仅 2 工具 ~400 tokens 定义<br/>search_memory + get_memory_detail"]
    end

    style T1 fill:#4caf50,color:#fff
    style T2 fill:#2196f3,color:#fff
    style T3 fill:#ff9800,color:#fff
    style R1 fill:#4caf50,color:#fff
```

### 2.2 Token 成本对比

| 方案                    | 工具定义/会话 | 每次调用    | 100 次对话总成本 |
| ----------------------- | ------------- | ----------- | ---------------- |
| V1.2: MCP 4 工具        | ~800 tokens   | ~200/次     | 80K + 调用       |
| **V1.3: Tier 1 Hook**   | **0**         | **0**       | **0**            |
| **V1.3: Tier 2 Script** | **0**         | **~100**    | **按需**         |
| **V1.3: MCP 仅 2 读取** | **~400**      | **~200/次** | **40K + 调用**   |

### 2.3 Tier 1：Hook 自动回调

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
    Hook->>TMH: POST /api/chats/ingest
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
        httpx.post(f"{server}/api/chats/ingest",
            json={"tool_name": "claude-code", "raw_data": session},
            headers={"Authorization": f"Bearer {key}"}, timeout=15)
    except Exception:
        pass  # 静默失败

if __name__ == "__main__":
    main()
```

### 2.4 Tier 2：Python 脚本

```python
#!/usr/bin/env python3
"""
.tmh/upload.py — agent 通过 bash 调用
  python .tmh/upload.py store "JWT 采用滑动窗口" --scope team --category decision --tags jwt,auth
  python .tmh/upload.py chat --file session.json --tool cursor
  python .tmh/upload.py propose "迁移JWT v2" --desc "理由" --delta-file delta.md
"""
import argparse, json, os, sys, httpx

SERVER = os.environ.get("TMH_SERVER", "http://localhost:8000")
KEY = os.environ.get("TMH_INGEST_KEY", "")
HEADERS = {"Authorization": f"Bearer {KEY}"} if KEY else {}

def store(content, scope="team", category="general", tags=None):
    r = httpx.post(f"{SERVER}/api/memories",
        json={"content": content, "scope": scope,
              "category": category, "tags": tags or []},
        headers=HEADERS, timeout=10)
    print(f"✅ stored: {r.json().get('id','?')}")

def upload_chat(data, tool):
    r = httpx.post(f"{SERVER}/api/chats/ingest",
        json={"tool_name": tool, "raw_data": json.loads(data)},
        headers=HEADERS, timeout=30)
    print(f"✅ {r.json().get('memories_created',0)} memories extracted")

def propose(title, desc, delta):
    r = httpx.post(f"{SERVER}/api/specs/proposals",
        json={"title": title, "description": desc, "spec_delta": delta},
        headers=HEADERS, timeout=10)
    print(f"✅ proposal: {r.json().get('id','?')}")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("store"); s.add_argument("content")
    s.add_argument("--scope", default="team"); s.add_argument("--category", default="general")
    s.add_argument("--tags", default="")
    c = sub.add_parser("chat"); c.add_argument("--file", default=None)
    c.add_argument("--stdin", action="store_true"); c.add_argument("--tool", default="claude-code")
    pr = sub.add_parser("propose"); pr.add_argument("title"); pr.add_argument("--desc", default="")
    pr.add_argument("--delta-file", required=True)
    args = p.parse_args()
    if args.cmd == "store":
        tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else []
        store(args.content, args.scope, args.category, tags)
    elif args.cmd == "chat":
        data = sys.stdin.read() if args.stdin else open(args.file).read()
        upload_chat(data, args.tool)
    elif args.cmd == "propose":
        propose(args.title, args.desc, open(args.delta_file).read())
```

### 2.5 各工具上传策略

| 工具        | Tier 1 Hook    | Tier 2 Script | Tier 3 MCP | 推荐                      |
| ----------- | -------------- | ------------- | ---------- | ------------------------- |
| Claude Code | ✅ Stop Hook    | ✅ bash        | ✅          | **Hook**                  |
| OpenCode    | ✅ onSessionEnd | ✅ bash        | ✅          | **Hook**                  |
| Cursor      | ❌              | ✅ bash        | ✅          | **Script + .cursorrules** |
| Codex       | ❌              | ✅ 管道重定向  | ❌          | **Script**                |
| Chatbox     | ❌              | ❌             | ✅          | **MCP**                   |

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
    CMP --> R3["📥 TMH 独有<br/>→ 注入"]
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
flowchart TD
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

------

## 6. 混合搜索引擎（V1.5 核心变更）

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
-- V1.5 新增：FTS5 全文搜索索引
CREATE VIRTUAL TABLE memories_fts USING fts5(
    summary,                           -- 摘要文本
    tags,                              -- 标签（空格分隔）
    content='memories',                -- 关联到 memories 表
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'  -- Unicode 分词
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
    """V1.5 混合搜索引擎"""

    def __init__(self, db: Database, embedding_provider: EmbeddingProvider):
        self.db = db
        self.embedding = embedding_provider

        # 融合权重（可通过配置调整）
        self.semantic_weight = 0.7    # α: 语义相似度
        self.keyword_weight = 0.3     # β: BM25 关键词

    async def search(
        self,
        query: str,
        scope: str = "team_wide",
        category: str | None = None,
        project_id: str | None = None,
        limit: int = 10,
        include_archived: bool = False,
    ) -> list[SearchResult]:
        """
        混合搜索：BM25 + 向量 Score Fusion + 后处理加权。

        三层评分：
          第一层：双引擎融合  raw = α×semantic + β×bm25
          第二层：上下文加权  raw × project_boost × time_decay × quality_boost
          第三层：截断排序    top-K 返回
        """

        # ---- 第一层：双引擎并行检索 ----

        # 路径 A: 向量语义搜索
        query_embedding = await self.embedding.embed(query)
        vec_results = await self._vector_search(
            query_embedding, scope, category, limit=limit * 3  # 取 3 倍候选
        )

        # 路径 B: BM25 关键词搜索
        bm25_results = await self._bm25_search(
            query, scope, category, limit=limit * 3
        )

        # 分数归一化（min-max 到 0-1）
        vec_scores = self._normalize_scores(
            {r.id: r.score for r in vec_results}
        )
        bm25_scores = self._normalize_scores(
            {r.id: r.score for r in bm25_results}
        )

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

            final_score = self._apply_context_boost(
                raw_score, memory, project_id
            )
            scored_results.append(SearchResult(
                id=mid,
                summary=memory.summary,
                score=final_score,
                raw_fusion_score=raw_score,
                vec_score=vec_scores.get(mid, 0.0),
                bm25_score=bm25_scores.get(mid, 0.0),
                metadata=memory,
            ))

        # ---- 第三层：排序截断 ----

        scored_results.sort(key=lambda r: r.score, reverse=True)
        return scored_results[:limit]

    def _apply_context_boost(
        self, raw_score: float, memory, project_id: str | None
    ) -> float:
        """TMH 特有的上下文加权 — V1.4 保留"""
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

    async def _vector_search(self, embedding, scope, category, limit):
        """sqlite-vec KNN 搜索"""
        sql = """
            SELECT m.id, m.summary, m.project_id, m.quality,
                   m.created_at, m.scope, m.category,
                   vec_distance_cosine(e.embedding, ?) as distance
            FROM memory_embeddings e
            JOIN memories m ON m.id = e.memory_id
            WHERE m.scope IN ({scope_filter})
            ORDER BY distance ASC
            LIMIT ?
        """
        # distance → similarity: 1 - distance
        ...

    async def _bm25_search(self, query, scope, category, limit):
        """FTS5 BM25 搜索"""
        sql = """
            SELECT m.id, m.summary, m.project_id, m.quality,
                   m.created_at, m.scope, m.category,
                   memories_fts.rank as bm25_rank
            FROM memories_fts
            JOIN memories m ON m.rowid = memories_fts.rowid
            WHERE memories_fts MATCH ?
              AND m.scope IN ({scope_filter})
            ORDER BY bm25_rank
            LIMIT ?
        """
        ...

    @staticmethod
    def _normalize_scores(scores: dict[str, float]) -> dict[str, float]:
        """Min-max 归一化到 [0, 1]"""
        if not scores:
            return {}
        values = list(scores.values())
        min_v, max_v = min(values), max(values)
        if max_v == min_v:
            return {k: 1.0 for k in scores}
        return {k: (v - min_v) / (max_v - min_v) for k, v in scores.items()}
```

### 6.5 搜索效果对比

| 查询                   | V1.4 纯向量                        | V1.5 混合搜索                          |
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
    """V1.5 搜索结果 — 包含各路分数便于调试"""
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
        "fusion": 0.85,
        "vec": 0.78,
        "bm25": 0.95,
        "project_boost": 1.20,
        "time_boost": 1.10,
        "quality_boost": 1.0
      }
    }
  ]
}
```

### 6.7 配置项

```toml
[search]
engine = "hybrid"                          # hybrid | vector_only | bm25_only
semantic_weight = 0.7                      # α: 向量语义权重
keyword_weight = 0.3                       # β: BM25 关键词权重
candidate_multiplier = 3                   # 候选集倍数（limit × N）
score_normalization = "min_max"            # min_max | z_score
```

------

## 7. 建议式记忆整合（V1.5 新增模块）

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
flowchart TD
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
    """V1.5 记忆整合引擎"""

    # 分级相似度阈值
    CLUSTER_THRESHOLD = 0.85   # 候选合并（比去重的 0.92 低）
    DUPLICATE_THRESHOLD = 0.92 # V1.4 去重（保持不变）

    async def detect_merge_candidates(
        self, team_id: str, days: int = 30
    ) -> list[MergeGroup]:
        """
        扫描近 N 天的记忆，发现可合并的语义聚类。

        算法：
        1. 取近 N 天所有非 archived 记忆的向量
        2. 贪心聚类：对每条记忆，找出与其相似度 > CLUSTER_THRESHOLD 的所有记忆
        3. 合并重叠的聚类
        4. 过滤：每组至少 2 条，且至少 1 条来自同一 category
        """
        recent_memories = await self._get_recent_memories(team_id, days)

        # 贪心聚类
        clusters = []
        visited = set()
        for mem in recent_memories:
            if mem.id in visited:
                continue
            neighbors = await self._find_similar(
                mem, recent_memories, self.CLUSTER_THRESHOLD
            )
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

    async def generate_merge_suggestion(
        self, group: MergeGroup, llm: LLMProvider
    ) -> MergeSuggestion:
        """LLM 生成合并建议"""

        # 加载所有原文
        originals = []
        for mem in group.memories:
            content = await self._load_content(mem.file_path)
            originals.append(f"[{mem.id}] {content}")

        prompt = f"""以下 {len(originals)} 条团队记忆内容高度相似，请合并为一条。

要求：
1. 保留所有独特信息，不丢失任何关键细节
2. 合并后的内容应该比原始内容更精炼、结构更清晰
3. 保留最新的信息版本（如有冲突以最近的为准）
4. 输出合并后的完整 Markdown 内容
5. 在末尾列出合并来源 ID

原始记忆：
{"---".join(originals)}
"""
        merged_content = await llm.generate(prompt)

        # 自动推断合并后的元数据
        merged_tags = list(set(
            tag for mem in group.memories for tag in mem.tags
        ))
        best_category = max(
            set(m.category for m in group.memories),
            key=lambda c: sum(1 for m in group.memories if m.category == c)
        )

        return MergeSuggestion(
            group=group,
            merged_content=merged_content,
            merged_tags=merged_tags,
            merged_category=best_category,
            original_ids=[m.id for m in group.memories],
            confidence=group.avg_similarity,
        )

    async def execute_merge(
        self, suggestion_id: str, reviewer_id: str,
        final_content: str | None = None
    ) -> str:
        """
        执行合并（需 maintainer+ 权限）

        1. 创建新合并记忆（.md + SQLite 索引）
        2. 原始记忆全部标记为 archived（不删除）
        3. 原始记忆增加 merged_into 字段指向新记忆
        4. 推送 context_updated 事件
        """
        suggestion = await self._get_suggestion(suggestion_id)
        content = final_content or suggestion.merged_content

        # 创建新记忆
        new_memory_id = await self.memory_store.create(
            content=content,
            scope=suggestion.group.scope,
            category=suggestion.merged_category,
            tags=suggestion.merged_tags,
            owner_id=reviewer_id,
            metadata={"merged_from": suggestion.original_ids},
        )

        # 归档原始记忆
        for original_id in suggestion.original_ids:
            await self.memory_store.update_quality(
                original_id, quality="archived",
                metadata={"merged_into": new_memory_id}
            )

        # 更新建议状态
        await self._update_suggestion_status(
            suggestion_id, "accepted", reviewer_id
        )

        # 推送事件
        await self.event_bus.publish("memory_merged", {
            "new_id": new_memory_id,
            "merged_from": suggestion.original_ids,
            "reviewer": reviewer_id,
        })

        return new_memory_id
```

### 7.4 私有记忆自动整合

scope=private 的记忆只影响本人，可以在用户授权后自动执行合并：

```python
async def auto_consolidate_private(self, user_id: str):
    """
    私有记忆自动整合 — 无需人工确认。
    用户可在偏好中开启：auto_consolidate_private = true
    """
    groups = await self.detect_merge_candidates(
        team_id=None, user_id=user_id, scope="private", days=60
    )
    for group in groups:
        if group.avg_similarity > self.DUPLICATE_THRESHOLD:
            # 高度重复 → 直接合并
            suggestion = await self.generate_merge_suggestion(group, self.llm)
            await self.execute_merge(
                suggestion.id, reviewer_id=user_id
            )
        else:
            # 中度相似 → 仍然生成建议，走个人 Dashboard
            await self.generate_merge_suggestion(group, self.llm)
```

### 7.5 数据模型

```sql
-- V1.5 新增：合并建议表
CREATE TABLE merge_suggestions (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL,
    original_ids TEXT NOT NULL,           -- JSON 数组: ["mem_xxx", "mem_yyy"]
    merged_content TEXT NOT NULL,         -- LLM 生成的合并内容
    merged_tags TEXT DEFAULT '[]',
    merged_category TEXT,
    scope TEXT NOT NULL,                  -- team / private
    avg_similarity REAL NOT NULL,         -- 组内平均相似度
    confidence REAL NOT NULL,             -- 合并置信度
    status TEXT DEFAULT 'pending',        -- pending / accepted / rejected / dismissed
    reviewed_by TEXT,
    reviewed_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

CREATE INDEX idx_msug_team ON merge_suggestions(team_id, status);
CREATE INDEX idx_msug_created ON merge_suggestions(created_at DESC);

-- V1.5 新增：memories 表增加 merged_into 字段
-- （通过 ALTER TABLE 迁移）
ALTER TABLE memories ADD COLUMN merged_into TEXT;  -- 指向合并后的新记忆 ID
```

### 7.6 API 端点

| 端点                                              | 说明                      | 权限        |
| ------------------------------------------------- | ------------------------- | ----------- |
| `GET /api/consolidation/suggestions`              | 合并建议列表              | maintainer+ |
| `GET /api/consolidation/suggestions/:id`          | 建议详情（含原文对比）    | maintainer+ |
| `POST /api/consolidation/suggestions/:id/accept`  | 接受合并                  | maintainer+ |
| `POST /api/consolidation/suggestions/:id/reject`  | 拒绝合并                  | maintainer+ |
| `POST /api/consolidation/suggestions/:id/dismiss` | 忽略（不再提示）          | maintainer+ |
| `POST /api/consolidation/scan`                    | 手动触发扫描              | admin       |
| `GET /api/consolidation/stats`                    | 整合统计（合并数/节省量） | member+     |

### 7.7 Dashboard 整合视图

```mermaid
flowchart TD
    subgraph Dashboard["Dashboard 合并建议页"]
        HEADER["📊 整合概览<br/>待处理: 5 | 本月已合并: 12 | 记忆瘦身: 23%"]
        HEADER --> LIST["建议列表"]

        LIST --> CARD1["🔗 合并建议 #1<br/>3 条 JWT 相关记忆 → 1 条<br/>相似度: 0.89 | 类别: decision"]
        LIST --> CARD2["🔗 合并建议 #2<br/>2 条 FastAPI 路由记忆 → 1 条<br/>相似度: 0.87 | 类别: experience"]

        CARD1 --> DETAIL["详情视图"]
        DETAIL --> DIFF["左: 原始 3 条 | 右: 合并预览"]
        DIFF --> ACTIONS["✅ 接受 | ✏️ 编辑后接受 | ❌ 拒绝"]
    end
```

### 7.8 配置项

```toml
[consolidation]
enabled = true
scan_schedule = "0 4 * * *"               # 每日凌晨 4 点（在维护任务之后）
scan_days = 30                             # 扫描近 N 天
cluster_threshold = 0.85                   # 聚类阈值
max_suggestions_per_scan = 20              # 每次最多生成 N 条建议
auto_private = false                       # 是否自动合并私有记忆（用户可覆盖）
suggestion_retention_days = 30             # 未处理建议保留天数
```

------

## 8. 双引擎存储架构

### 8.1 存储分层

| 数据类型          | 特征                | 存储                 |
| ----------------- | ------------------- | -------------------- |
| 记忆摘要 + 元数据 | 结构化、高频查询    | SQLite               |
| 向量索引 (384 维) | 高频搜索            | SQLite (sqlite-vec)  |
| **全文索引**      | **V1.5: BM25 搜索** | **SQLite (FTS5)**    |
| 用户偏好          | 结构化 KV、秒级响应 | SQLite               |
| RBAC / 审计 / Key | 事务性              | SQLite               |
| 规范提案状态      | 事务性              | SQLite               |
| **合并建议**      | **V1.5: 新增**      | **SQLite**           |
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
merged_from: [mem_x1, mem_x2, mem_x3]     # V1.5: 合并来源（如适用）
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

### 8.3 一致性保证

先写文件 → 再写索引 → 失败则补偿删除文件。定期维护任务执行 SHA256 文件巡检 + 孤儿文件清理。V1.5 新增 FTS5 索引通过触发器自动与 memories 表同步。

------

## 9. 用户习惯系统

### 9.1 三级优先级

```mermaid
flowchart TD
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

### 9.2 偏好自动学习

LLM 从聊天中识别偏好模式，存入 `preference_suggestions` 表，**不自动写入**，需用户确认。

### 9.3 V1.5 新增偏好项

```toml
# 用户可在偏好中控制的新配置
auto_consolidate_private = true    # 是否自动合并个人私有记忆
search_engine = "hybrid"           # hybrid / vector_only（个人覆盖全局配置）
```

------

## 10. 多工具聊天捕获

### 10.1 统一格式

```mermaid
graph LR
    R1[Claude Code] & R2[Cursor] & R3[OpenCode] & R4[Chatbox] & R5[Codex]
    R1 & R2 & R3 & R4 & R5 --> A["ChatAdapter 适配层"]
    A --> J["TMH Chat JSONL"]
```

### 10.2 各工具捕获

| 工具        | 方式                                     | Tier |
| ----------- | ---------------------------------------- | ---- |
| Claude Code | Hook Stop                                | 1    |
| OpenCode    | Plugin onSessionEnd                      | 1    |
| Cursor      | .cursorrules 指示 AI / 手动 `tmh ingest` | 2    |
| Codex       | `codex ... | tmh ingest --stdin`         | 2    |
| Chatbox     | MCP Resource                             | 3    |

### 10.3 智能提取

LLM 提取（决策/经验/规范/bug），降级规则引擎（关键词+正则）。一次聊天 → 0-N 条记忆。

------

## 11. Embedding Provider（V1.5 扩展）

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
    class OpenAICompatibleProvider { "V1.5: 通用 API 适配" }

    EmbeddingProvider <|-- GeminiProvider
    EmbeddingProvider <|-- OpenAIProvider
    EmbeddingProvider <|-- ONNXLocalProvider
    EmbeddingProvider <|-- OpenAICompatibleProvider
```

### 11.2 V1.5 新增：OpenAI-Compatible Provider

许多本地推理框架（Ollama、vLLM、TEI、LocalAI）都提供 OpenAI-compatible embedding API。TMH 新增通用适配器，通过配置 `base_url` 即可接入：

```python
class OpenAICompatibleProvider(EmbeddingProvider):
    """
    V1.5: 通用 OpenAI-compatible embedding 适配器。
    支持 Ollama, vLLM, TEI, LocalAI 等任何兼容 OpenAI API 的服务。
    """

    def __init__(self, base_url: str, model: str, api_key: str = "",
                 dimensions: int | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.native_dimensions = dimensions  # 如果原生维度未知，首次调用时探测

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

        # 统一截断/填充到 384 维
        return [self._normalize_dimensions(e) for e in embeddings]

    def _normalize_dimensions(self, embedding: list[float]) -> list[float]:
        if len(embedding) >= self.TARGET_DIMENSIONS:
            return embedding[:self.TARGET_DIMENSIONS]
        return embedding + [0.0] * (self.TARGET_DIMENSIONS - len(embedding))
```

### 11.3 配置示例

```toml
# 使用 Ollama 本地服务
[embedding]
provider = "openai_compatible"
dimensions = 384
[embedding.openai_compatible]
base_url = "http://localhost:11434"
model = "nomic-embed-text"
api_key = ""                               # Ollama 无需 key

# 使用 vLLM 服务
[embedding]
provider = "openai_compatible"
dimensions = 384
[embedding.openai_compatible]
base_url = "http://gpu-server:8000"
model = "BAAI/bge-base-en-v1.5"
api_key = "token-xxx"

# 使用 HuggingFace TEI
[embedding]
provider = "openai_compatible"
dimensions = 384
[embedding.openai_compatible]
base_url = "http://localhost:8080"
model = "BAAI/bge-base-en-v1.5"
```

嵌入输入是 `summary`（摘要），不是原文。切换 Provider 后使用 `migrate_embeddings` 任务增量重建向量。

### 11.4 LLM Provider

Claude / Gemini / 规则引擎。用途：摘要、质量评分、标签、提取、偏好识别、去重、过时检测、**V1.5: 合并建议生成**。

------

## 12. 权限与角色 (RBAC)

| 操作                | admin  | maintainer | member | viewer |
| ------------------- | ------ | ---------- | ------ | ------ |
| 读取 team 记忆      | ✅      | ✅          | ✅      | ✅      |
| 写入 team 记忆      | ✅      | ✅          | ✅      | ❌      |
| 写入 Layer 0 (直接) | ✅      | ✅          | ❌      | ❌      |
| 创建规范提案        | ✅      | ✅          | ✅      | ❌      |
| 合并规范提案        | ✅      | ✅          | ❌      | ❌      |
| 标记 verified       | ✅      | ✅          | ❌      | ❌      |
| **处理合并建议**    | ✅      | ✅          | ❌      | ❌      |
| 删除任意记忆        | ✅      | ❌          | ❌      | ❌      |
| 管理用户/角色       | ✅      | ❌          | ❌      | ❌      |
| 设置团队默认偏好    | ✅      | ✅          | ❌      | ❌      |
| 私有记忆/偏好       | 仅自己 | 仅自己     | 仅自己 | 仅自己 |

认证：API Key（scope: full_access / mcp_only / read_only / sync_only / ingest_only）+ JWT。

------

## 13. 跨项目知识共享

三种检索模式（project_only / team_wide / cross_project）。

V1.5 评分公式升级为三层：

```python
# 第一层：BM25 + 向量 Score Fusion
raw_score = α × vector_similarity + β × bm25_score

# 第二层：TMH 上下文加权
context_score = raw_score × project_boost(+20%) × time_decay × verified_boost(+15%)

# 第三层：截断排序
final = min(context_score, 1.0)
```

------

## 14. 知识策展

### 14.1 质量生命周期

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
    stale --> archived: V1.5 合并归档
    archived --> community: 手动恢复
```

### 14.2 自动维护任务

| 任务                      | 说明                       | 频率     |
| ------------------------- | -------------------------- | -------- |
| detect_duplicates         | 语义去重（>0.92）          | 每日     |
| detect_staleness          | 180 天未检索 → stale       | 每日     |
| auto_archive              | stale 30 天 → archived     | 每日     |
| refresh_quality_scores    | 刷新质量分                 | 每日     |
| clean_old_audit_logs      | 审计保留策略               | 每日     |
| migrate_embeddings        | 增量向量迁移               | 按需     |
| verify_file_integrity     | SHA256 文件巡检            | 每日     |
| clean_orphan_files        | 孤儿文件清理               | 每日     |
| sync_specs_index          | specs/ 与索引一致性        | 每日     |
| **scan_merge_candidates** | **V1.5: 扫描合并候选**     | **每日** |
| **clean_old_suggestions** | **V1.5: 清理过期合并建议** | **每日** |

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
        L2D["来源: MCP search → 读 .md<br/>仅 2 MCP 工具<br/>V1.5: 混合搜索引擎"]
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

asyncio.Queue 写入队列，攒批 100ms / 50 条，批量事务提交。busy_timeout = 10s。

V1.5 注意：FTS5 索引通过触发器自动维护，不增加写入队列复杂性。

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
| **merge_suggestion**  | **V1.5: 新合并建议**       | **Dashboard / CLI** |
| **memory_merged**     | **V1.5: 合并已执行**       | **Dashboard**       |

端点：`GET /api/events/stream`

------

## 18. MCP Server（仅 2 读取工具）

写入全部走 Hook / Script / HTTP API。MCP 仅保留读取。

```python
@mcp_server.tool("search_memory")
async def search_memory(
    query: str,
    scope: str = "team_wide",
    category: str | None = None,
    limit: int = 10
) -> list[dict]:
    """
    语义搜索，返回摘要列表（不含原文）。
    V1.5: 默认使用 BM25+向量混合搜索引擎。
    """

@mcp_server.tool("get_memory_detail")
async def get_memory_detail(memory_id: str) -> dict:
    """获取记忆原文（从 .md 加载）"""
```

对 Chatbox 等纯 MCP 工具，可选开启写入工具：`mcp.enable_write_tools = true`。

------

## 19. HTTP API 路由

| 分组          | 端点                                                | 说明                   |
| ------------- | --------------------------------------------------- | ---------------------- |
| **认证**      | `POST /api/auth/token` `GET /api/auth/me`           | JWT                    |
| **Key**       | `POST/GET/DELETE /api/keys`                         | CRUD                   |
| **记忆**      | `POST /api/memories`                                | 存储                   |
|               | `GET /api/memories/:id`                             | 摘要                   |
|               | `GET /api/memories/:id/detail`                      | 原文                   |
|               | `PUT/DELETE /api/memories/:id`                      | 更新/删除              |
|               | `GET /api/memories`                                 | 列表                   |
|               | `GET /api/memories/:id/versions`                    | 版本                   |
| **搜索**      | `POST /api/memories/search`                         | **V1.5: 混合搜索**     |
| **聊天**      | `POST /api/chats/ingest`                            | 上传+提取              |
|               | `GET /api/chats[/:id]`                              | 列表/详情              |
| **偏好**      | `GET/PUT /api/preferences`                          | 用户偏好               |
|               | `GET /api/preferences/resolved`                     | 解析后偏好             |
|               | `GET /api/preferences/suggestions`                  | LLM 建议               |
|               | `POST /api/preferences/accept`                      | 接受建议               |
| **团队偏好**  | `GET/PUT /api/team/preferences`                     | 默认偏好               |
| **规范**      | `GET /api/specs`                                    | 规范列表               |
|               | `GET /api/specs/:path`                              | 规范内容               |
|               | `GET /api/specs/version`                            | 版本指纹               |
|               | `POST /api/specs/proposals`                         | 创建提案               |
|               | `GET /api/specs/proposals[/:id]`                    | 列表/详情              |
|               | `POST /api/specs/proposals/:id/merge`               | 合并                   |
|               | `POST /api/specs/proposals/:id/withdraw`            | 撤回                   |
| **整合**      | `GET /api/consolidation/suggestions`                | **V1.5: 合并建议列表** |
|               | `GET /api/consolidation/suggestions/:id`            | **V1.5: 建议详情**     |
|               | `POST /api/consolidation/suggestions/:id/accept`    | **V1.5: 接受合并**     |
|               | `POST /api/consolidation/suggestions/:id/reject`    | **V1.5: 拒绝**         |
|               | `POST /api/consolidation/suggestions/:id/dismiss`   | **V1.5: 忽略**         |
|               | `POST /api/consolidation/scan`                      | **V1.5: 手动扫描**     |
|               | `GET /api/consolidation/stats`                      | **V1.5: 统计**         |
| **Context**   | `GET /api/context/:user_id`                         | 预加载                 |
|               | `POST /api/context/refresh`                         | 刷新                   |
| **策展**      | `POST /api/memories/:id/{verify,stale,pin,archive}` | 标记                   |
| **团队**      | CRUD `/api/team/members`                            | 成员                   |
| **项目**      | CRUD `/api/projects`                                | 项目                   |
| **审计**      | `GET /api/audit/logs`                               | 日志                   |
| **系统**      | `GET /api/health`                                   | 健康检查               |
|               | `GET /api/events/stream`                            | SSE                    |
|               | `GET/PUT /api/settings`                             | 设置                   |
| **Dashboard** | `GET /dashboard/*`                                  | Web UI                 |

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
    scope TEXT NOT NULL DEFAULT 'full_access',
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
    merged_into TEXT,                      -- V1.5: 合并后指向新记忆
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (owner_id) REFERENCES users(id),
    FOREIGN KEY (team_id) REFERENCES teams(id),
    FOREIGN KEY (project_id) REFERENCES projects(id)
);

CREATE VIRTUAL TABLE memory_embeddings USING vec0(
    memory_id TEXT PRIMARY KEY, embedding FLOAT[384]
);

-- V1.5 新增：FTS5 全文搜索索引
CREATE VIRTUAL TABLE memories_fts USING fts5(
    summary,
    tags,
    content='memories',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

-- FTS5 同步触发器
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

CREATE TABLE memory_versions (
    id TEXT PRIMARY KEY, memory_id TEXT NOT NULL, version INTEGER NOT NULL,
    summary TEXT NOT NULL, file_path TEXT,
    changed_by TEXT NOT NULL, change_type TEXT NOT NULL, diff_json TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (memory_id) REFERENCES memories(id) ON DELETE CASCADE
);

-- ========== 规范提案 ==========

CREATE TABLE spec_proposals (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    target_spec TEXT NOT NULL,
    delta_path TEXT NOT NULL,
    status TEXT DEFAULT 'draft',
    author_id TEXT NOT NULL,
    reviewer_id TEXT,
    team_id TEXT NOT NULL,
    merged_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (author_id) REFERENCES users(id),
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

CREATE TABLE spec_applicability (
    id TEXT PRIMARY KEY,
    spec_path TEXT NOT NULL,
    team_id TEXT NOT NULL,
    condition_type TEXT NOT NULL,
    condition_value TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id),
    UNIQUE(spec_path, team_id, condition_type, condition_value)
);

-- ========== V1.5 新增：合并建议 ==========

CREATE TABLE merge_suggestions (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL,
    original_ids TEXT NOT NULL,
    merged_content TEXT NOT NULL,
    merged_tags TEXT DEFAULT '[]',
    merged_category TEXT,
    scope TEXT NOT NULL,
    avg_similarity REAL NOT NULL,
    confidence REAL NOT NULL,
    status TEXT DEFAULT 'pending',
    reviewed_by TEXT,
    reviewed_at DATETIME,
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
CREATE INDEX idx_mem_merged ON memories(merged_into);    -- V1.5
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
CREATE INDEX idx_msug_team ON merge_suggestions(team_id, status);  -- V1.5
CREATE INDEX idx_msug_created ON merge_suggestions(created_at DESC);  -- V1.5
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
│   │   ├── mcp_server.py                  # MCP (2 读取工具)
│   │   ├── dependencies.py / event_bus.py
│   │   └── routes/
│   │       ├── auth.py / keys.py
│   │       ├── memories.py
│   │       ├── chats.py
│   │       ├── preferences.py
│   │       ├── specs.py                   # 规范 + 提案
│   │       ├── consolidation.py           # V1.5: 合并建议 API
│   │       ├── context.py / curation.py
│   │       ├── team.py / projects.py
│   │       ├── audit.py / events.py / system.py
│   │
│   ├── core/
│   │   ├── context_engine.py / context_cache.py
│   │   ├── search_engine.py               # V1.5: 混合搜索引擎
│   │   ├── memory_store.py / memory_file_store.py
│   │   ├── memory_consolidator.py         # V1.5: 记忆整合引擎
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
│   │   │   ├── openai_compatible.py       # V1.5: 通用适配器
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
│   │   └── migrations/ (v1 → v1_4 / v1_5)  # V1.5 迁移
│   │
│   └── dashboard/
│       ├── templates/ (含 consolidation.html)  # V1.5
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
│   ├── ... (既有测试)
│   ├── test_hybrid_search.py              # V1.5
│   ├── test_memory_consolidator.py        # V1.5
│   └── test_openai_compatible_provider.py # V1.5
│
└── docs/
    ├── ... (既有文档)
    ├── hybrid-search.md                   # V1.5
    ├── memory-consolidation.md            # V1.5
    └── embedding-compatibility.md         # V1.5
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

# 记忆
tmh store "xxx" --scope team --category decision
tmh search "认证方案"                               # V1.5: 默认混合搜索
tmh search "JWT token" --engine vector_only        # V1.5: 指定搜索引擎
tmh detail mem_xxx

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

# V1.5: 记忆整合
tmh consolidation list                             # 查看合并建议
tmh consolidation show <id>                        # 建议详情
tmh consolidation accept <id>                      # 接受合并
tmh consolidation reject <id>                      # 拒绝
tmh consolidation scan                             # 手动触发扫描
tmh consolidation stats                            # 整合统计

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
# V1.5: OpenAI-compatible 配置（Ollama/vLLM/TEI）
# [embedding.openai_compatible]
# base_url = "http://localhost:11434"
# model = "nomic-embed-text"
# api_key = ""

[llm]
provider = "gemini"
[llm.gemini]
api_key = "AIza..."
model = "gemini-2.5-flash"

[auth]
jwt_secret = "your-jwt-secret"
jwt_expire_minutes = 60
max_api_keys_per_user = 10

[mcp]
enable_write_tools = false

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

# V1.5: 混合搜索配置
[search]
engine = "hybrid"                                  # hybrid / vector_only / bm25_only
semantic_weight = 0.7
keyword_weight = 0.3
candidate_multiplier = 3
score_normalization = "min_max"

# V1.5: 记忆整合配置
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

| 组件      | 选型                                     | 理由                            |
| --------- | ---------------------------------------- | ------------------------------- |
| 语言      | Python 3.11+                             | 生态丰富                        |
| HTTP      | FastAPI                                  | 异步 + SSE + OpenAPI            |
| MCP       | 官方 Python SDK                          | 仅 2 读取工具                   |
| 索引      | SQLite + sqlite-vec + **FTS5**           | 零运维 + **V1.5 混合搜索**      |
| 文件      | 本地 FS (.md + .jsonl)                   | 人类可读、Git 友好              |
| 嵌入      | Gemini/OpenAI/ONNX/**OpenAI-compatible** | 统一 384 维 + **V1.5 兼容扩展** |
| 智能      | Claude/Gemini/规则引擎                   | 可选增强                        |
| 认证      | API Key(多Key) + JWT                     | 灵活安全                        |
| 推送      | SSE                                      | 轻量原生                        |
| 工具集成  | AGENTS.md + Slash Commands               | 全覆盖                          |
| CLI       | Click                                    | 标准                            |
| Dashboard | Jinja2 + HTMX                            | 零构建                          |
| 部署      | Docker Compose                           | 一键                            |

------

## 25. Scope 确认

### ✅ 包含

**核心架构**

- HTTP API + MCP (2 读取工具) + Context Engine (L0/L1/L2)
- 双引擎存储 (SQLite 索引 + 文件原文)
- 分层上传 (Hook > Script > MCP)

**V1.5 新增**

- **混合搜索引擎**（BM25 + 向量 Score Fusion + 后处理加权）
- **FTS5 全文索引**（自动触发器同步）
- **建议式记忆整合**（语义聚类 + LLM 合并 + 人工确认）
- **OpenAI-Compatible Embedding Provider**（Ollama/vLLM/TEI 支持）
- **合并建议 API**（7 个端点 + CLI 命令 + Dashboard 页面）
- **整合统计**（合并数 / 瘦身比例 / 知识库健康度）

**既有功能（V1.4 保持）**

- specs/ + proposals/ (Layer 0 提案制)
- 项目接入 (ProjectDetector / SpecMatcher / SpecDeduplicator / ContextSyncer)
- AGENTS.md 通用生成 + Slash Commands + 5 客户端适配
- 多工具聊天捕获 + LLM 智能提取
- 用户习惯系统（三级优先级 + 自动建议）
- Embedding/LLM Provider + RBAC + 审计
- 缓存 + 写入队列 + SSE + 版本历史
- 策展 + 自动维护 (11 项，V1.5 增 2 项)
- CLI + Dashboard + Docker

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

| #    | 变更           | V1.2           | V1.3                           |
| ---- | -------------- | -------------- | ------------------------------ |
| 1    | 上传策略       | MCP/HTTP 混合  | **三层降级 Hook>Script>MCP**   |
| 2    | MCP 工具       | 4 个           | **2 个（仅读取）**             |
| 3    | Token 开销     | ~800/会话      | **~400/会话**                  |
| 4    | Layer 0 管理   | PUT 覆盖       | **specs/ + proposals/ 提案制** |
| 5    | 工具指令       | 各工具单独适配 | **AGENTS.md 通用 + 专用**      |
| 6    | Slash Commands | 无             | **/tmh:store search propose**  |

### V1.3 → V1.4

| #    | 变更     | V1.3 | V1.4                            |
| ---- | -------- | ---- | ------------------------------- |
| 1    | 项目检测 | 无   | **ProjectDetector 自动画像**    |
| 2    | 规范去重 | 无   | **SpecDeduplicator 语义去重**   |
| 3    | 冲突解决 | 无   | **overrides.json 持久化**       |
| 4    | 版本保鲜 | 无   | **ContextSyncer + 指纹 + SSE**  |
| 5    | 规范适用 | 无   | **spec_applicability 匹配规则** |
| 6    | Git Hook | 无   | **post-merge 自动 sync**        |
| 7    | 维护任务 | 8 项 | **9 项 (+specs_index_sync)**    |

### V1.4 → V1.5

| #    | 变更               | V1.4                        | V1.5                                         |
| ---- | ------------------ | --------------------------- | -------------------------------------------- |
| 1    | **搜索引擎**       | 纯向量语义 + 后处理加权     | **BM25 + 向量 Score Fusion + 后处理加权**    |
| 2    | **全文索引**       | 无                          | **FTS5 虚拟表 + 触发器自动同步**             |
| 3    | **评分公式**       | semantic × boosts           | **α×semantic + β×bm25 → boosts**             |
| 4    | **搜索结果**       | score 单值                  | **score + breakdown (vec/bm25/boosts)**      |
| 5    | **记忆整合**       | detect_duplicates 仅标记    | **建议式合并：聚类→LLM合并→人工确认**        |
| 6    | **合并建议表**     | 无                          | **merge_suggestions + API + Dashboard**      |
| 7    | **私有记忆压缩**   | 无                          | **scope=private 可自动合并**                 |
| 8    | **Embedding 扩展** | Gemini/OpenAI/ONNX 三选一   | **+OpenAI-compatible (Ollama/vLLM/TEI)**     |
| 9    | **memories 字段**  | 无 merged_into              | **+ merged_into 指向合并后记忆**             |
| 10   | **维护任务**       | 9 项                        | **11 项 (+scan_merge / clean_suggestions)**  |
| 11   | **SSE 事件**       | 6 类                        | **8 类 (+merge_suggestion / memory_merged)** |
| 12   | **CLI 命令**       | 无 consolidation            | **tmh consolidation list/accept/scan/stats** |
| 13   | **配置项**         | 无 [search] [consolidation] | **新增两个配置节**                           |

------

## 附录 B: 实施优先级

```mermaid
gantt
    title TMH V1.5 实施计划（增量，基于 V1.4）
    dateFormat YYYY-MM-DD
    axisFormat %m/%d

    section P0 混合搜索（核心）
    FTS5 虚拟表 + 触发器 + 迁移       :p0a, 2025-03-01, 2d
    HybridSearchEngine 实现            :p0b, after p0a, 3d
    Score Fusion + 归一化              :p0c, after p0b, 2d
    搜索 API 返回 breakdown            :p0d, after p0c, 1d
    search_engine.py 单元测试          :p0e, after p0d, 2d
    FTS5 数据回填（已有记忆）           :p0f, after p0e, 1d

    section P1 Embedding 扩展
    OpenAICompatibleProvider           :p1a, after p0b, 2d
    配置 + 文档                         :p1b, after p1a, 1d

    section P2 记忆整合
    MemoryConsolidator 语义聚类        :p2a, after p0e, 3d
    LLM 合并建议生成                   :p2b, after p2a, 3d
    merge_suggestions 表 + 迁移        :p2c, after p2a, 1d
    整合 API (7 端点)                   :p2d, after p2b, 3d
    私有记忆自动整合                    :p2e, after p2d, 2d
    整合维护任务 (2 项)                 :p2f, after p2e, 1d

    section P3 集成
    CLI consolidation 命令             :p3a, after p2d, 2d
    Dashboard 整合页面                  :p3b, after p3a, 3d
    SSE 新事件 (2 类)                   :p3c, after p2d, 1d

    section P4 打磨
    端到端测试                          :p4a, after p3b, 3d
    文档 (3 篇)                         :p4b, after p4a, 2d
    配置模板更新                        :p4c, after p4b, 1d
```

------

## 附录 C: V1.5 设计决策记录

### 为什么选择 Score Fusion 而不是 Re-ranking？

| 方案                       | 优点                           | 缺点                     | TMH 适用性                    |
| -------------------------- | ------------------------------ | ------------------------ | ----------------------------- |
| **Score Fusion（选择）**   | 实现简单、无额外依赖、权重可配 | 两路分数分布不同需归一化 | ✅ SQLite 原生支持，零额外成本 |
| Re-ranking (Cross-encoder) | 精度更高                       | 需要额外模型、增加延迟   | ❌ 团队场景下延迟敏感          |
| Reciprocal Rank Fusion     | 不需要归一化                   | 忽略了分数幅度信息       | ⚠️ 可作为备选                  |

### 为什么记忆整合不全自动？

团队场景下，记忆合并涉及：

1. **归属问题**：Alice 和 Bob 的记忆合并后 author 归谁？→ 归执行合并的 reviewer
2. **质量责任**：合并后内容如果有误，影响全团队 → 需要 maintainer+ 审核
3. **信息丢失风险**：LLM 合并可能遗漏细节 → 原始记忆 archived 而非删除，可追溯
4. **例外**：scope=private 只影响本人，可在用户授权下自动合并

### 为什么不引入 Local-first 云同步？

TMH 是 C/S 架构的团队服务，不是个人工具。团队成员的记忆必须经过服务端才能被他人看到，"Local-first" 不适用。V2 SaaS 阶段的解决方案是 PostgreSQL + 边缘缓存，而非 SQLite + Cloudflare 同步。

------

> xiaoc, Happy coding! 🚀