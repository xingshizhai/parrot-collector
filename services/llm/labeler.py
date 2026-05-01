# services/llm/labeler.py
"""通过 Ollama REST API 对片段进行批量 LLM 标注。"""

import json
import logging
import os
from typing import Callable, Optional

import httpx

logger = logging.getLogger(__name__)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")

DEFAULT_PROMPT = """\
你是鹦鹉音频分类专家。请根据以下音频片段信息判断类别：
- parrot_call：鹦鹉叫声或鸣叫
- human_voice：人类说话声音
- ambient_noise：环境噪音或背景音

片段信息：
- 时长：{duration_ms}ms
- RMS 均值：{rms_mean:.4f}
- 频谱质心：{centroid_mean:.1f} Hz

只回答类别名称（parrot_call、human_voice 或 ambient_noise），不要有其他内容。"""


async def label_one(segment_info: dict, model: str,
                    prompt_template: Optional[str] = None) -> dict:
    """对单个片段调用 Ollama 获取标签。"""
    tpl = prompt_template or DEFAULT_PROMPT
    features = {}
    if segment_info.get("features_json"):
        try:
            features = json.loads(segment_info["features_json"])
        except Exception:
            pass

    frames       = features.get("frames", [])
    rms_vals     = [f.get("rms", 0)      for f in frames]
    centroid_vals = [f.get("centroid", 0) for f in frames]
    rms_mean     = sum(rms_vals)      / max(len(rms_vals),      1)
    centroid_mean = sum(centroid_vals) / max(len(centroid_vals), 1)

    prompt = tpl.format(
        duration_ms=segment_info.get("duration_ms", 0),
        rms_mean=rms_mean,
        centroid_mean=centroid_mean,
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.post(f"{OLLAMA_URL}/api/generate",
                             json={"model": model, "prompt": prompt, "stream": False})
            text = r.json().get("response", "").strip().lower()
    except Exception as e:
        logger.error("Ollama call failed: %s", e)
        return {"label": "ambient_noise", "confidence": 0.0, "error": str(e)}

    label = "ambient_noise"
    if "parrot_call"  in text: label = "parrot_call"
    elif "human_voice" in text: label = "human_voice"
    return {"label": label, "confidence": 0.85}


async def batch_label(segment_ids: list[str], model: str,
                      prompt_template: Optional[str],
                      db_factory, web_backend_url: str,
                      progress_cb: Optional[Callable] = None) -> dict:
    """批量标注，结果通过 web-backend API 写回。"""
    import httpx as hx
    from shared.db import Segment

    with db_factory() as s:
        segs = {seg.segment_id: seg
                for seg in s.query(Segment)
                              .filter(Segment.segment_id.in_(segment_ids)).all()}

    total, done, errors = len(segment_ids), 0, 0
    for seg_id in segment_ids:
        seg = segs.get(seg_id)
        if not seg:
            done += 1
            continue
        result = await label_one(
            {"segment_id": seg.segment_id,
             "duration_ms": seg.duration_ms,
             "features_json": seg.features_json},
            model=model, prompt_template=prompt_template)

        if "error" not in result:
            try:
                async with hx.AsyncClient(timeout=5.0) as c:
                    await c.post(
                        f"{web_backend_url}/api/segments/{seg_id}/label",
                        json={"label": result["label"],
                              "note": f"llm:{model}"})
            except Exception as e:
                logger.warning("Failed to write label: %s", e)
                errors += 1
        else:
            errors += 1

        done += 1
        if progress_cb:
            progress_cb(int(done / total * 100), f"{done}/{total}")

    return {"total": total, "done": done, "errors": errors}
