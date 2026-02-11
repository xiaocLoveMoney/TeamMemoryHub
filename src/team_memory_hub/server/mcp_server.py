"""MCP Server: JSON-RPC based Model Context Protocol server.

Provides search_memory and get_memory_detail tools via JSON-RPC.
Runs as a FastAPI router or standalone stdio server.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from team_memory_hub.core.memory_file_store import MemoryFileStore
from team_memory_hub.core.memory_store import MemoryStore
from team_memory_hub.server.dependencies import api_key_auth, get_db
from team_memory_hub.storage.database import Database
from team_memory_hub.storage.models import User

logger = logging.getLogger(__name__)

router = APIRouter()


# ========== JSON-RPC Models ==========

class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    method: str
    params: dict[str, Any] | None = None
    id: int | str | None = None


class JsonRpcResponse(BaseModel):
    jsonrpc: str = "2.0"
    result: Any = None
    error: dict[str, Any] | None = None
    id: int | str | None = None


# ========== MCP Tool Registry ==========

# Tool definitions for MCP discovery
MCP_TOOLS = [
    {
        "name": "search_memory",
        "description": "Search team memories by keyword. Returns a list of matching memories.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "搜索查询 keywords",
                },
                "category": {
                    "type": "string",
                    "description": "按...筛选 category",
                    "enum": [
                        "general", "decision", "experience",
                        "bug_fix", "architecture", "coding_standard", "workflow",
                    ],
                },
                "scope": {
                    "type": "string",
                    "description": "按...筛选 scope",
                    "enum": ["private", "project", "team"],
                },
                "limit": {
                    "type": "integer",
                    "description": "最大结果数 to return (default 10)",
                    "default": 10,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_memory_detail",
        "description": "Get full content of a specific memory by ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_id": {
                    "type": "string",
                    "description": "The memory ID (e.g. mem_abc12345)",
                },
            },
            "required": ["memory_id"],
        },
    },
    {
        "name": "store_memory",
        "description": "Store a new memory (only available if write tools are enabled).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "Memory content",
                },
                "summary": {
                    "type": "string",
                    "description": "Brief summary",
                },
                "category": {
                    "type": "string",
                    "enum": [
                        "general", "decision", "experience",
                        "bug_fix", "architecture", "coding_standard", "workflow",
                    ],
                    "default": "general",
                },
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Tags for the memory",
                },
                "scope": {
                    "type": "string",
                    "enum": ["private", "project", "team"],
                    "default": "private",
                },
            },
            "required": ["content"],
        },
    },
]


def _get_store(request: Request, db: Database) -> MemoryStore:
    config = request.app.state.config
    file_store = MemoryFileStore(config.storage.memories_dir)
    return MemoryStore(db, file_store)


# ========== MCP JSON-RPC Endpoint ==========

@router.post("/rpc")
async def mcp_rpc(
    rpc_request: JsonRpcRequest,
    request: Request,
    current_user: User = Depends(api_key_auth("mcp_only")),
    db: Database = Depends(get_db),
):
    """Handle MCP JSON-RPC requests."""
    method = rpc_request.method
    params = rpc_request.params or {}

    try:
        if method == "tools/list":
            # Check if write tools are enabled
            write_enabled = getattr(request.app.state, "mcp_write_enabled", False)
            tools = [t for t in MCP_TOOLS if t["name"] != "store_memory" or write_enabled]
            return JsonRpcResponse(
                result={"tools": tools},
                id=rpc_request.id,
            )

        elif method == "tools/call":
            tool_name = params.get("name", "")
            arguments = params.get("arguments", {})
            result = await _handle_tool_call(
                tool_name, arguments, request, current_user, db
            )
            return JsonRpcResponse(
                result={"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]},
                id=rpc_request.id,
            )

        elif method == "initialize":
            return JsonRpcResponse(
                result={
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": "team-memory-hub",
                        "version": "0.1.0",
                    },
                },
                id=rpc_request.id,
            )

        elif method == "ping":
            return JsonRpcResponse(result={}, id=rpc_request.id)

        else:
            return JsonRpcResponse(
                error={"code": -32601, "message": f"Method not found: {method}"},
                id=rpc_request.id,
            )

    except Exception as e:
        logger.exception("MCP RPC error")
        return JsonRpcResponse(
            error={"code": -32000, "message": str(e)},
            id=rpc_request.id,
        )


async def _handle_tool_call(
    tool_name: str,
    arguments: dict,
    request: Request,
    user: User,
    db: Database,
) -> Any:
    """Dispatch a tool call to the appropriate handler."""
    if tool_name == "search_memory":
        return await _tool_search_memory(arguments, request, user, db)
    elif tool_name == "get_memory_detail":
        return await _tool_get_memory_detail(arguments, request, user, db)
    elif tool_name == "store_memory":
        write_enabled = getattr(request.app.state, "mcp_write_enabled", False)
        if not write_enabled:
            return {"error": "Write tools are disabled on this server"}
        return await _tool_store_memory(arguments, request, user, db)
    else:
        return {"error": f"Unknown tool: {tool_name}"}


async def _tool_search_memory(
    args: dict,
    request: Request,
    user: User,
    db: Database,
) -> dict:
    """Search memories by keyword."""
    store = _get_store(request, db)
    query = args.get("query", "")
    category = args.get("category")
    scope = args.get("scope")
    limit = min(args.get("limit", 10), 50)

    # Simple keyword search via LIKE (full search engine integration in Phase 2)
    conditions = ["m.team_id = ?", "(m.scope != 'private' OR m.owner_id = ?)"]
    params: list[Any] = [user.team_id, user.id]

    if query:
        conditions.append("(m.summary LIKE ? OR m.tags LIKE ?)")
        params.extend([f"%{query}%", f"%{query}%"])

    if category:
        conditions.append("m.category = ?")
        params.append(category)

    if scope:
        conditions.append("m.scope = ?")
        params.append(scope)

    conditions.append("m.quality != 'archived'")

    where = " AND ".join(conditions)
    rows = await db.fetch_all(
        f"SELECT * FROM memories m WHERE {where} ORDER BY m.updated_at DESC LIMIT ?",
        tuple(params + [limit]),
    )

    return {
        "results": [
            {
                "id": row["id"],
                "summary": row["summary"],
                "category": row.get("category", "general"),
                "tags": json.loads(row.get("tags", "[]")) if isinstance(row.get("tags"), str) else row.get("tags", []),
                "scope": row.get("scope", "private"),
                "quality": row.get("quality", "community"),
                "updated_at": row.get("updated_at", ""),
            }
            for row in rows
        ],
        "count": len(rows),
    }


async def _tool_get_memory_detail(
    args: dict,
    request: Request,
    user: User,
    db: Database,
) -> dict:
    """Get full memory detail."""
    store = _get_store(request, db)
    memory_id = args.get("memory_id", "")

    detail = await store.get_detail(memory_id)
    if detail is None:
        return {"error": "记忆未找到"}

    # Check access
    if detail.scope == "private" and detail.owner_id != user.id:
        return {"error": "访问被拒绝"}
    if detail.team_id != user.team_id:
        return {"error": "访问被拒绝"}

    return {
        "id": detail.id,
        "summary": detail.summary,
        "content": detail.content,
        "category": detail.category,
        "tags": detail.tags,
        "scope": detail.scope,
        "quality": detail.quality,
        "created_at": detail.created_at.isoformat() if detail.created_at else None,
        "updated_at": detail.updated_at.isoformat() if detail.updated_at else None,
    }


async def _tool_store_memory(
    args: dict,
    request: Request,
    user: User,
    db: Database,
) -> dict:
    """Store a new memory via MCP."""
    from team_memory_hub.storage.models import MemoryCreate

    store = _get_store(request, db)
    data = MemoryCreate(
        content=args.get("content", ""),
        summary=args.get("summary"),
        category=args.get("category", "general"),
        tags=args.get("tags", []),
        scope=args.get("scope", "private"),
    )

    memory = await store.create(
        data=data,
        owner_id=user.id,
        team_id=user.team_id,
        owner_name=user.name,
    )

    return {
        "id": memory.id,
        "summary": memory.summary,
        "status": "created",
    }


# ========== REST convenience endpoints ==========

@router.get("/tools")
async def list_tools(request: Request):
    """List available MCP tools (REST endpoint)."""
    write_enabled = getattr(request.app.state, "mcp_write_enabled", False)
    tools = [t for t in MCP_TOOLS if t["name"] != "store_memory" or write_enabled]
    return {"tools": tools}
