# services/training/trainer.py
"""CNN 和 TinyML 模型训练。"""

import logging
import os
import uuid
from typing import Callable, Optional

import numpy as np

logger = logging.getLogger(__name__)
MODELS_DIR = os.environ.get("MODELS_DIR", "/mnt/parrot-models")


def _build_cnn(input_shape: tuple, n_classes: int):
    import tensorflow as tf
    return tf.keras.Sequential([
        tf.keras.layers.Input(shape=input_shape),
        tf.keras.layers.Conv2D(32, 3, activation="relu", padding="same"),
        tf.keras.layers.BatchNormalization(),
        tf.keras.layers.MaxPooling2D(2),
        tf.keras.layers.Conv2D(64, 3, activation="relu", padding="same"),
        tf.keras.layers.BatchNormalization(),
        tf.keras.layers.GlobalAveragePooling2D(),
        tf.keras.layers.Dense(128, activation="relu"),
        tf.keras.layers.Dropout(0.4),
        tf.keras.layers.Dense(n_classes, activation="softmax"),
    ])


def _build_tinyml(input_shape: tuple, n_classes: int):
    import tensorflow as tf
    return tf.keras.Sequential([
        tf.keras.layers.Input(shape=input_shape),
        tf.keras.layers.DepthwiseConv2D(3, activation="relu", padding="same"),
        tf.keras.layers.Conv2D(16, 1, activation="relu"),
        tf.keras.layers.GlobalAveragePooling2D(),
        tf.keras.layers.Dense(n_classes, activation="softmax"),
    ])


def _train(model, X_tr, y_tr, X_val, y_val, epochs: int,
           progress_cb: Optional[Callable]) -> list[dict]:
    import tensorflow as tf
    history_log = []

    class _Cb(tf.keras.callbacks.Callback):
        def on_epoch_end(self, epoch, logs=None):
            entry = {
                "epoch":        epoch + 1,
                "loss":         float(logs.get("loss", 0)),
                "val_loss":     float(logs.get("val_loss", 0)),
                "val_accuracy": float(logs.get("val_accuracy", 0)),
            }
            history_log.append(entry)
            if progress_cb:
                progress_cb(50 + int((epoch + 1) / epochs * 50),
                            f"epoch_{epoch+1}/{epochs}")

    model.compile(optimizer="adam",
                  loss="sparse_categorical_crossentropy",
                  metrics=["accuracy"])
    model.fit(X_tr, y_tr, validation_data=(X_val, y_val),
              epochs=epochs, batch_size=32,
              callbacks=[_Cb()], verbose=0)
    return history_log


def train_model(dataset_id: str, model_type: str = "cnn",
                epochs: int = 50, gpu_ids: list = None,
                progress_cb: Optional[Callable] = None) -> dict:
    """训练 CNN 或 TinyML 模型，返回结果元数据。"""
    import tensorflow as tf
    from sklearn.model_selection import train_test_split
    from services.training.dataset import prepare_dataset
    from services.training.exporter import export_tflite

    if gpu_ids is not None:
        gpus = tf.config.list_physical_devices("GPU")
        visible = [gpus[i] for i in gpu_ids if i < len(gpus)]
        if visible:
            tf.config.set_visible_devices(visible, "GPU")

    X, y, labels = prepare_dataset(dataset_id, progress_cb)
    if len(X) == 0:
        raise ValueError(f"No labeled training data found for dataset '{dataset_id}'")

    n_classes = len(labels)
    X = X[..., np.newaxis]  # (N, n_mfcc, T) → (N, n_mfcc, T, 1)
    X_tr, X_val, y_tr, y_val = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=42)

    model = (_build_tinyml if model_type == "tinyml" else _build_cnn)(
        X.shape[1:], n_classes)
    history = _train(model, X_tr, y_tr, X_val, y_val, epochs, progress_cb)

    val_loss, val_acc = model.evaluate(X_val, y_val, verbose=0)
    os.makedirs(MODELS_DIR, exist_ok=True)
    model_id   = str(uuid.uuid4())[:8]
    tflite_path = os.path.join(MODELS_DIR,
                               f"{'tinyml' if model_type == 'tinyml' else 'cnn'}_{model_id}.tflite")
    export_tflite(model, tflite_path,
                  quantize=(model_type == "tinyml"))

    return {
        "model_id":    model_id,
        "accuracy":    float(val_acc),
        "val_loss":    float(val_loss),
        "labels":      labels,
        "dataset_size": int(len(X)),
        "file_tflite": tflite_path,
        "history":     history,
    }
