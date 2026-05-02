import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

import pytest
import httpx
from services.web_backend.aggregator import get_service_health


@pytest.mark.asyncio
async def test_health_unreachable():
    result = await get_service_health("http://localhost:19999", "test")
    assert result["ok"] is False
    assert result["service"] == "test"


@pytest.mark.asyncio
async def test_health_reachable():
    import respx
    with respx.mock:
        respx.get("http://localhost:8100/health").mock(
            return_value=httpx.Response(200, json={"ok": True}))
        result = await get_service_health("http://localhost:8100", "collector")
    assert result["ok"] is True


def test_disk_usage_endpoint():
    """disk_usage 端点返回正确字段。"""
    import services.web_backend.main as wm
    from fastapi.testclient import TestClient
    client = TestClient(wm.app)
    r = client.get("/api/config/disk")
    assert r.status_code == 200
    data = r.json()
    assert "data_dir"     in data
    assert "total_gb"     in data
    assert "used_gb"      in data
    assert "free_gb"      in data
    assert "used_percent" in data
    assert data["total_gb"] > 0
