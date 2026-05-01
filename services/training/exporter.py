# services/training/exporter.py
"""TFLite / ONNX 导出工具。"""

import logging
import os

logger = logging.getLogger(__name__)


def export_tflite(model, output_path: str, quantize: bool = False):
    import tensorflow as tf
    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    if quantize:
        converter.optimizations = [tf.lite.Optimize.DEFAULT]
    tflite_model = converter.convert()
    with open(output_path, "wb") as f:
        f.write(tflite_model)
    logger.info("TFLite exported: %s (%d bytes)", output_path, len(tflite_model))
