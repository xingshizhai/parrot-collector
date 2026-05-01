# services/training/main.py
import asyncio
import json
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from shared.db import get_session_factory, Job, MLModel
from services.collector.events import EventBroadcaster
from services.processor.job_runner import make_job, run_job

DB_PATH    = os.environ.get("DB_PATH",    "/mnt/parrot-recordings/parrot.db")
MODELS_DIR = os.environ.get("MODELS_DIR", "/mnt/parrot-models")

db_factory  = get_session_factory(DB_PATH)
broadcaster = EventBroadcaster()


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(title="training-service", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"ok": True, "version": "1.0", "service": "training"}


@app.get("/gpu/status")
def gpu_status():
    try:
        import pynvml
        pynvml.nvmlInit()
        count = pynvml.nvmlDeviceGetCount()
        gpus = []
        for i in range(count):
            h    = pynvml.nvmlDeviceGetHandleByIndex(i)
            util = pynvml.nvmlDeviceGetUtilizationRates(h)
            mem  = pynvml.nvmlDeviceGetMemoryInfo(h)
            temp = pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)
            gpus.append({
                "index":       i,
                "name":        pynvml.nvmlDeviceGetName(h).decode(),
                "gpu_util":    util.gpu,
                "mem_used_gb": round(mem.used  / 1024**3, 1),
                "mem_total_gb": round(mem.total / 1024**3, 1),
                "temp_c":      temp,
            })
        return {"gpus": gpus}
    except Exception as e:
        return {"gpus": [], "error": str(e)}


@app.get("/datasets")
def list_datasets():
    from services.training.dataset import list_datasets as _list
    return {"datasets": _list()}


@app.post("/jobs/train")
async def start_train(body: dict):
    dataset_id = body.get("dataset_id")
    model_type  = body.get("model_type", "cnn")
    epochs      = int(body.get("epochs", 50))
    gpu_ids     = body.get("gpu_ids", [0])
    if not dataset_id:
        return JSONResponse({"error": "dataset_id required"}, status_code=400)

    job_id = make_job("train", body, db_factory)

    def _run(progress_cb=None):
        from services.training.trainer import train_model
        result = train_model(dataset_id, model_type=model_type,
                             epochs=epochs, gpu_ids=gpu_ids,
                             progress_cb=progress_cb)
        # 写 model 元数据到 DB
        with db_factory() as s:
            s.merge(MLModel(
                model_id=result["model_id"],
                name=f"{model_type}_{dataset_id}",
                type=model_type,
                job_id=job_id,
                accuracy=result["accuracy"],
                val_loss=result["val_loss"],
                dataset_size=result["dataset_size"],
                labels_json=json.dumps(result["labels"]),
                file_tflite=result["file_tflite"],
            ))
            s.commit()
        return result

    asyncio.create_task(run_job(job_id, _run, (), db_factory, broadcaster))
    return {"job_id": job_id, "status": "queued"}


@app.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    with db_factory() as s:
        job = s.get(Job, job_id)
        if not job:
            return JSONResponse({"error": "not found"}, status_code=404)
        if job.status == "running":
            job.status = "failed"
            job.error  = "cancelled by user"
            s.commit()
    return {"ok": True}


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    with db_factory() as s:
        job = s.get(Job, job_id)
    if not job:
        return JSONResponse({"error": "not found"}, status_code=404)
    history = []
    if job.result_json:
        try:
            r = eval(job.result_json)  # stored as str(dict)
            history = r.get("history", []) if isinstance(r, dict) else []
        except Exception:
            pass
    return {
        "job_id":   job.job_id,  "status":   job.status,
        "progress": job.progress, "error":    job.error,
        "history":  history,
    }


@app.get("/models")
def list_models():
    with db_factory() as s:
        rows = (s.query(MLModel)
                 .order_by(MLModel.created_at.desc()).all())
        return {"models": [_model_dict(m) for m in rows]}


@app.get("/models/{model_id}/download")
def download_model(model_id: str):
    with db_factory() as s:
        m = s.get(MLModel, model_id)
    if not m or not m.file_tflite or not os.path.exists(m.file_tflite):
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(m.file_tflite,
                        filename=os.path.basename(m.file_tflite))


@app.get("/events")
async def sse_events():
    q = broadcaster.subscribe()
    return StreamingResponse(broadcaster.stream(q),
                              media_type="text/event-stream",
                              headers={"Cache-Control": "no-cache"})


def _model_dict(m: MLModel) -> dict:
    return {
        "model_id":    m.model_id,   "name":         m.name,
        "type":        m.type,       "accuracy":      m.accuracy,
        "val_loss":    m.val_loss,   "dataset_size":  m.dataset_size,
        "labels":      json.loads(m.labels_json) if m.labels_json else [],
        "file_tflite": m.file_tflite, "created_at":  str(m.created_at),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("services.training.main:app", host="0.0.0.0", port=8200, reload=True)
