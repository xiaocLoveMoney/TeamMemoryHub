"""仪表板路由：带有 HTMX 支持的 Jinja2 HTML 页面。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from team_memory_hub.server.dependencies import get_db
from team_memory_hub.storage.database import Database

router = APIRouter()

# 模板目录
_TEMPLATE_DIR = Path(__file__).resolve().parent.parent.parent / "dashboard" / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATE_DIR))


@router.get("/", response_class=HTMLResponse)
async def dashboard_index(request: Request, db: Database = Depends(get_db)):
    """概述仪表板页面。"""
    stats = await _get_overview_stats(db)
    return templates.TemplateResponse("index.html", {"request": request, "stats": stats})


@router.get("/memories", response_class=HTMLResponse)
async def memories_page(request: Request, db: Database = Depends(get_db)):
    """记忆浏览器页面。"""
    rows = await db.fetch_all(
        "SELECT * FROM memories WHERE quality != 'archived' ORDER BY updated_at DESC LIMIT 50"
    )
    memories = [_parse_memory_row(r) for r in rows]
    return templates.TemplateResponse("memories.html", {
        "request": request,
        "memories": memories,
        "filters": {},
        "total": len(memories),
        "page": 1,
        "page_size": 50,
    })


@router.get("/memories/list", response_class=HTMLResponse)
async def memories_list_partial(
    request: Request,
    scope: str | None = Query(None),
    category: str | None = Query(None),
    quality: str | None = Query(None),
    page: int = Query(1, ge=1),
    db: Database = Depends(get_db),
):
    """HTMX partial: filtered memory table."""
    page_size = 50
    conditions = []
    params: list[Any] = []

    if scope:
        conditions.append("scope = ?")
        params.append(scope)
    if category:
        conditions.append("category = ?")
        params.append(category)
    if quality:
        conditions.append("quality = ?")
        params.append(quality)
    else:
        conditions.append("quality != 'archived'")

    where = " AND ".join(conditions) if conditions else "1=1"
    offset = (page - 1) * page_size

    count_row = await db.fetch_one(
        f"SELECT COUNT(*) as cnt FROM memories WHERE {where}", tuple(params)
    )
    total = count_row["cnt"] if count_row else 0

    rows = await db.fetch_all(
        f"SELECT * FROM memories WHERE {where} ORDER BY updated_at DESC LIMIT ? OFFSET ?",
        tuple(params + [page_size, offset]),
    )
    memories = [_parse_memory_row(r) for r in rows]

    return templates.TemplateResponse("partials/memory_table.html", {
        "request": request,
        "memories": memories,
        "total": total,
        "page": page,
        "page_size": page_size,
    })


@router.get("/consolidation", response_class=HTMLResponse)
async def consolidation_page(request: Request, db: Database = Depends(get_db)):
    """Merge suggestions review page."""
    from team_memory_hub.core.memory_consolidator import MemoryConsolidator

    # Get stats for all teams (dashboard-level)
    stats_rows = await db.fetch_all(
        "SELECT status, COUNT(*) as cnt FROM merge_suggestions GROUP BY status"
    )
    stats = {r["status"]: r["cnt"] for r in stats_rows}
    stats["total"] = sum(stats.values())

    # Get pending suggestions
    rows = await db.fetch_all(
        "SELECT * FROM merge_suggestions WHERE status = 'pending' ORDER BY created_at DESC LIMIT 50"
    )
    suggestions = [MemoryConsolidator._row_to_suggestion(r) for r in rows]

    return templates.TemplateResponse("consolidation.html", {
        "request": request,
        "stats": stats,
        "suggestions": suggestions,
    })


@router.get("/specs", response_class=HTMLResponse)
async def specs_page(request: Request, db: Database = Depends(get_db)):
    """Specs and proposals page."""
    rows = await db.fetch_all(
        "SELECT * FROM spec_proposals WHERE status NOT IN ('withdrawn') ORDER BY created_at DESC LIMIT 50"
    )
    return templates.TemplateResponse("specs.html", {
        "request": request,
        "proposals": rows,
    })


@router.get("/search", response_class=HTMLResponse)
async def search_page(request: Request):
    """Search debug page."""
    return templates.TemplateResponse("search.html", {"request": request})


@router.post("/search/run", response_class=HTMLResponse)
async def search_run(
    request: Request,
    query: str = Form(...),
    scope: str | None = Form(None),
    db: Database = Depends(get_db),
):
    """执行搜索 and return results (HTMX)."""
    conditions = ["summary LIKE ?"]
    params: list[Any] = [f"%{query}%"]

    if scope:
        conditions.append("scope = ?")
        params.append(scope)

    where = " AND ".join(conditions)
    rows = await db.fetch_all(
        f"SELECT * FROM memories WHERE {where} ORDER BY updated_at DESC LIMIT 20",
        tuple(params),
    )
    results = [_parse_memory_row(r) for r in rows]

    return templates.TemplateResponse("search.html", {
        "request": request,
        "results": results,
    })


async def _get_overview_stats(db: Database) -> dict[str, Any]:
    """Gather overview statistics."""
    mem_count = await db.fetch_one("SELECT COUNT(*) as cnt FROM memories")
    user_count = await db.fetch_one("SELECT COUNT(*) as cnt FROM users")
    team_count = await db.fetch_one("SELECT COUNT(*) as cnt FROM teams")
    proj_count = await db.fetch_one("SELECT COUNT(*) as cnt FROM projects")

    quality_rows = await db.fetch_all(
        "SELECT quality, COUNT(*) as count FROM memories GROUP BY quality"
    )

    recent = await db.fetch_all(
        "SELECT summary, updated_at FROM memories ORDER BY updated_at DESC LIMIT 10"
    )

    return {
        "total_memories": mem_count["cnt"] if mem_count else 0,
        "total_users": user_count["cnt"] if user_count else 0,
        "total_teams": team_count["cnt"] if team_count else 0,
        "total_projects": proj_count["cnt"] if proj_count else 0,
        "quality_dist": quality_rows,
        "recent_memories": recent,
    }


def _parse_memory_row(row: dict) -> dict:
    """Parse a raw memory row for template usage."""
    result = dict(row)
    tags = result.get("tags", "[]")
    if isinstance(tags, str):
        try:
            result["tags"] = json.loads(tags)
        except json.JSONDecodeError:
            result["tags"] = []
    return result
