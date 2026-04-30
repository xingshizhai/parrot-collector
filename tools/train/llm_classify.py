"""LLM-assisted audio classification (Phase 1.2).

Uses Whisper transcription to detect human speech, then classifies
audio using the trained model. Compares with rule-based results and
flags inconsistencies for manual review.
"""

import sys
import os
from abc import ABC, abstractmethod
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))


# ---------------------------------------------------------------------------
# Abstract backend interface
# ---------------------------------------------------------------------------

class ModelBackend(ABC):
    """Abstract backend for LLM-assisted audio classification."""

    @abstractmethod
    def classify_audio(self, wav_path: str) -> dict:
        """Classify audio content.

        Args:
            wav_path: Path to WAV file.

        Returns:
            {"label": str, "confidence": float}
        """

    @abstractmethod
    def transcribe(self, wav_path: str) -> str:
        """Speech recognition to exclude human voice.

        Args:
            wav_path: Path to WAV file.

        Returns:
            Transcribed text (empty string if no speech detected).
        """


# ---------------------------------------------------------------------------
# Local Whisper backend (HuggingFace Transformers)
# ---------------------------------------------------------------------------

class LocalWhisperBackend(ModelBackend):
    """HuggingFace Whisper for local transcription.

    Uses `openai/whisper-base` (or a smaller variant) for speech
    recognition. Requires the `transformers` package.
    """

    def __init__(
        self,
        model_name: str = "openai/whisper-base",
        device: str = None,
        speech_threshold: float = 0.5,
    ):
        """Initialize local Whisper pipeline.

        Args:
            model_name: HuggingFace model identifier.
            device: Torch device ("cuda", "cpu", or None for auto-detect).
            speech_threshold: Minimum transcription confidence to label
                as human_voice.
        """
        from transformers import pipeline
        import torch

        if device is None:
            device = "cuda" if torch.cuda.is_available() else "cpu"

        self._pipe = pipeline(
            "automatic-speech-recognition",
            model=model_name,
            device=0 if device == "cuda" else -1,
        )
        self._speech_threshold = speech_threshold

    def transcribe(self, wav_path: str) -> str:
        """Transcribe speech in audio using local Whisper model."""
        result = self._pipe(wav_path)
        text = result.get("text", "").strip()
        return text

    def classify_audio(self, wav_path: str) -> dict:
        """Classify audio by transcribing and checking speech confidence.

        If Whisper produces a confident transcription, the audio is
        classified as human_voice. Otherwise returns unknown for the
        caller to handle with a secondary classifier.
        """
        text = self.transcribe(wav_path)

        # Estimate confidence from transcription length and presence
        if not text:
            return {"label": "unknown", "confidence": 0.0}

        # Heuristic: longer transcriptions with meaningful content
        # indicate higher confidence of human speech
        word_count = len(text.split())
        confidence = min(1.0, word_count / 10.0)  # Normalize: 10+ words = full confidence

        if confidence >= self._speech_threshold:
            return {"label": "human_voice", "confidence": confidence}
        else:
            return {"label": "unknown", "confidence": confidence}


# ---------------------------------------------------------------------------
# Cloud Whisper backend (OpenAI API)
# ---------------------------------------------------------------------------

class CloudWhisperBackend(ModelBackend):
    """OpenAI Whisper API for cloud-based transcription.

    Requires the `openai` Python SDK and a valid API key.
    """

    def __init__(
        self,
        api_key: str = None,
        model: str = "whisper-1",
        speech_threshold: float = 0.5,
    ):
        """Initialize OpenAI Whisper client.

        Args:
            api_key: OpenAI API key (or set OPENAI_API_KEY env var).
            model: Whisper model identifier (default "whisper-1").
            speech_threshold: Minimum transcription confidence to label
                as human_voice.
        """
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key)
        self._model = model
        self._speech_threshold = speech_threshold

    def transcribe(self, wav_path: str) -> str:
        """Transcribe speech using OpenAI Whisper API."""
        with open(wav_path, "rb") as f:
            response = self._client.audio.transcriptions.create(
                model=self._model,
                file=f,
                response_format="text",
            )
        return response.strip()

    def classify_audio(self, wav_path: str) -> dict:
        """Classify audio via Whisper API transcription."""
        text = self.transcribe(wav_path)

        if not text:
            return {"label": "unknown", "confidence": 0.0}

        word_count = len(text.split())
        confidence = min(1.0, word_count / 10.0)

        if confidence >= self._speech_threshold:
            return {"label": "human_voice", "confidence": confidence}
        else:
            return {"label": "unknown", "confidence": confidence}


# ---------------------------------------------------------------------------
# LLM classification logic
# ---------------------------------------------------------------------------

def _load_audio_model(model_path: str):
    """Load a trained Keras model for audio classification.

    Returns a callable model and the label mapping.
    """
    import tensorflow as tf

    model = tf.keras.models.load_model(model_path)

    # Try to load label map from the same directory
    model_dir = os.path.dirname(model_path) or "."
    label_map_path = os.path.join(model_dir, "label_map.json")
    if os.path.exists(label_map_path):
        import json
        with open(label_map_path, "r") as f:
            label_map = json.load(f)
        id_to_label = {int(v): k for k, v in label_map.items()}
    else:
        # Fallback: use index order
        id_to_label = {0: "parrot_call", 1: "human_voice", 2: "ambient_noise"}

    return model, id_to_label


def _classify_with_model(wav_path: str, model, id_to_label: dict) -> dict:
    """Run a single WAV through the audio classifier model.

    Returns {"label": str, "confidence": float}.
    """
    import numpy as np

    # Re-use the feature extraction from prepare_dataset
    from tools.train.prepare_dataset import extract_log_mel

    feature = extract_log_mel(wav_path)

    # Pad/truncate to expected time dimension
    target_time = model.input_shape[2]  # (batch, n_mels, time, channels)
    n_mels = model.input_shape[1]

    if feature.shape[1] < target_time:
        padded = np.zeros((n_mels, target_time), dtype=np.float32)
        padded[:, : feature.shape[1]] = feature
        feature = padded
    elif feature.shape[1] > target_time:
        feature = feature[:, :target_time]

    # Add batch and channel dimensions
    x = np.expand_dims(feature, axis=0)  # (1, n_mels, time)
    x = np.expand_dims(x, axis=-1)       # (1, n_mels, time, 1)

    pred = model.predict(x, verbose=0)[0]
    pred_label_id = int(np.argmax(pred))
    confidence = float(np.max(pred))

    return {
        "label": id_to_label.get(pred_label_id, f"class_{pred_label_id}"),
        "confidence": confidence,
    }


def llm_classify(
    wav_path: str,
    backend: ModelBackend,
    rule_result: dict,
    audio_model_path: str = None,
) -> dict:
    """Classify audio with LLM-assisted pipeline.

    Workflow:
    1. Run Whisper transcription to detect human speech.
    2. If speech is detected with high confidence -> label as human_voice.
    3. Otherwise, run the audio classifier model (if provided).
    4. Compare the LLM-assisted result with the rule-based result.
    5. Flag inconsistencies for manual review.

    Args:
        wav_path: Path to WAV file to classify.
        backend: ModelBackend implementation (LocalWhisperBackend or
            CloudWhisperBackend).
        rule_result: Dict from rule-based classifier:
            {"label": str, "confidence": float}.
        audio_model_path: Optional path to trained Keras model (.keras).
            If None, falls back to Whisper-based classification only.

    Returns:
        {
            "llm_label": str,
            "llm_confidence": float,
            "rule_label": str,
            "rule_confidence": float,
            "consistent": bool,
            "needs_review": bool,
            "source": "llm",
            "transcription": str,
            "audio_model_label": str or None,
        }
    """
    # Step 1: Transcribe to detect human speech
    transcription = backend.transcribe(wav_path)

    # Step 2: Classify via Whisper transcription
    whisper_result = backend.classify_audio(wav_path)

    # Step 3: If Whisper didn't detect speech, use audio model
    audio_model_label = None
    if whisper_result["label"] == "unknown" and audio_model_path:
        try:
            model, id_to_label = _load_audio_model(audio_model_path)
            model_result = _classify_with_model(wav_path, model, id_to_label)
            audio_model_label = model_result["label"]
            llm_label = model_result["label"]
            llm_confidence = model_result["confidence"]
        except Exception as e:
            print(f"  WARNING: Audio model classification failed: {e}")
            llm_label = "unknown"
            llm_confidence = 0.0
    else:
        llm_label = whisper_result["label"]
        llm_confidence = whisper_result["confidence"]

    # If transcription produced text but label is still unknown,
    # mark as human_voice with low confidence
    if llm_label == "unknown" and transcription:
        llm_label = "human_voice"
        llm_confidence = max(llm_confidence, 0.3)

    # Step 4: Compare with rule-based result
    rule_label = rule_result.get("label", "unknown")
    rule_confidence = rule_result.get("confidence", 0.0)

    consistent = llm_label == rule_label

    # Flag for review when:
    # - Labels disagree
    # - LLM confidence is low (< 0.5)
    # - Rule confidence is high but LLM disagrees
    needs_review = (
        not consistent
        or llm_confidence < 0.5
        or (rule_confidence > 0.8 and not consistent)
    )

    return {
        "llm_label": llm_label,
        "llm_confidence": round(llm_confidence, 4),
        "rule_label": rule_label,
        "rule_confidence": round(rule_confidence, 4),
        "consistent": consistent,
        "needs_review": needs_review,
        "source": "llm",
        "transcription": transcription,
        "audio_model_label": audio_model_label,
    }


# ---------------------------------------------------------------------------
# Batch classification CLI
# ---------------------------------------------------------------------------

def classify_batch(
    wav_paths: list,
    backend: ModelBackend,
    audio_model_path: str = None,
    output_path: str = None,
) -> list:
    """Classify a batch of WAV files.

    Args:
        wav_paths: List of WAV file paths.
        backend: ModelBackend for transcription.
        audio_model_path: Optional path to trained audio model.
        output_path: Optional path to write results as JSON.

    Returns:
        List of result dicts (one per WAV file).
    """
    results = []
    for i, wav_path in enumerate(wav_paths):
        print(f"[{i + 1}/{len(wav_paths)}] Processing {wav_path}...")

        # Rule-based result placeholder (would come from existing pipeline)
        rule_result = {"label": "unknown", "confidence": 0.0}

        result = llm_classify(wav_path, backend, rule_result, audio_model_path)
        result["wav_path"] = wav_path
        results.append(result)

        if result["needs_review"]:
            print(f"  -> NEEDS REVIEW: {result['llm_label']} "
                  f"(rule said: {result['rule_label']})")
        else:
            print(f"  -> {result['llm_label']} (consistent)")

    if output_path:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        import json
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved to: {output_path}")

    return results


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="LLM-assisted audio classification."
    )
    parser.add_argument(
        "wav_paths", nargs="+", help="WAV files to classify"
    )
    parser.add_argument(
        "--backend",
        choices=["local", "cloud"],
        default="local",
        help="Whisper backend: 'local' (HuggingFace) or 'cloud' (OpenAI API)",
    )
    parser.add_argument(
        "--model", default=None,
        help="Path to trained audio model (.keras) for secondary classification",
    )
    parser.add_argument(
        "--output", default=None,
        help="Output JSON file for batch results",
    )
    args = parser.parse_args()

    # Initialize backend
    if args.backend == "local":
        backend = LocalWhisperBackend()
    else:
        backend = CloudWhisperBackend()

    results = classify_batch(
        args.wav_paths,
        backend,
        audio_model_path=args.model,
        output_path=args.output,
    )

    # Summary
    n_review = sum(1 for r in results if r["needs_review"])
    n_consistent = sum(1 for r in results if r["consistent"])
    print(f"\nSummary: {len(results)} files, {n_consistent} consistent, "
          f"{n_review} need review")


if __name__ == "__main__":
    main()
