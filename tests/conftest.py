from __future__ import annotations

from pathlib import Path

import pytest

from youtube_transcription_worker.config import Settings
from youtube_transcription_worker.downloader import MediaInfo, ToolAvailability
from youtube_transcription_worker.errors import PipelineError
from youtube_transcription_worker.youtube import YouTubeSource


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        command_timeout_seconds=2,
    )


class FakeDownloader:
    def __init__(self, *, fail_at: str | None = None) -> None:
        self.fail_at = fail_at
        self.events: list[str] = []

    def tools_available(self) -> ToolAvailability:
        return ToolAvailability(yt_dlp=True, ffmpeg=True, deno=True)

    def probe(self, source: YouTubeSource) -> MediaInfo:
        self.events.append("probe")
        if self.fail_at == "probe":
            raise PipelineError("Unable to inspect this YouTube video.")
        return MediaInfo(video_id=source.video_id, duration_seconds=10, expected_bytes=100)

    def download(self, source: YouTubeSource, work_dir: Path) -> Path:
        self.events.append("download")
        media_path = work_dir / "source.m4a"
        media_path.write_bytes(b"fake media")
        if self.fail_at == "download":
            raise PipelineError("Unable to download audio from this YouTube video.")
        return media_path

    def convert_to_wav(self, media_path: Path, wav_path: Path, work_dir: Path) -> Path:
        self.events.append("convert")
        assert media_path.parent == work_dir
        wav_path.write_bytes(b"fake wav")
        if self.fail_at == "convert":
            raise PipelineError("Unable to convert the downloaded audio.")
        return wav_path


class FakeTranscriber:
    def __init__(self, text: str = "A local test transcript.", *, fail_load: bool = False) -> None:
        self.text = text
        self.fail_load = fail_load
        self.load_count = 0
        self.transcribe_count = 0
        self._loaded = False

    @property
    def loaded(self) -> bool:
        return self._loaded

    def load(self) -> None:
        self.load_count += 1
        if self.fail_load:
            raise RuntimeError("test model load failure")
        self._loaded = True

    def transcribe(self, wav_path: Path) -> str:
        assert wav_path.read_bytes() == b"fake wav"
        self.transcribe_count += 1
        return self.text
