"""集成测试：验证三个 PC 端服务健康状态和基本 API。

需要三个服务均在运行：
  python -m uvicorn services.collector.main:app --port 8100
  python -m uvicorn services.processor.main:app --port 8101
  python -m uvicorn services.web_backend.main:app --port 8000

默认跳过，用 INTEGRATION=1 环境变量启用。
"""

import os
import pytest
import httpx

INTEGRATION  = os.environ.get("INTEGRATION") == "1"
COLLECTOR    = "http://localhost:8100"
PROCESSOR    = "http://localhost:8101"
WEB_BACKEND  = "http://localhost:8000"

skip = pytest.mark.skipif(not INTEGRATION, reason="set INTEGRATION=1 to run")


@skip
def test_all_services_healthy():
    for url, name in [
        (COLLECTOR,   "collector"),
        (PROCESSOR,   "processor"),
        (WEB_BACKEND, "web-backend"),
    ]:
        r = httpx.get(f"{url}/health", timeout=5)
        assert r.status_code == 200, f"{name} unhealthy: {r.text}"
        assert r.json()["ok"] is True, f"{name} returned ok=False"


@skip
def test_web_dashboard_structure():
    r = httpx.get(f"{WEB_BACKEND}/api/dashboard", timeout=5)
    assert r.status_code == 200
    data = r.json()
    assert "device"   in data, "dashboard missing 'device'"
    assert "services" in data, "dashboard missing 'services'"
    assert len(data["services"]) >= 2


@skip
def test_collector_status_api():
    r = httpx.get(f"{COLLECTOR}/status", timeout=5)
    assert r.status_code == 200
    assert "connected" in r.json()


@skip
def test_processor_jobs_api():
    r = httpx.get(f"{PROCESSOR}/jobs", timeout=5)
    assert r.status_code == 200
    assert "jobs" in r.json()
