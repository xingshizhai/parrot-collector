import re
import httpx as _httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response
from shared.db import get_session_factory, Segment
from shared.app_config import config

router = APIRouter(prefix="/api/segments", tags=["segments"])
_db_factory = None


def _get_db():
    global _db_factory
    if _db_factory is None:
        _db_factory = get_session_factory(config.db_path)
    return _db_factory


@router.get("")
def list_segments(session_id: str = None, label: str = None,
                  page: int = 1, limit: int = 50):
    offset = (page - 1) * limit
    with _get_db()() as s:
        q = s.query(Segment)
        if session_id:
            q = q.filter(Segment.session_id == session_id)
        if label:
            q = q.filter(Segment.label == label)
        rows = q.order_by(Segment.start_ms).offset(offset).limit(limit).all()
        return {"segments": [_seg(r) for r in rows]}


@router.post("/{segment_id}/label")
def set_label(segment_id: str, body: dict):
    label = body.get("label")
    if not label:
        return JSONResponse({"error": "label required"}, status_code=400)
    with _get_db()() as s:
        seg = s.get(Segment, segment_id)
        if not seg:
            return JSONResponse({"error": "not found"}, status_code=404)
        seg.label            = label
        seg.label_source     = "human"
        seg.label_confidence = 1.0
        seg.reviewed         = True
        s.commit()
    return {"ok": True, "segment_id": segment_id, "label": label}


@router.get("/{segment_id}/audio")
async def get_segment_audio(segment_id: str):
    """代理 processor-service 的片段音频文件。"""
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', segment_id):
        return JSONResponse({"error": "not found"}, status_code=404)
    try:
        async with _httpx.AsyncClient(timeout=10.0) as c:
            r = await c.get(f"{config.processor_url}/segments/{segment_id}/audio")
            if r.status_code == 404:
                return JSONResponse({"error": "not found"}, status_code=404)
            if r.status_code >= 400:
                return JSONResponse({"error": "upstream error"}, status_code=503)
            return Response(content=r.content, media_type="audio/wav")
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=503)


def _seg(s: Segment) -> dict:
    return {
        "segment_id":       s.segment_id,
        "session_id":       s.session_id,
        "start_ms":         s.start_ms,
        "end_ms":           s.end_ms,
        "duration_ms":      s.duration_ms,
        "label":            s.label,
        "label_source":     s.label_source,
        "label_confidence": s.label_confidence,
        "reviewed":         s.reviewed,
    }
