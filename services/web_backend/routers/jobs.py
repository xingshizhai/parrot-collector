from fastapi import APIRouter
from services.web_backend.aggregator import proxy_get, proxy_post, config

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("")
async def list_jobs():
    result = await proxy_get(f"{config.processor_url}/jobs")
    return {"jobs": result.get("jobs", [])}


@router.post("/label")
async def trigger_label(body: dict):
    return await proxy_post(f"{config.llm_url}/jobs/label", body)


@router.post("/train")
async def trigger_train(body: dict):
    return await proxy_post(f"{config.training_url}/jobs/train", body)
