# services/processor/main.py
import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from shared.db import get_session_factory, Job, RecordingSession, Segment
from services.processor.events import broadcaster
from services.processor.job_runner import make_job, run_job
from services.processor.audio_analysis import extract_features
from services.processor.segmentation import segment_wav

DB_PATH    = os.environ.get("DB_PATH",    "recordings/parrot.db")
OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "recordings")

db_factory = get_session_factory(DB_PATH)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(title="processor-service", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"ok": True, "version": "1.0", "service": "processor"}


@app.post("/jobs/analyze")
async def jobs_analyze(body: dict):
    session_id = body.get("session_id")
    if not session_id:
        return JSONResponse({"error": "session_id required"}, status_code=400)
    with db_factory() as s:
        sess = s.get(RecordingSession, session_id)
        if not sess:
            return JSONResponse({"error": "session not found"}, status_code=404)
        wav = sess.file_wav
    if not wav or not os.path.exists(wav):
        return JSONResponse({"error": "WAV file not found"}, status_code=404)

    job_id = make_job("analyze", {"session_id": session_id}, db_factory)

    def _run(progress_cb=None):
        return extract_features(wav, progress_cb=progress_cb)

    asyncio.create_task(run_job(job_id, _run, (), db_factory, broadcaster))
    return {"job_id": job_id, "status": "queued"}


@app.post("/jobs/segment")
async def jobs_segment(body: dict):
    session_id    = body.get("session_id")
    threshold_db  = float(body.get("threshold_db", -50.0))
    min_silence_s = float(body.get("min_silence_s", 2.0))
    if not session_id:
        return JSONResponse({"error": "session_id required"}, status_code=400)
    with db_factory() as s:
        sess = s.get(RecordingSession, session_id)
        if not sess:
            return JSONResponse({"error": "session not found"}, status_code=404)
        wav = sess.file_wav
    if not wav or not os.path.exists(wav):
        return JSONResponse({"error": "WAV file not found"}, status_code=404)

    job_id  = make_job("segment", {"session_id": session_id}, db_factory)
    seg_dir = os.path.join(OUTPUT_DIR, "segments", session_id)

    def _run(progress_cb=None):
        segs = segment_wav(wav, seg_dir, threshold_db, min_silence_s,
                           progress_cb=progress_cb)
        with db_factory() as s:
            for seg in segs:
                s.merge(Segment(
                    segment_id=seg["segment_id"],
                    session_id=session_id,
                    start_ms=seg["start_ms"],
                    end_ms=seg["end_ms"],
                    duration_ms=seg["duration_ms"],
                    file_wav=seg["file_wav"],
                ))
            sess = s.get(RecordingSession, session_id)
            if sess:
                sess.process_status = "done"
            s.commit()
        return {"count": len(segs)}

    asyncio.create_task(run_job(job_id, _run, (), db_factory, broadcaster))
    return {"job_id": job_id, "status": "queued"}


@app.get("/jobs")
def list_jobs():
    with db_factory() as s:
        rows = (s.query(Job)
                 .filter(Job.service == "processor")
                 .order_by(Job.created_at.desc())
                 .limit(50).all())
        return {"jobs": [_job_dict(j) for j in rows]}


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    with db_factory() as s:
        job = s.get(Job, job_id)
    if not job:
        return JSONResponse({"error": "Not found"}, status_code=404)
    return _job_dict(job)


@app.get("/segments")
def list_segments(session_id: str = None, label: str = None):
    with db_factory() as s:
        q = s.query(Segment)
        if session_id:
            q = q.filter(Segment.session_id == session_id)
        if label:
            q = q.filter(Segment.label == label)
        rows = q.order_by(Segment.start_ms).limit(200).all()
        return {"segments": [_seg_dict(r) for r in rows]}


@app.get("/segments/{segment_id}/audio")
def segment_audio(segment_id: str):
    with db_factory() as s:
        seg = s.get(Segment, segment_id)
    if not seg or not seg.file_wav or not os.path.exists(seg.file_wav):
        return JSONResponse({"error": "Not found"}, status_code=404)
    return FileResponse(seg.file_wav, media_type="audio/wav")


@app.get("/events")
async def sse_events():
    q = broadcaster.subscribe()
    return StreamingResponse(broadcaster.stream(q),
                              media_type="text/event-stream",
                              headers={"Cache-Control": "no-cache"})


def _job_dict(j: Job) -> dict:
    return {
        "job_id": j.job_id, "type": j.type, "service": j.service,
        "status": j.status, "progress": j.progress,
        "error": j.error, "created_at": str(j.created_at),
    }


def _seg_dict(s: Segment) -> dict:
    return {
        "segment_id": s.segment_id, "session_id": s.session_id,
        "start_ms": s.start_ms, "end_ms": s.end_ms,
        "duration_ms": s.duration_ms, "file_wav": s.file_wav,
        "label": s.label, "label_source": s.label_source,
        "label_confidence": s.label_confidence, "reviewed": s.reviewed,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("services.processor.main:app", host="0.0.0.0", port=8101, reload=True)
