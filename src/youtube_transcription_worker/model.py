from __future__ import annotations

from pathlib import Path
from typing import Any

from youtube_transcription_worker.config import Settings
from youtube_transcription_worker.errors import PipelineError


class ParakeetTranscriber:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model: Any | None = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self._model is not None:
            return

        from parakeet_mlx import from_pretrained

        self._model = from_pretrained(
            self.settings.model_id,
            cache_dir=str(self.settings.model_cache_dir),
        )

    def transcribe(self, wav_path: Path) -> str:
        if self._model is None:
            raise PipelineError("The transcription model is not loaded.")

        result = self._model.transcribe(
            str(wav_path),
            chunk_duration=self.settings.chunk_duration_seconds,
            overlap_duration=self.settings.overlap_duration_seconds,
        )
        result_text = getattr(result, "text", None)
        if not isinstance(result_text, str) or not result_text.strip():
            raise PipelineError("The video did not produce any transcript text.")
        return result_text.strip()
