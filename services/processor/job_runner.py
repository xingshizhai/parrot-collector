# services/processor/job_runner.py
"""ThreadPoolExecutor 任务队列。"""

import asyncio
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy.exc import OperationalError
from shared.db import Job

logger = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2)


def make_job(type_: str, params: dict, db_factory) -> str:
    job_id = str(uuid.uuid4())[:8]
    with db_factory() as s:
        s.add(Job(
            job_id=job_id,
            type=type_,
            service="processor",
            status="queued",
            params_json=str(params),
        ))
        s.commit()
    return job_id


async def run_job(
    job_id: str,
    fn: Callable,
    args: tuple,
    db_factory,
    broadcaster,
):
    """在线程池执行 fn(*args, progress_cb=...)，通过 SSE 推进度。"""
    loop = asyncio.get_event_loop()

    def _update(progress: int, stage: str = ""):
        try:
            with db_factory() as s:
                job = s.get(Job, job_id)
                if job:
                    job.progress = progress
                    s.commit()
        except OperationalError:
            pass
        asyncio.run_coroutine_threadsafe(
            broadcaster.publish("job_update", {
                "job_id": job_id, "status": "running",
                "progress": progress, "stage": stage,
            }),
            loop,
        )

    with db_factory() as s:
        job = s.get(Job, job_id)
        if job:
            job.status = "running"
            s.commit()

    await broadcaster.publish("job_update", {
        "job_id": job_id, "status": "running", "progress": 0})

    try:
        result = await loop.run_in_executor(
            _pool, lambda: fn(*args, progress_cb=_update))
        with db_factory() as s:
            job = s.get(Job, job_id)
            if job:
                job.status = "done"
                job.progress = 100
                job.result_json = str(result)
                job.finished_at = datetime.now(timezone.utc)
                s.commit()
        await broadcaster.publish("job_update", {
            "job_id": job_id, "status": "done", "progress": 100})
    except Exception as e:
        logger.exception("Job %s failed", job_id)
        with db_factory() as s:
            job = s.get(Job, job_id)
            if job:
                job.status = "failed"
                job.error = str(e)
                job.finished_at = datetime.now(timezone.utc)
                s.commit()
        await broadcaster.publish("job_update", {
            "job_id": job_id, "status": "failed", "error": str(e)})
