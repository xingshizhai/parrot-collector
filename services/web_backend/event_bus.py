# services/web_backend/event_bus.py
"""合并来自各服务的 SSE 流，向前端提供单一事件端点。"""

import asyncio
import json
import logging

import httpx

from services.collector.events import EventBroadcaster
from services.web_backend.config import config

logger = logging.getLogger(__name__)
frontend_broadcaster = EventBroadcaster()


async def _forward_sse(url: str, service_name: str):
    """持续从上游 SSE 读取并转发到前端 broadcaster。"""
    while True:
        try:
            async with httpx.AsyncClient(timeout=None) as c:
                async with c.stream("GET", f"{url}/events") as resp:
                    async for line in resp.aiter_lines():
                        if line.startswith("data:"):
                            try:
                                data = json.loads(line[5:].strip())
                                data["_source"] = service_name
                                await frontend_broadcaster.publish("service_event", data)
                            except json.JSONDecodeError:
                                pass
        except Exception as e:
            logger.debug("SSE forward error (%s): %s", service_name, e)
            await asyncio.sleep(5)


async def start_event_bus():
    """在后台启动所有 SSE 转发任务。"""
    sources = [
        (config.collector_url, "collector"),
        (config.processor_url, "processor"),
        (config.training_url,  "training"),
        (config.llm_url,       "llm"),
    ]
    for url, name in sources:
        asyncio.create_task(_forward_sse(url, name))
