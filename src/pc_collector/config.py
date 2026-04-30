"""Configuration for the PC collector service."""

import argparse
from dataclasses import dataclass


@dataclass
class CollectorConfig:
    """Runtime configuration for the PC collector."""
    # WebSocket server
    ws_host: str = "0.0.0.0"
    ws_port: int = 8765

    # HTTP server (Web monitoring)
    http_host: str = "0.0.0.0"
    http_port: int = 8766

    # Recording output
    output_dir: str = "./recordings"

    # Audio format (must match Pi config)
    audio_sample_rate: int = 48000
    audio_channels: int = 2
    audio_bits: int = 16

    # Video format
    video_width: int = 1920
    video_height: int = 1080

    # Timeout settings
    heartbeat_timeout_ms: int = 60000  # 60s without any frame = disconnect

    # Video preview
    video_preview_interval_s: float = 2.0  # seconds between JPEG snapshots

    def parse_args(self) -> "CollectorConfig":
        """Parse CLI arguments and return updated config."""
        parser = argparse.ArgumentParser(description="Parrot Collector PC Service")
        parser.add_argument("--ws-host", default=self.ws_host, help="WebSocket bind host")
        parser.add_argument("--ws-port", type=int, default=self.ws_port, help="WebSocket port")
        parser.add_argument("--http-host", default=self.http_host, help="HTTP bind host")
        parser.add_argument("--http-port", type=int, default=self.http_port, help="HTTP port")
        parser.add_argument("--output", default=self.output_dir, help="Recording output directory")
        parser.add_argument("--audio-rate", type=int, default=self.audio_sample_rate, help="Audio sample rate")
        parser.add_argument("--video-width", type=int, default=self.video_width, help="Video width")
        parser.add_argument("--video-height", type=int, default=self.video_height, help="Video height")
        parser.add_argument("--heartbeat-timeout", type=int, default=self.heartbeat_timeout_ms,
                            help="Heartbeat timeout (ms)")

        args = parser.parse_args()
        return CollectorConfig(
            ws_host=args.ws_host,
            ws_port=args.ws_port,
            http_host=args.http_host,
            http_port=args.http_port,
            output_dir=args.output,
            audio_sample_rate=args.audio_rate,
            video_width=args.video_width,
            video_height=args.video_height,
            heartbeat_timeout_ms=args.heartbeat_timeout,
        )
