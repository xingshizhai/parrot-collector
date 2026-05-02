# services/web_backend/routers/media.py
"""媒体库 API：列举/流式传输/缩略图/删除录制 MP4 文件。"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from shared.app_config import config
from shared.db import get_session_factory, RecordingSession

router = APIRouter(prefix="/api/media", tags=["media"])

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
CHUNK  = 1024 * 256  # 256 KB per read chunk

_db_factory = None


def _get_db():
    global _db_factory
    if _db_factory is None:
        _db_factory = get_session_factory(config.db_path)
    return _db_factory


def _find_mp4(session_id: str) -> Optional[Path]:
    """从 DB 或文件系统找到 MP4 路径。"""
    if not re.fullmatch(r'[A-Za-z0-9_\-]+', session_id):
        return None
    try:
        with _get_db()() as s:
            row = s.get(RecordingSession, session_id)
            if row and row.file_mp4:
                p = Path(row.file_mp4).resolve()
                if p.is_relative_to(Path(config.data_dir).resolve()) and p.exists():
                    return p
    except Exception:
        pass
    # fallback：扫描 data_dir
    for mp4 in Path(config.data_dir).rglob(f"parrot_{session_id}.mp4"):
        if mp4.is_relative_to(Path(config.data_dir).resolve()):
            return mp4
    return None


@router.get("")
def list_media(date: Optional[str] = None, page: int = 1, limit: int = 20):
    """列举录制文件，按日期降序。支持 ?date=YYYY-MM-DD 过滤。"""
    files = []
    root = Path(config.data_dir)
    for mp4 in sorted(root.rglob("parrot_*.mp4"), reverse=True):
        session_id = mp4.stem.replace("parrot_", "")
        try:
            rel = mp4.relative_to(root)
            if len(rel.parts) >= 4:  # YYYY/MM/DD/filename
                file_date = "/".join(rel.parts[:3])
            else:
                file_date = "unknown"
        except ValueError:
            file_date = "unknown"
        if date and not file_date.startswith(date.replace("-", "/")):
            continue
        stat = mp4.stat()
        meta   = {}
        json_p = mp4.with_suffix(".json")
        if json_p.exists():
            try:
                meta = json.loads(json_p.read_text())
            except Exception:
                pass
        files.append({
            "session_id":    session_id,
            "date":          file_date.replace("/", "-"),
            "size_bytes":    stat.st_size,
            "duration_s":    meta.get("duration_ms", 0) // 1000,
            "resolution":    meta.get("resolution", ""),
            "created_at":    stat.st_mtime,
            "has_thumbnail": True,
        })

    total  = len(files)
    offset = (page - 1) * limit
    return {"files": files[offset:offset + limit], "total": total, "page": page}


@router.get("/{session_id}/stream")
async def stream_mp4(session_id: str, request: Request):
    """流式传输 MP4，支持 Range 请求（进度条拖动）。"""
    mp4 = _find_mp4(session_id)
    if not mp4:
        return JSONResponse({"error": "not found"}, status_code=404)

    file_size = mp4.stat().st_size
    range_hdr = request.headers.get("Range")

    if range_hdr:
        try:
            unit, rng = range_hdr.split("=")
            start_s, end_s = rng.split("-")
            start = int(start_s)
            end   = int(end_s) if end_s else file_size - 1
        except (ValueError, AttributeError):
            return JSONResponse({"error": "invalid range"}, status_code=416)

        end     = min(end, file_size - 1)
        if start > end:
            return JSONResponse({"error": "invalid range"}, status_code=416)
        length  = end - start + 1

        async def file_range():
            with open(mp4, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    data = f.read(min(CHUNK, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        return StreamingResponse(
            file_range(),
            status_code=206,
            media_type="video/mp4",
            headers={
                "Content-Range":  f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(length),
                "Accept-Ranges":  "bytes",
            },
        )
    else:
        async def full_file():
            with open(mp4, "rb") as f:
                while True:
                    data = f.read(CHUNK)
                    if not data:
                        break
                    yield data

        return StreamingResponse(
            full_file(),
            media_type="video/mp4",
            headers={
                "Content-Length": str(file_size),
                "Accept-Ranges":  "bytes",
            },
        )


@router.get("/{session_id}/thumbnail")
def thumbnail(session_id: str):
    """提取 MP4 首帧作为 JPEG 封面图。"""
    mp4 = _find_mp4(session_id)
    if not mp4:
        return JSONResponse({"error": "not found"}, status_code=404)
    try:
        result = subprocess.run(
            [FFMPEG, "-y", "-i", str(mp4),
             "-vframes", "1", "-f", "image2",
             "-c:v", "mjpeg", "-q:v", "5", "pipe:1"],
            capture_output=True, timeout=10,
        )
        if result.returncode == 0 and result.stdout:
            return Response(content=result.stdout, media_type="image/jpeg")
    except Exception:
        pass
    return JSONResponse({"error": "thumbnail failed"}, status_code=500)


@router.delete("/{session_id}")
def delete_media(session_id: str):
    """删除 MP4 文件和对应的 JSON 元数据。"""
    mp4 = _find_mp4(session_id)
    if not mp4:
        return JSONResponse({"error": "not found"}, status_code=404)

    deleted = []
    for suffix in [".mp4", ".json"]:
        p = mp4.with_suffix(suffix)
        if p.exists():
            p.unlink()
            deleted.append(str(p))

    try:
        with _get_db()() as s:
            row = s.get(RecordingSession, session_id)
            if row:
                row.file_mp4 = None
                s.commit()
    except Exception:
        pass

    return {"ok": True, "deleted": deleted}
