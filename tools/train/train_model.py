"""Train small (ESP32) and large (PC) audio classification models."""

import json
import os
import sys
import argparse
from pathlib import Path

import numpy as np

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from tools.train.prepare_dataset import extract_log_mel


# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------

def _load_features_for_entry(entry: dict, n_mels: int = 128) -> np.ndarray:
    """Load WAV and extract Log-Mel for a single manifest entry.

    Returns (feature, label_id). Feature is padded/truncated to a fixed
    time dimension so all samples have the same shape.
    """
    feature = extract_log_mel(entry["wav_path"], n_mels=n_mels)
    label_id = entry["label_id"]
    return feature, label_id


def _pad_or_truncate(feature: np.ndarray, target_time: int) -> np.ndarray:
    """Pad or truncate a (n_mels, time) array to (n_mels, target_time)."""
    n_mels, time = feature.shape
    if time == target_time:
        return feature
    result = np.zeros((n_mels, target_time), dtype=np.float32)
    if time < target_time:
        result[:, :time] = feature
    else:
        result[:, :] = feature[:, :target_time]
    return result


def load_dataset(manifest: dict, split_name: str, target_time: int = 100, n_mels: int = 128):
    """Load features and labels for a split from the manifest.

    Args:
        manifest: Dict as returned by prepare_dataset().
        split_name: "train", "val", or "test".
        target_time: Fixed time dimension to pad/truncate to.
        n_mels: Number of Mel channels (must match manifest).

    Returns:
        (X, y) numpy arrays of shape (N, n_mels, target_time, 1) and (N,).
    """
    entries = manifest[split_name]
    if not entries:
        return np.empty((0, n_mels, target_time, 1)), np.empty((0,), dtype=np.int32)

    X_list, y_list = [], []
    skipped = 0
    for entry in entries:
        try:
            feature, label_id = _load_features_for_entry(entry, n_mels=n_mels)
            feature = _pad_or_truncate(feature, target_time)
            X_list.append(feature)
            y_list.append(label_id)
        except Exception as e:
            print(f"  WARNING: Skipping {entry['wav_path']}: {e}")
            skipped += 1

    if skipped:
        print(f"  Skipped {skipped} entries in {split_name}.")

    if not X_list:
        return np.empty((0, n_mels, target_time, 1)), np.empty((0,), dtype=np.int32)

    X = np.stack(X_list, axis=0).astype(np.float32)  # (N, n_mels, time, 1) already if we expand dim
    # Add channel dimension: (N, n_mels, target_time) -> (N, n_mels, target_time, 1)
    if X.ndim == 3:
        X = np.expand_dims(X, -1)
    y = np.array(y_list, dtype=np.int32)
    return X, y


def _infer_target_time(manifest: dict) -> int:
    """Infer a reasonable target time dimension from the manifest feature shapes.

    Uses the median time dimension across all entries.
    """
    times = []
    for split in ("train", "val", "test"):
        for entry in manifest.get(split, []):
            shape = entry.get("feature_shape", [])
            if len(shape) == 2:
                times.append(shape[1])
    if not times:
        return 100  # default for ~1s clip at 10ms hop
    return int(round(np.median(times)))


# ---------------------------------------------------------------------------
# Model architectures
# ---------------------------------------------------------------------------

def build_small_model(input_shape: tuple, num_classes: int):
    """Build lightweight CNN for ESP32 deployment.

    Architecture: Conv2D(16, 3x3) -> BatchNorm -> ReLU -> MaxPool ->
                  Conv2D(32, 3x3) -> BatchNorm -> ReLU -> GlobalAvgPool ->
                  Dense(num_classes)

    Target: < 100K parameters, INT8 quantizable for TFLite Micro.
    """
    import tensorflow as tf

    inputs = tf.keras.Input(shape=input_shape)  # (n_mels, time, 1)

    x = tf.keras.layers.Conv2D(16, (3, 3), padding="same")(inputs)
    x = tf.keras.layers.BatchNormalization()(x)
    x = tf.keras.layers.Activation("relu")(x)
    x = tf.keras.layers.MaxPooling2D((2, 2))(x)

    x = tf.keras.layers.Conv2D(32, (3, 3), padding="same")(x)
    x = tf.keras.layers.BatchNormalization()(x)
    x = tf.keras.layers.Activation("relu")(x)
    x = tf.keras.layers.GlobalAveragePooling2D()(x)

    outputs = tf.keras.layers.Dense(num_classes, activation="softmax")(x)

    model = tf.keras.Model(inputs, outputs, name="parrot_small")
    return model


def build_large_model(input_shape: tuple, num_classes: int):
    """Build deeper CNN for PC analysis with residual connections.

    Architecture: Multiple Conv2D blocks with residual (skip) connections
                  for high-precision multi-class classification.
                  Output: parrot_call / human_voice / ambient_noise
    """
    import tensorflow as tf

    def _residual_block(x, filters, kernel_size=(3, 3), strides=(1, 1)):
        """Simple residual block: Conv -> BN -> ReLU -> Conv -> BN + skip."""
        shortcut = x

        x = tf.keras.layers.Conv2D(filters, kernel_size, padding="same", strides=strides)(x)
        x = tf.keras.layers.BatchNormalization()(x)
        x = tf.keras.layers.Activation("relu")(x)

        x = tf.keras.layers.Conv2D(filters, kernel_size, padding="same")(x)
        x = tf.keras.layers.BatchNormalization()(x)

        # Match dimensions if strides change the spatial size
        if strides != (1, 1) or tf.keras.backend.int_shape(x)[-1] != tf.keras.backend.int_shape(shortcut)[-1]:
            shortcut = tf.keras.layers.Conv2D(
                filters, (1, 1), strides=strides, padding="same"
            )(shortcut)
            shortcut = tf.keras.layers.BatchNormalization()(shortcut)

        x = tf.keras.layers.Add()([x, shortcut])
        x = tf.keras.layers.Activation("relu")(x)
        return x

    inputs = tf.keras.Input(shape=input_shape)  # (n_mels, time, 1)

    # Stem
    x = tf.keras.layers.Conv2D(32, (3, 3), padding="same")(inputs)
    x = tf.keras.layers.BatchNormalization()(x)
    x = tf.keras.layers.Activation("relu")(x)
    x = tf.keras.layers.MaxPooling2D((2, 2))(x)

    # Residual block 1: 32 filters
    x = _residual_block(x, 32)
    x = _residual_block(x, 32)

    # Residual block 2: 64 filters (with stride for downsampling)
    x = _residual_block(x, 64, strides=(2, 2))
    x = _residual_block(x, 64)

    # Residual block 3: 128 filters
    x = _residual_block(x, 128, strides=(2, 2))
    x = _residual_block(x, 128)

    # Classification head
    x = tf.keras.layers.GlobalAveragePooling2D()(x)
    x = tf.keras.layers.Dense(128, activation="relu")(x)
    x = tf.keras.layers.Dropout(0.3)(x)
    outputs = tf.keras.layers.Dense(num_classes, activation="softmax")(x)

    model = tf.keras.Model(inputs, outputs, name="parrot_large")
    return model


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------

def _classification_report(y_true, y_pred, classes):
    """Compute per-class precision, recall, f1 without sklearn dependency."""
    from collections import Counter

    report = {}
    for i, cls in enumerate(classes):
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == i and p == i)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != i and p == i)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == i and p != i)

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

        report[cls] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": sum(1 for t in y_true if t == i),
        }

    # Overall accuracy
    correct = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    total = len(y_true)
    report["overall"] = {
        "accuracy": round(correct / total, 4) if total > 0 else 0.0,
        "correct": correct,
        "total": total,
    }
    return report


def train(manifest_path: str, model_size: str = "small", output_dir: str = "output"):
    """Load manifest, train model, evaluate, and save.

    Args:
        manifest_path: Path to manifest.json from prepare_dataset().
        model_size: "small" for ESP32 TFLite model, "large" for PC model.
        output_dir: Directory to save trained model and evaluation results.
    """
    import tensorflow as tf

    print(f"\n{'=' * 60}")
    print(f"Training {model_size} model")
    print(f"{'=' * 60}")

    # Load manifest
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    classes = manifest["classes"]
    num_classes = len(classes)
    n_mels = manifest.get("n_mels", 128)
    target_time = _infer_target_time(manifest)

    print(f"  Classes ({num_classes}): {classes}")
    print(f"  Feature shape: ({n_mels}, {target_time})")
    print(f"  Train: {manifest['n_train']}, Val: {manifest['n_val']}, Test: {manifest['n_test']}")

    # Load data
    print("\nLoading training data...")
    X_train, y_train = load_dataset(manifest, "train", target_time=target_time, n_mels=n_mels)
    X_val, y_val = load_dataset(manifest, "val", target_time=target_time, n_mels=n_mels)
    X_test, y_test = load_dataset(manifest, "test", target_time=target_time, n_mels=n_mels)

    if len(X_train) == 0:
        print("ERROR: No training data available.")
        return

    print(f"  X_train: {X_train.shape}, y_train: {y_train.shape}")
    print(f"  X_val:   {X_val.shape}, y_val: {y_val.shape}")
    print(f"  X_test:  {X_test.shape}, y_test: {y_test.shape}")

    # Build model
    input_shape = (n_mels, target_time, 1)
    if model_size == "small":
        model = build_small_model(input_shape, num_classes)
    elif model_size == "large":
        model = build_large_model(input_shape, num_classes)
    else:
        raise ValueError(f"Unknown model_size: {model_size}. Use 'small' or 'large'.")

    model.summary()

    # Compile
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=1e-3),
        loss="sparse_categorical_crossentropy",
        metrics=["accuracy"],
    )

    # Callbacks
    os.makedirs(output_dir, exist_ok=True)
    checkpoint_path = os.path.join(output_dir, f"{model_size}_best.keras")
    callbacks = [
        tf.keras.callbacks.EarlyStopping(
            monitor="val_loss", patience=10, restore_best_weights=True, verbose=1
        ),
        tf.keras.callbacks.ModelCheckpoint(
            checkpoint_path, monitor="val_loss", save_best_only=True, verbose=1
        ),
        tf.keras.callbacks.ReduceLROnPlateau(
            monitor="val_loss", factor=0.5, patience=5, min_lr=1e-6, verbose=1
        ),
    ]

    # Train
    print("\nTraining...")
    history = model.fit(
        X_train, y_train,
        validation_data=(X_val, y_val),
        epochs=100,
        batch_size=32,
        callbacks=callbacks,
        verbose=1,
    )

    # Evaluate on test set
    print("\nEvaluating on test set...")
    if len(X_test) > 0:
        y_pred = np.argmax(model.predict(X_test), axis=1)
        report = _classification_report(y_test.tolist(), y_pred.tolist(), classes)

        print("\nPer-class metrics:")
        for cls in classes:
            r = report[cls]
            print(f"  {cls:20s}  precision={r['precision']:.4f}  recall={r['recall']:.4f}  f1={r['f1']:.4f}  support={r['support']}")

        overall = report["overall"]
        print(f"\n  Overall accuracy: {overall['accuracy']:.4f} ({overall['correct']}/{overall['total']})")
    else:
        report = {}
        print("  No test data available for evaluation.")

    # Save model
    if model_size == "small":
        # Save as TFLite with INT8 quantization
        tflite_path = os.path.join(output_dir, f"{model_size}_model.tflite")

        # First save the Keras model
        keras_path = os.path.join(output_dir, f"{model_size}_model.keras")
        model.save(keras_path)
        print(f"\nKeras model saved: {keras_path}")

        # Convert to TFLite with full INT8 quantization
        converter = tf.lite.TFLiteConverter.from_keras_model(model)
        converter.optimizations = [tf.lite.Optimize.DEFAULT]

        # Representative dataset for full INT8 quantization
        def representative_dataset():
            # Use a subset of training data
            n_samples = min(100, len(X_train))
            for i in range(n_samples):
                yield [X_train[i : i + 1]]

        converter.representative_dataset = tf.lite.RepresentativeDataset(representative_dataset)
        converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
        converter.inference_input_type = tf.int8
        converter.inference_output_type = tf.int8

        try:
            tflite_model = converter.convert()
            with open(tflite_path, "wb") as f:
                f.write(tflite_model)
            print(f"INT8 TFLite model saved: {tflite_path}")
            tflite_size_kb = os.path.getsize(tflite_path) / 1024
            print(f"  Model size: {tflite_size_kb:.1f} KB")
        except Exception as e:
            print(f"  WARNING: INT8 quantization failed, saving float32 TFLite: {e}")
            converter = tf.lite.TFLiteConverter.from_keras_model(model)
            converter.optimizations = [tf.lite.Optimize.DEFAULT]
            tflite_model = converter.convert()
            with open(tflite_path, "wb") as f:
                f.write(tflite_model)
            print(f"Float32 TFLite model saved: {tflite_path}")

    else:
        # Large model: save as Keras and optionally ONNX
        keras_path = os.path.join(output_dir, f"{model_size}_model.keras")
        model.save(keras_path)
        print(f"\nKeras model saved: {keras_path}")

        # Try to export ONNX
        try:
            import tf2onnx
            onnx_path = os.path.join(output_dir, f"{model_size}_model.onnx")
            tf2onnx.convert.from_keras(model, output_path=onnx_path)
            print(f"ONNX model saved: {onnx_path}")
        except ImportError:
            print("  tf2onnx not installed, skipping ONNX export.")
        except Exception as e:
            print(f"  WARNING: ONNX export failed: {e}")

    # Save evaluation report
    report_path = os.path.join(output_dir, f"{model_size}_eval_report.json")
    eval_output = {
        "model_size": model_size,
        "num_classes": num_classes,
        "classes": classes,
        "input_shape": list(input_shape),
        "n_train": manifest["n_train"],
        "n_val": manifest["n_val"],
        "n_test": manifest["n_test"],
        "final_train_loss": round(float(history.history["loss"][-1]), 6),
        "final_train_acc": round(float(history.history["accuracy"][-1]), 6),
        "final_val_loss": round(float(history.history["val_loss"][-1]), 6),
        "final_val_acc": round(float(history.history["val_accuracy"][-1]), 6),
        "test_report": report,
    }
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(eval_output, f, indent=2)
    print(f"Evaluation report saved: {report_path}")

    print(f"\n{'=' * 60}")
    print(f"Training complete.")
    print(f"{'=' * 60}")

    return model, report


def main():
    parser = argparse.ArgumentParser(
        description="Train parrot sound classification model."
    )
    parser.add_argument(
        "--manifest", required=True, help="Path to manifest.json from prepare_dataset()"
    )
    parser.add_argument(
        "--model-size",
        choices=["small", "large"],
        default="small",
        help="Model size: 'small' for ESP32 TFLite, 'large' for PC",
    )
    parser.add_argument(
        "--output", default="output", help="Output directory for model and reports"
    )
    args = parser.parse_args()

    train(args.manifest, model_size=args.model_size, output_dir=args.output)


if __name__ == "__main__":
    main()
