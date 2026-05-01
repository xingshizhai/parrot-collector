# services/web_backend/aggregator.py
"""httpx 调用上游服务，超时快速失败。"""

import asyncio
import httpx

from services.web_backend.config import config

_TIMEOUT = httpx.Timeout(5.0)
_SHORT   = httpx.Timeout(2.0)


async def get_service_health(url: str, name: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=_SHORT) as c:
            r = await c.get(f"{url}/health")
            return {"service": name, "ok": r.json().get("ok", False), "url": url}
    except Exception:
        return {"service": name, "ok": False, "url": url}


async def get_collector_status() -> dict:
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            r = await c.get(f"{config.collector_url}/status")
            return r.json()
    except Exception:
        return {"connected": False, "error": "unreachable"}


async def get_dashboard() -> dict:
    collector_task = asyncio.create_task(get_collector_status())
    health_tasks = [
        asyncio.create_task(get_service_health(config.collector_url, "collector")),
        asyncio.create_task(get_service_health(config.processor_url, "processor")),
        asyncio.create_task(get_service_health(config.training_url,  "training")),
        asyncio.create_task(get_service_health(config.llm_url,       "llm")),
    ]
    device   = await collector_task
    services = list(await asyncio.gather(*health_tasks))
    return {"device": device, "services": services}


async def proxy_get(url: str, params: dict = None) -> dict:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
        r = await c.get(url, params=params)
        return r.json()


async def proxy_post(url: str, body: dict) -> dict:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
        r = await c.post(url, json=body)
        return r.json()
