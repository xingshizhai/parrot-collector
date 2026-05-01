import httpx
from fastapi import APIRouter
from services.web_backend.aggregator import proxy_get, proxy_post, config

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get("")
async def list_sessions(page: int = 1, limit: int = 20):
    return await proxy_get(f"{config.collector_url}/sessions",
                           {"page": page, "limit": limit})


@router.get("/{session_id}")
async def get_session(session_id: str):
    return await proxy_get(f"{config.collector_url}/sessions/{session_id}")


@router.post("/{session_id}/reprocess")
async def reprocess(session_id: str):
    return await proxy_post(f"{config.processor_url}/jobs/analyze",
                            {"session_id": session_id})


@router.delete("/{session_id}")
async def delete_session(session_id: str):
    async with httpx.AsyncClient(timeout=10.0) as c:
        r = await c.delete(f"{config.collector_url}/sessions/{session_id}")
        return r.json()
