from __future__ import annotations

import logging

import uvicorn

from youtube_transcription_worker.config import Settings


def run() -> None:
    settings = Settings.default()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    uvicorn.run(
        "youtube_transcription_worker.app:app",
        host=settings.host,
        port=settings.port,
        workers=1,
        access_log=True,
    )


if __name__ == "__main__":
    run()
