"""Tests for MCP Server: JSON-RPC tools."""

from __future__ import annotations

import json
import os
import tempfile

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from team_memory_hub.config import TMHConfig, AuthConfig, DatabaseConfig, ServerConfig, StorageConfig, set_config
from team_memory_hub.server.routes.auth import hash_password
from team_memory_hub.storage.database import Database


@pytest.fixture
def test_config():
    with tempfile.TemporaryDirectory() as tmpdir:
        config = TMHConfig(
            server=ServerConfig(data_dir=tmpdir),
            auth=AuthConfig(jwt_secret="test-secret-key"),
            database=DatabaseConfig(path=":memory:"),
            storage=StorageConfig(
                memories_dir=os.path.join(tmpdir, "memories"),
                specs_dir=os.path.join(tmpdir, "specs"),
                chats_dir=os.path.join(tmpdir, "chats"),
            ),
        )
        set_config(config)
        yield config


@pytest_asyncio.fixture
async def app_client(test_config):
    """Create a test app with MCP routes."""
    from team_memory_hub.server.app import create_app

    app = create_app()

    # Manually initialize DB for testing
    db = Database(":memory:")
    await db.initialize()
    app.state.db = db
    app.state.mcp_write_enabled = True

    # Create test team and user with API key
    await db.execute("INSERT INTO teams (id, name) VALUES ('t1', 'Test')")
    await db.execute(
        "INSERT INTO users (id, name, email, role, team_id, password_hash) "
        "VALUES ('u1', 'TestUser', 'test@t.com', 'admin', 't1', ?)",
        (hash_password("password"),),
    )
    await db.execute(
        "INSERT INTO api_keys (id, key, user_id, name, scope) "
        "VALUES ('ak1', 'test-mcp-key', 'u1', 'MCP Key', 'mcp_only')",
    )
    # Also create a full access key for ingest
    await db.execute(
        "INSERT INTO api_keys (id, key, user_id, name, scope) "
        "VALUES ('ak2', 'test-full-key', 'u1', 'Full Key', 'full_access')",
    )
    await db.commit()

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield client

    await db.close()


MCP_HEADERS = {"Authorization": "Bearer test-mcp-key"}
FULL_HEADERS = {"Authorization": "Bearer test-full-key"}


class TestMCPInitialize:
    @pytest.mark.asyncio
    async def test_initialize(self, app_client: AsyncClient):
        """Test MCP initialize method."""
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "initialize",
            "id": 1,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        data = resp.json()
        assert data["result"]["serverInfo"]["name"] == "team-memory-hub"

    @pytest.mark.asyncio
    async def test_ping(self, app_client: AsyncClient):
        """Test MCP ping method."""
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "ping",
            "id": 2,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        assert resp.json()["result"] == {}


class TestMCPTools:
    @pytest.mark.asyncio
    async def test_list_tools(self, app_client: AsyncClient):
        """Test listing available tools."""
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "tools/list",
            "id": 3,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        tools = resp.json()["result"]["tools"]
        tool_names = [t["name"] for t in tools]
        assert "search_memory" in tool_names
        assert "get_memory_detail" in tool_names

    @pytest.mark.asyncio
    async def test_list_tools_rest(self, app_client: AsyncClient):
        """Test REST tools listing endpoint."""
        resp = await app_client.get("/api/mcp/tools")
        assert resp.status_code == 200
        assert "tools" in resp.json()

    @pytest.mark.asyncio
    async def test_search_memory_empty(self, app_client: AsyncClient):
        """Search with no results."""
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "search_memory",
                "arguments": {"query": "nonexistent"},
            },
            "id": 4,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        content = resp.json()["result"]["content"]
        text = json.loads(content[0]["text"])
        assert text["count"] == 0

    @pytest.mark.asyncio
    async def test_get_memory_not_found(self, app_client: AsyncClient):
        """Get detail for non-existent memory."""
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "get_memory_detail",
                "arguments": {"memory_id": "mem_nonexist"},
            },
            "id": 5,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        content = resp.json()["result"]["content"]
        text = json.loads(content[0]["text"])
        assert "error" in text

    @pytest.mark.asyncio
    async def test_store_and_search(self, app_client: AsyncClient):
        """Store a memory via MCP, then search for it."""
        # Store
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "store_memory",
                "arguments": {
                    "content": "Always use type hints in Python code",
                    "summary": "Python type hints convention",
                    "category": "coding_standard",
                    "tags": ["python", "typing"],
                    "scope": "team",
                },
            },
            "id": 6,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        store_result = json.loads(resp.json()["result"]["content"][0]["text"])
        assert store_result["status"] == "created"
        memory_id = store_result["id"]

        # Search
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "search_memory",
                "arguments": {"query": "type hints"},
            },
            "id": 7,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        search_result = json.loads(resp.json()["result"]["content"][0]["text"])
        assert search_result["count"] >= 1

        # Get detail
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "get_memory_detail",
                "arguments": {"memory_id": memory_id},
            },
            "id": 8,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        detail = json.loads(resp.json()["result"]["content"][0]["text"])
        assert detail["id"] == memory_id
        assert "type hints" in detail["content"]


class TestMCPErrors:
    @pytest.mark.asyncio
    async def test_unknown_method(self, app_client: AsyncClient):
        """Unknown method returns error."""
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "unknown/method",
            "id": 10,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        data = resp.json()
        assert data["error"]["code"] == -32601

    @pytest.mark.asyncio
    async def test_unknown_tool(self, app_client: AsyncClient):
        """Unknown tool call returns error in result."""
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "nonexistent_tool", "arguments": {}},
            "id": 11,
        }, headers=MCP_HEADERS)

        assert resp.status_code == 200
        content = json.loads(resp.json()["result"]["content"][0]["text"])
        assert "error" in content

    @pytest.mark.asyncio
    async def test_no_auth(self, app_client: AsyncClient):
        """Request without auth is rejected."""
        resp = await app_client.post("/api/mcp/rpc", json={
            "jsonrpc": "2.0",
            "method": "ping",
            "id": 12,
        })
        assert resp.status_code == 401
