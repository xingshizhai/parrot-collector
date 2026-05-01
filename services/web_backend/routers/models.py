import httpx
from fastapi import APIRouter
from fastapi.responses import Response, JSONResponse
from services.web_backend.aggregator import proxy_get, config

router = APIRouter(prefix="/api/models", tags=["models"])


@router.get("")
async def list_models():
    try:
        return await proxy_get(f"{config.training_url}/models")
    except Exception:
        return {"models": [], "error": "training service unreachable"}


@router.get("/{model_id}/download")
async def download_model(model_id: str):
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.get(f"{config.training_url}/models/{model_id}/download")
            if r.status_code != 200:
                return JSONResponse({"error": "not found"}, status_code=404)
            return Response(
                content=r.content,
                media_type="application/octet-stream",
                headers={"Content-Disposition":
                         f"attachment; filename=model_{model_id}.tflite"})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=503)
