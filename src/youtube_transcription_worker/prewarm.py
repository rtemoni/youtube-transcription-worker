from __future__ import annotations

from youtube_transcription_worker.config import Settings
from youtube_transcription_worker.model import ParakeetTranscriber


def main() -> None:
    settings = Settings.default()
    settings.create_directories()
    print(f"Loading {settings.model_id} into the native MLX runtime...")
    transcriber = ParakeetTranscriber(settings)
    transcriber.load()
    print(f"Model is ready. Cache: {settings.model_cache_dir}")


if __name__ == "__main__":
    main()
