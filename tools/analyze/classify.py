"""
Rule-based and ML audio classifier for parrot call detection.

Two-step classification:
1. Rule filter: checks frequency range (1-8kHz), RMS threshold, duration
2. ML classifier: scikit-learn RandomForest on MFCC features

Classes: parrot_call, human_voice, ambient_noise
"""

from pathlib import Path

import librosa
import librosa.feature
import numpy as np
import soundfile as sf


class RuleClassifier:
    """Rule-based parrot call detector.

    Checks:
    - RMS energy > threshold
    - Dominant frequency energy in 1-8kHz (parrot vocal range)
    - Segment duration > 50ms
    """

    def __init__(
        self,
        rms_threshold_db: float = -40.0,
        freq_low: float = 1000.0,
        freq_high: float = 8000.0,
        min_duration_ms: float = 50.0,
    ):
        self.rms_threshold_db = rms_threshold_db
        self.freq_low = freq_low
        self.freq_high = freq_high
        self.min_duration_ms = min_duration_ms

    def classify(self, wav_path: str) -> dict:
        """Classify a WAV file using rule-based detection.

        Args:
            wav_path: Path to WAV file.

        Returns:
            {"label": "parrot_call", "confidence": 0.85, "rules_triggered": [...]}
        """
        y, sr = librosa.load(wav_path, sr=None)

        duration_ms = len(y) / sr * 1000.0

        # Rule 1: Duration check
        rules_triggered = []
        rules_passed = 0
        total_rules = 3

        if duration_ms >= self.min_duration_ms:
            rules_triggered.append("duration_ok")
            rules_passed += 1

        # Rule 2: RMS energy check
        rms = librosa.feature.rms(y=y)
        rms_db = librosa.amplitude_to_db(rms, ref=1.0).flatten()
        mean_rms_db = float(np.mean(rms_db))

        if mean_rms_db >= self.rms_threshold_db:
            rules_triggered.append("rms_above_threshold")
            rules_passed += 1

        # Rule 3: Frequency range check (dominant energy in 1-8kHz)
        D = np.abs(librosa.stft(y))
        freqs = librosa.fft_frequencies(sr=sr)

        # Compute energy per frequency bin
        energy_per_bin = np.sum(D, axis=1)

        # Energy in parrot range vs total energy
        parrot_mask = (freqs >= self.freq_low) & (freqs <= self.freq_high)
        parrot_energy = np.sum(energy_per_bin[parrot_mask])
        total_energy = np.sum(energy_per_bin)

        if total_energy > 0:
            parrot_ratio = parrot_energy / total_energy
        else:
            parrot_ratio = 0.0

        if parrot_ratio > 0.5:
            rules_triggered.append("freq_in_parrot_range")
            rules_passed += 1

        # Determine label and confidence
        if rules_passed == total_rules:
            label = "parrot_call"
            # Confidence scales with how far above thresholds
            rms_margin = min((mean_rms_db - self.rms_threshold_db) / 20.0, 1.0)
            freq_margin = min((parrot_ratio - 0.5) * 2.0, 1.0)
            confidence = round(0.6 + 0.2 * rms_margin + 0.2 * freq_margin, 2)
            confidence = min(confidence, 0.99)
        elif rules_passed >= 2:
            label = "human_voice"
            confidence = round(0.4 + 0.1 * rules_passed, 2)
        else:
            label = "ambient_noise"
            confidence = round(1.0 - 0.15 * rules_passed, 2)

        return {
            "label": label,
            "confidence": confidence,
            "rules_triggered": rules_triggered,
            "rules_passed": f"{rules_passed}/{total_rules}",
            "mean_rms_db": round(mean_rms_db, 2),
            "parrot_frequency_ratio": round(parrot_ratio, 4),
            "duration_ms": round(duration_ms, 2),
        }


class MLClassifier:
    """scikit-learn RandomForest classifier trained on MFCC features."""

    def __init__(self, model_path: str = None, n_estimators: int = 100):
        self.model = None
        self.n_estimators = n_estimators

        if model_path and Path(model_path).exists():
            import joblib

            self.model = joblib.load(model_path)

    def _extract_mfcc(self, wav_path: str, n_mfcc: int = 13) -> np.ndarray:
        """Extract MFCC features from a WAV file, returning mean per coefficient."""
        y, sr = librosa.load(wav_path, sr=None)
        mfccs = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=n_mfcc)
        # Return mean across time for each coefficient
        return np.mean(mfccs, axis=1)

    def train(self, X: np.ndarray, y: np.ndarray):
        """Train RandomForest on MFCC features.

        Args:
            X: Feature matrix of shape (n_samples, n_mfcc).
            y: Labels array of shape (n_samples,).
        """
        from sklearn.ensemble import RandomForestClassifier

        self.model = RandomForestClassifier(
            n_estimators=self.n_estimators, random_state=42
        )
        self.model.fit(X, y)

    def predict(self, wav_path: str) -> dict:
        """Classify a WAV file using the trained model.

        Args:
            wav_path: Path to WAV file.

        Returns:
            {"label": "parrot_call", "confidence": 0.92}

        Raises:
            RuntimeError: If no model is loaded or trained.
        """
        if self.model is None:
            raise RuntimeError(
                "No model available. Train with .train() or load with model_path."
            )

        features = self._extract_mfcc(wav_path).reshape(1, -1)
        label = self.model.predict(features)[0]
        probas = self.model.predict_proba(features)[0]
        confidence = round(float(np.max(probas)), 4)

        return {
            "label": label,
            "confidence": confidence,
            "probabilities": dict(
                zip(self.model.classes_, [round(float(p), 4) for p in probas])
            ),
        }

    def save(self, model_path: str):
        """Save model to disk.

        Args:
            model_path: Path to save the model file.

        Raises:
            RuntimeError: If no model is available to save.
        """
        if self.model is None:
            raise RuntimeError("No model to save. Train first.")

        import joblib

        Path(model_path).parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self.model, model_path)


def classify_segment(wav_path: str, ml_model: MLClassifier = None) -> dict:
    """Classify a WAV segment.

    Tries rule-based classification first. If that yields parrot_call,
    returns immediately. Otherwise falls back to ML classifier if available.

    Args:
        wav_path: Path to WAV segment file.
        ml_model: Optional trained MLClassifier instance.

    Returns:
        {"label": ..., "confidence": ..., "source": "rule"|"ml"}
    """
    rule_classifier = RuleClassifier()
    rule_result = rule_classifier.classify(wav_path)

    # If rule-based confidently says parrot_call, trust it
    if rule_result["label"] == "parrot_call" and rule_result["confidence"] > 0.7:
        rule_result["source"] = "rule"
        return rule_result

    # Otherwise try ML classifier
    if ml_model is not None:
        try:
            ml_result = ml_model.predict(wav_path)
            ml_result["source"] = "ml"
            return ml_result
        except RuntimeError:
            pass  # ML model not available

    # Fall back to rule result
    rule_result["source"] = "rule"
    return rule_result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Classify audio segments (parrot_call, human_voice, ambient_noise)."
    )
    parser.add_argument("wav_path", help="Path to WAV segment")
    parser.add_argument(
        "-m", "--model", default=None,
        help="Path to trained ML model (joblib file, optional)"
    )
    parser.add_argument(
        "--rule-only", action="store_true",
        help="Use only rule-based classification"
    )
    args = parser.parse_args()

    ml = None
    if args.model and not args.rule_only:
        ml = MLClassifier(model_path=args.model)

    result = classify_segment(args.wav_path, ml_model=ml)
    print(f"Label:      {result['label']}")
    print(f"Confidence: {result['confidence']}")
    print(f"Source:     {result['source']}")
    if "rules_triggered" in result:
        print(f"Rules:      {', '.join(result['rules_triggered'])}")
    if "probabilities" in result:
        print(f"Probabilities:")
        for cls, prob in result["probabilities"].items():
            print(f"  {cls}: {prob}")
