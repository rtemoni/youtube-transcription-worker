from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from youtube_transcription_worker.config import Settings
from youtube_transcription_worker.downloader import NativeMediaDownloader
from youtube_transcription_worker.errors import PipelineError
from youtube_transcription_worker.youtube import YouTubeSource

VIDEO_ID = "dQw4w9WgXcQ"
SOURCE = YouTubeSource(
    url=f"https://www.youtube.com/watch?v={VIDEO_ID}",
    video_id=VIDEO_ID,
)


def completed_with_metadata(metadata: dict[str, object]) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 0, stdout=json.dumps(metadata), stderr="")


def test_builds_argument_arrays_with_constrained_output(settings: Settings) -> None:
    settings.create_directories()
    downloader = NativeMediaDownloader(settings)
    work_dir = settings.work_dir / "job-id"
    work_dir.mkdir()

    probe = downloader.probe_command(SOURCE)
    download = downloader.download_command(SOURCE, work_dir)
    ffmpeg = downloader.ffmpeg_arguments(work_dir / "source.m4a", work_dir / "audio.wav")

    assert probe[-1] == SOURCE.url
    assert "--no-playlist" in probe
    assert "--ignore-config" in download
    assert str(work_dir / "source.%(ext)s") in download
    assert str(settings.max_download_bytes) in download
    assert ffmpeg[-1] == str(work_dir / "audio.wav")
    assert ffmpeg[ffmpeg.index("-ac") : ffmpeg.index("-ac") + 2] == ["-ac", "1"]
    assert ffmpeg[ffmpeg.index("-ar") : ffmpeg.index("-ar") + 2] == ["-ar", "16000"]


def test_probe_accepts_valid_metadata(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    downloader = NativeMediaDownloader(settings)
    metadata = {
        "id": VIDEO_ID,
        "duration": 45,
        "availability": "public",
        "live_status": "not_live",
        "requested_downloads": [{"filesize_approx": 1234}],
    }
    monkeypatch.setattr(
        downloader,
        "_run",
        lambda *args, **kwargs: completed_with_metadata(metadata),
    )

    result = downloader.probe(SOURCE)

    assert result.video_id == VIDEO_ID
    assert result.duration_seconds == 45
    assert result.expected_bytes == 1234


@pytest.mark.parametrize(
    ("metadata_update", "message"),
    [
        ({"duration": 8 * 60 * 60 + 1}, "longer than 8 hours"),
        ({"is_live": True, "live_status": "is_live"}, "Livestreams"),
        ({"availability": "private"}, "not publicly accessible"),
        ({"id": "abcdefghijk"}, "unexpected video"),
        (
            {"requested_downloads": [{"filesize": 500 * 1024 * 1024 + 1}]},
            "500 MB",
        ),
    ],
)
def test_probe_rejects_disallowed_metadata(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    metadata_update: dict[str, object],
    message: str,
) -> None:
    downloader = NativeMediaDownloader(settings)
    metadata: dict[str, object] = {
        "id": VIDEO_ID,
        "duration": 45,
        "availability": "public",
        "live_status": "not_live",
        "requested_downloads": [{"filesize_approx": 1234}],
    }
    metadata.update(metadata_update)
    monkeypatch.setattr(
        downloader,
        "_run",
        lambda *args, **kwargs: completed_with_metadata(metadata),
    )

    with pytest.raises(PipelineError, match=message):
        downloader.probe(SOURCE)


def test_probe_accepts_video_under_eight_hours(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    downloader = NativeMediaDownloader(settings)
    metadata = {
        "id": VIDEO_ID,
        "duration": 8 * 60 * 60,
        "availability": "public",
        "live_status": "not_live",
        "requested_downloads": [{"filesize_approx": 1234}],
    }
    monkeypatch.setattr(
        downloader,
        "_run",
        lambda *args, **kwargs: completed_with_metadata(metadata),
    )

    result = downloader.probe(SOURCE)

    assert result.duration_seconds == 8 * 60 * 60


def test_download_rejects_files_outside_the_work_root(settings: Settings, tmp_path: Path) -> None:
    settings.create_directories()
    downloader = NativeMediaDownloader(settings)

    with pytest.raises(PipelineError, match="Unsafe temporary media path"):
        downloader.download(SOURCE, tmp_path / "outside")


def test_convert_rejects_symlinked_media(settings: Settings, tmp_path: Path) -> None:
    settings.create_directories()
    work_dir = settings.work_dir / "job-id"
    work_dir.mkdir()
    target = tmp_path / "outside.m4a"
    target.write_bytes(b"media")
    media_path = work_dir / "source.m4a"
    media_path.symlink_to(target)
    downloader = NativeMediaDownloader(settings)

    with pytest.raises(PipelineError, match="Unsafe temporary media"):
        downloader.convert_to_wav(media_path, work_dir / "audio.wav", work_dir)


def test_download_checks_actual_file_size(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    limited_settings = replace(settings, max_download_bytes=10)
    limited_settings.create_directories()
    work_dir = limited_settings.work_dir / "job-id"
    work_dir.mkdir()
    downloader = NativeMediaDownloader(limited_settings)

    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        (work_dir / "source.m4a").write_bytes(b"more than ten bytes")
        return subprocess.CompletedProcess([], 0, stdout="", stderr="")

    monkeypatch.setattr(downloader, "_run", fake_run)

    with pytest.raises(PipelineError, match="500 MB"):
        downloader.download(SOURCE, work_dir)


def test_download_retries_with_clean_output(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    retry_settings = replace(
        settings,
        download_attempts=3,
        download_retry_delay_seconds=0,
    )
    retry_settings.create_directories()
    work_dir = retry_settings.work_dir / "job-id"
    work_dir.mkdir()
    downloader = NativeMediaDownloader(retry_settings)
    attempts = 0

    def flaky_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            (work_dir / "source.webm.part").write_bytes(b"partial")
            raise PipelineError("Unable to download audio from this YouTube video.")
        assert not (work_dir / "source.webm.part").exists()
        (work_dir / "source.webm").write_bytes(b"complete")
        return subprocess.CompletedProcess([], 0, stdout="", stderr="")

    monkeypatch.setattr(downloader, "_run", flaky_run)

    result = downloader.download(SOURCE, work_dir)

    assert attempts == 2
    assert result == work_dir / "source.webm"
    assert result.read_bytes() == b"complete"
