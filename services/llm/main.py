# services/llm/main.py
import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from shared.db import get_session_factory, Job, Segment
from services.collector.events import EventBroadcaster
from services.processor.job_runner import make_job, run_job

DB_PATH          = os.environ.get("DB_PATH",          "/mnt/parrot-recordings/parrot.db")
OLLAMA_URL       = os.environ.get("OLLAMA_URL",        "http://localhost:11434")
WEB_BACKEND_URL  = os.environ.get("WEB_BACKEND_URL",  "http://192.168.1.123:8000")

db_factory  = get_session_factory(DB_PATH)
broadcaster = EventBroadcaster()


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(title="llm-service", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"ok": True, "version": "1.0", "service": "llm"}


@app.get("/models")
async def list_models():
    import httpx
    try:
        async with httpx.AsyncClient(timeout=5.0) as c:
            r = await c.get(f"{OLLAMA_URL}/api/tags")
            models = [m["name"] for m in r.json().get("models", [])]
            return {"models": models}
    except Exception:
        return {"models": [], "error": "ollama unreachable"}


@app.post("/models/pull")
async def pull_model(body: dict):
    import httpx
    name = body.get("model_name")
    if not name:
        return JSONResponse({"error": "model_name required"}, status_code=400)
    try:
        async with httpx.AsyncClient(timeout=300.0) as c:
            r = await c.post(f"{OLLAMA_URL}/api/pull", json={"name": name})
            return {"ok": True, "status": r.json().get("status")}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/jobs/label")
async def start_label(body: dict):
    segment_ids     = body.get("segment_ids", [])
    model           = body.get("model", "qwen2.5:7b")
    prompt_template = body.get("prompt_template")
    if not segment_ids:
        return JSONResponse({"error": "segment_ids required"}, status_code=400)

    job_id = make_job("label", body, db_factory)
    from services.llm.labeler import batch_label

    def _run(progress_cb=None):
        import asyncio as _aio
        return _aio.run(batch_label(segment_ids, model, prompt_template,
                                    db_factory, WEB_BACKEND_URL, progress_cb))

    asyncio.create_task(run_job(job_id, _run, (), db_factory, broadcaster))
    return {"job_id": job_id, "status": "queued"}


@app.post("/jobs/transcribe")
async def start_transcribe(body: dict):
    segment_ids   = body.get("segment_ids", [])
    whisper_model = body.get("whisper_model", "whisper")
    if not segment_ids:
        return JSONResponse({"error": "segment_ids required"}, status_code=400)

    job_id = make_job("transcribe", body, db_factory)
    from services.llm.transcriber import transcribe

    def _run(progress_cb=None):
        import asyncio as _aio
        with db_factory() as s:
            segs = s.query(Segment)\
                    .filter(Segment.segment_id.in_(segment_ids)).all()
        results = {}
        for i, seg in enumerate(segs):
            text = _aio.run(transcribe(seg.file_wav or "", model=whisper_model))
            with db_factory() as s:
                db_seg = s.get(Segment, seg.segment_id)
                if db_seg:
                    db_seg.llm_transcript = text
                    s.commit()
            results[seg.segment_id] = text
            if progress_cb:
                progress_cb(int((i + 1) / len(segs) * 100), f"{i+1}/{len(segs)}")
        return results

    asyncio.create_task(run_job(job_id, _run, (), db_factory, broadcaster))
    return {"job_id": job_id, "status": "queued"}


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    with db_factory() as s:
        job = s.get(Job, job_id)
    if not job:
        return JSONResponse({"error": "not found"}, status_code=404)
    return {
        "job_id":   job.job_id,  "type":     job.type,
        "status":   job.status,  "progress": job.progress,
        "error":    job.error,
    }


@app.get("/events")
async def sse_events():
    q = broadcaster.subscribe()
    return StreamingResponse(broadcaster.stream(q),
                              media_type="text/event-stream",
                              headers={"Cache-Control": "no-cache"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("services.llm.main:app", host="0.0.0.0", port=8201, reload=True)
