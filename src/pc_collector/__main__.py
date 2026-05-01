"""Entry point: start both WebSocket and HTTP servers in the same process."""

import asyncio
import signal
import logging
import sys
import platform
from pathlib import Path

import aiohttp

# Allow importing from project root when run as `python -m src.pc_collector`
_project_root = Path(__file__).resolve().parents[2]
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from src.pc_collector.config import CollectorConfig
from src.pc_collector.ws_server import SharedState, WSServer
from src.pc_collector.http_server import create_http_app
from tools.common.db import ParrotDB

logger = logging.getLogger(__name__)


async def main():
    # 1. Parse CLI args
    config = CollectorConfig().parse_args()

    # 2. Create output directory
    output_dir = Path(config.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Output directory: %s", output_dir)

    # 3. Initialize database
    db_path = output_dir / "parrot.db"
    db = ParrotDB(str(db_path))
    logger.info("Database: %s", db_path)

    # 4. Create shared state
    shared_state = SharedState()
    shared_state.db = db

    # 5. Create WebSocket server
    ws_server = WSServer(
        host=config.ws_host,
        port=config.ws_port,
        output_dir=str(output_dir),
        state=shared_state,
        db=db,
        heartbeat_timeout_ms=config.heartbeat_timeout_ms,
    )
    await ws_server.start()

    # 6. Create HTTP server
    app = create_http_app(shared_state, db, config)

    # Use AppRunner so we can run both servers in the same event loop
    runner = aiohttp.web.AppRunner(app)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, config.http_host, config.http_port)
    await site.start()

    logger.info(
        "Servers running — WS on %s:%d, HTTP on %s:%d",
        config.ws_host, config.ws_port,
        config.http_host, config.http_port,
    )

    # 7. Wait for shutdown signal
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    if platform.system() == "Windows":
        # Windows: only SIGINT (Ctrl+C) is supported
        loop.add_signal_handler(signal.SIGINT, stop_event.set)
    else:
        # Unix: SIGINT (Ctrl+C) + SIGTERM (systemd/kill)
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop_event.set)

    await stop_event.wait()
    logger.info("Shutdown signal received")

    # 8. Graceful shutdown
    await ws_server.stop()
    if shared_state.recorder:
        shared_state.recorder.close()
    await runner.cleanup()
    logger.info("Servers stopped")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(main())
