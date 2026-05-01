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
