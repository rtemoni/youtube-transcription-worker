from __future__ import annotations

import plistlib
from pathlib import Path

import pytest

from youtube_transcription_worker.config import Settings


@pytest.fixture(autouse=True)
def clear_path_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "YTW_DATA_DIR",
        "YTW_MODEL_CACHE_DIR",
        "HF_HUB_CACHE",
        "HF_HOME",
        "YTW_FFMPEG_COMMAND",
        "YTW_DENO_COMMAND",
    ):
        monkeypatch.delenv(name, raising=False)


def test_default_settings_use_macos_host_directories(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))

    settings = Settings.default()

    assert settings.data_dir == (
        tmp_path / "Library" / "Application Support" / "YouTubeTranscriptionWorker"
    )
    assert settings.model_cache_dir == tmp_path / "Library" / "Caches" / "huggingface" / "hub"


def test_environment_overrides_host_directories(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "shared-data"
    cache_dir = tmp_path / "shared-cache"
    monkeypatch.setenv("YTW_DATA_DIR", str(data_dir))
    monkeypatch.setenv("HF_HUB_CACHE", str(cache_dir))
    monkeypatch.setenv("YTW_FFMPEG_COMMAND", "/tools/ffmpeg")
    monkeypatch.setenv("YTW_DENO_COMMAND", "/tools/deno")

    settings = Settings.default()

    assert settings.data_dir == data_dir
    assert settings.model_cache_dir == cache_dir
    assert settings.ffmpeg_command == "/tools/ffmpeg"
    assert settings.deno_command == "/tools/deno"


def test_explicit_model_cache_takes_priority_over_hugging_face_home(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    explicit = tmp_path / "explicit"
    monkeypatch.setenv("YTW_MODEL_CACHE_DIR", str(explicit))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub-cache"))
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf-home"))

    assert Settings.default().model_cache_dir == explicit


def test_settings_reuse_installed_launch_agent_paths(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    launch_agent = (
        tmp_path
        / "Library"
        / "LaunchAgents"
        / "io.github.rtemoni.youtube-transcription-worker.plist"
    )
    launch_agent.parent.mkdir(parents=True)
    installed_data = tmp_path / "installed-data"
    installed_cache = tmp_path / "installed-cache"
    with launch_agent.open("wb") as handle:
        plistlib.dump(
            {
                "EnvironmentVariables": {
                    "YTW_DATA_DIR": str(installed_data),
                    "YTW_MODEL_CACHE_DIR": str(installed_cache),
                }
            },
            handle,
        )

    settings = Settings.default()

    assert settings.data_dir == installed_data
    assert settings.model_cache_dir == installed_cache
