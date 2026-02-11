# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## 项目概述

**Team Memory Hub (TMH)** 是一个面向开发团队的 AI 上下文记忆管理与分发系统。本仓库当前主要包含系统架构设计文档（V1.5 版本）。

### 核心功能
- 团队知识库的集体记忆分发
- 基于 SQLite 索引 + 文件存储的双引擎架构
- 分层上传（Hook > Script > MCP）+ 预注入读取的 token 优化
- 混合搜索引擎（BM25 + 向量 Score Fusion）
- 建议式记忆整合与自动去重

---

## 架构关键概念

### 1. 双引擎存储架构
- **SQLite**：存储元数据、摘要、向量索引、用户偏好和 FTS5 全文索引
- **文件系统**：存储规范原文（`specs/`）、记忆内容（`memories/`）、聊天记录（`chats/`）
- 体积优化：相比纯数据库方案缩小约 20 倍

### 2. 三层上传策略（零 token 优先）
1. **Tier 1 - Hook 自动回调**：零 token 消耗，完全静默（Claude Code、OpenCode）
2. **Tier 2 - Python 脚本**：~100 tokens/次，通过 bash 调用（Cursor、Codex）
3. **Tier 3 - MCP**：~200 tokens/次，仅作为兜底方案（Chatbox 等纯 MCP 工具）

### 3. 分层 Context 注入
- **Layer 0**：团队规范（`specs/`），自动注入到 AGENTS.md
- **Layer 1**：个人偏好，合并到 AGENTS.md
- **Layer 2**：按需搜索，通过 MCP 工具动态获取

### 4. 规范管理：specs/ + proposals/
借鉴 OpenSpec 工作流：
- `specs/`：已确认的团队规范（相当于 Layer 0）
- `proposals/`：待审核的变更提案（包含 ADDED/MODIFIED/REMOVED delta）

---

## 技术栈

### 后端
- **FastAPI**：HTTP API 服务
- **SQLite**：主存储引擎（索引、元数据、向量）
  - `sqlite-vec`：向量 KNN 搜索
  - FTS5：全文索引（BM25 算法）

### 集成层
- **MCP Server**：仅保留 2 个读取工具（`search_memory`, `get_memory_detail`）
- **Hook 系统**：Claude Code Stop Hook，OpenCode onSessionEnd Hook
- **CLI**：`tmh` 命令行工具和 `.tmh/upload.py` 脚本

### AI 服务
- **Embedding**：Gemini / OpenAI / ONNX 本地模型 / OpenAI-compatible（兼容 Ollama/vLLM/TEI）
- **LLM**：Gemini / Claude API（用于摘要、质量评分、聊天提取）

### 认证与权限
- **认证**：API Key（多 Key per user） + JWT
- **权限**：RBAC（admin / maintainer / member / viewer）

---

## 文档架构

### 主要文档
- `docs/Team Memory Hub (TMH) — 系统架构设计 V1.5.md`：完整的系统架构设计文档
  - 包含详细的 Mermaid 架构图
  - 分层上传策略与 token 优化设计
  - 混合搜索引擎（BM25 + 向量）实现方案
  - 规范管理与项目接入流程
  - 建议式记忆整合算法

### 文档导航（主要章节）
1. 系统总览
2. 分层上传策略
3. 项目接入：检测 + 去重 + 保鲜
4. 规范管理：specs/ + proposals/
5. AGENTS.md 与工具集成
6. 混合搜索引擎（V1.5 核心变更）
7. 建议式记忆整合（V1.5 新增模块）
8. 聊天历史捕获与提取
9. 用户偏好学习
10. MCP Server 精简
11. Dashboard 与管理端
12. API 规范
13. 数据模型
14. 部署与维护

---

## 开发约定

### Mermaid 图表
- 所有架构图和流程图必须使用 Mermaid 格式
- 已有大量 Mermaid 示例可参考（flowchart、sequenceDiagram、graph TB 等）

### 版本管理
- 当前版本：V1.5
- V1.5 主要新增：
  - 混合搜索引擎（BM25 + 向量 Score Fusion）
  - 建议式记忆整合
  - Embedding 兼容性扩展（OpenAI-compatible）

### 命名规范
- Python 模块：snake_case
- API 端点：RESTful 风格（如 `/api/memories`, `/api/specs/proposals`）
- 环境变量：大写下划线（如 `TMH_SERVER`, `TMH_INGEST_KEY`）

---

## 关键设计决策

### 为什么使用 SQLite？
- 轻量级，无需独立数据库服务
- 支持 FTS5 全文索引和向量扩展（sqlite-vec）
- 适合团队规模（10-100 人），单文件易备份

### 为什么采用三层上传策略？
- 传统 MCP 方案每次会话注入工具定义（~800 tokens），100 次对话浪费 80K tokens
- Hook 和脚本方案可实现零 token 或极低 token 消耗
- 保留 MCP 作为兜底，确保所有工具都能接入

### 为什么混合搜索（BM25 + 向量）？
- BM25 擅长精确术语匹配（如 "JWT"、"FastAPI"）
- 向量搜索擅长语义相似度（如 "认证方案" 匹配 "JWT 实现"）
- Score Fusion 结合两者优势，提升检索质量

### 为什么 specs/ 和 proposals/ 分离？
- 借鉴 OpenSpec 工作流，Layer 0 变更需要团队 review
- `proposals/` 提供变更追溯和讨论空间
- `specs/` 保持稳定的团队共识

---

## 未来规划

- OAuth 2.1 认证（V2）
- 分布式部署支持
- 更多 AI 工具适配器
- 记忆质量评分优化
- 自动化测试覆盖

---

## 注意事项

- 本项目目前主要是架构设计文档，实际代码实现尚未完成
- 文档非常详细（超过 31K tokens），建议分段阅读
- 修改架构设计时需要保持 Mermaid 图表与文字说明的一致性
