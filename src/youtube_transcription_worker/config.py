from __future__ import annotations

import os
import plistlib
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Settings:
    project_root: Path
    data_dir: Path
    model_cache_root: Path | None = None
    model_id: str = "mlx-community/parakeet-tdt-0.6b-v3"
    host: str = "127.0.0.1"
    port: int = 3410
    max_duration_seconds: float = 8 * 60 * 60
    max_download_bytes: int = 500 * 1024 * 1024
    chunk_duration_seconds: float = 120.0
    overlap_duration_seconds: float = 15.0
    command_timeout_seconds: float = 30 * 60
    download_attempts: int = 3
    download_retry_delay_seconds: float = 1.0
    ffmpeg_command: str = "ffmpeg"
    deno_command: str = "deno"

    @classmethod
    def default(cls) -> Settings:
        home = Path.home()
        installed_environment = _installed_environment(home)
        data_dir = _environment_path(
            "YTW_DATA_DIR",
            Path(
                installed_environment.get(
                    "YTW_DATA_DIR",
                    home / "Library" / "Application Support" / "YouTubeTranscriptionWorker",
                )
            ),
        )
        model_cache_root = _model_cache_path(home, installed_environment)
        return cls(
            project_root=data_dir,
            data_dir=data_dir,
            model_cache_root=model_cache_root,
            ffmpeg_command=os.environ.get(
                "YTW_FFMPEG_COMMAND",
                installed_environment.get("YTW_FFMPEG_COMMAND", "ffmpeg"),
            ),
            deno_command=os.environ.get(
                "YTW_DENO_COMMAND",
                installed_environment.get("YTW_DENO_COMMAND", "deno"),
            ),
        )

    @property
    def transcript_dir(self) -> Path:
        return self.data_dir / "transcripts"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def model_cache_dir(self) -> Path:
        return self.model_cache_root or self.data_dir / "model-cache"

    @property
    def yt_dlp_command(self) -> tuple[str, ...]:
        return (sys.executable, "-m", "yt_dlp")

    def create_directories(self) -> None:
        for directory in (
            self.data_dir,
            self.transcript_dir,
            self.work_dir,
            self.model_cache_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def _environment_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser() if value else default


def _model_cache_path(home: Path, installed_environment: dict[str, str]) -> Path:
    explicit_cache = os.environ.get("YTW_MODEL_CACHE_DIR") or os.environ.get("HF_HUB_CACHE")
    if explicit_cache:
        return Path(explicit_cache).expanduser()

    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        return Path(hf_home).expanduser() / "hub"

    installed_cache = installed_environment.get("YTW_MODEL_CACHE_DIR") or installed_environment.get(
        "HF_HUB_CACHE"
    )
    if installed_cache:
        return Path(installed_cache).expanduser()

    return home / "Library" / "Caches" / "huggingface" / "hub"


def _installed_environment(home: Path) -> dict[str, str]:
    labels = (
        "io.github.rtemoni.youtube-transcription-worker",
        "com.clawagent.youtube-transcription-worker",
    )
    for label in labels:
        launch_agent_path = home / "Library" / "LaunchAgents" / f"{label}.plist"
        try:
            with launch_agent_path.open("rb") as handle:
                payload = plistlib.load(handle)
        except (FileNotFoundError, OSError, plistlib.InvalidFileException):
            continue
        environment = payload.get("EnvironmentVariables") if isinstance(payload, dict) else None
        if not isinstance(environment, dict):
            continue
        return {
            key: value
            for key, value in environment.items()
            if isinstance(key, str) and isinstance(value, str)
        }
    return {}
