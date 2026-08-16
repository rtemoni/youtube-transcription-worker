from __future__ import annotations

import importlib.util
import json
import logging
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from youtube_transcription_worker.config import Settings
from youtube_transcription_worker.errors import PipelineError
from youtube_transcription_worker.youtube import YouTubeSource

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ToolAvailability:
    yt_dlp: bool
    ffmpeg: bool
    deno: bool

    @property
    def ready(self) -> bool:
        return self.yt_dlp and self.ffmpeg and self.deno


@dataclass(frozen=True, slots=True)
class MediaInfo:
    video_id: str
    duration_seconds: float
    expected_bytes: int | None


class NativeMediaDownloader:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def tools_available(self) -> ToolAvailability:
        return ToolAvailability(
            yt_dlp=importlib.util.find_spec("yt_dlp") is not None,
            ffmpeg=shutil.which(self.settings.ffmpeg_command) is not None,
            deno=shutil.which(self.settings.deno_command) is not None,
        )

    def probe_command(self, source: YouTubeSource) -> list[str]:
        return [
            *self.settings.yt_dlp_command,
            "--ignore-config",
            "--no-playlist",
            "--no-warnings",
            "--skip-download",
            "--dump-single-json",
            "--format",
            "bestaudio",
            source.url,
        ]

    def download_command(self, source: YouTubeSource, work_dir: Path) -> list[str]:
        output_template = work_dir / "source.%(ext)s"
        return [
            *self.settings.yt_dlp_command,
            "--ignore-config",
            "--no-playlist",
            "--no-warnings",
            "--format",
            "bestaudio",
            "--max-filesize",
            str(self.settings.max_download_bytes),
            "--output",
            str(output_template),
            source.url,
        ]

    def ffmpeg_arguments(self, source_path: Path, wav_path: Path) -> list[str]:
        return [
            self.settings.ffmpeg_command,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(source_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ]

    def probe(self, source: YouTubeSource) -> MediaInfo:
        result = self._run(
            self.probe_command(source),
            public_error="Unable to inspect this YouTube video.",
        )
        try:
            metadata: dict[str, Any] = json.loads(result.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            raise PipelineError("YouTube returned invalid video metadata.") from exc

        if metadata.get("_type") == "playlist" or metadata.get("entries") is not None:
            raise PipelineError("Playlist URLs are not accepted.")
        if metadata.get("id") != source.video_id:
            raise PipelineError("YouTube returned an unexpected video.")

        live_status = metadata.get("live_status")
        if metadata.get("is_live") is True or live_status in {
            "is_live",
            "is_upcoming",
            "post_live",
        }:
            raise PipelineError("Livestreams cannot be transcribed.")

        availability = metadata.get("availability")
        if availability not in {None, "public", "unlisted"}:
            raise PipelineError("This YouTube video is not publicly accessible.")

        duration = metadata.get("duration")
        if isinstance(duration, bool) or not isinstance(duration, int | float) or duration <= 0:
            raise PipelineError("Unable to determine the video duration.")
        if duration > self.settings.max_duration_seconds:
            max_hours = self.settings.max_duration_seconds / (60 * 60)
            raise PipelineError(f"Videos longer than {max_hours:g} hours are not accepted.")

        expected_bytes = self._expected_download_bytes(metadata)
        if expected_bytes is not None and expected_bytes > self.settings.max_download_bytes:
            raise PipelineError("The audio download exceeds the 500 MB limit.")

        return MediaInfo(
            video_id=source.video_id,
            duration_seconds=float(duration),
            expected_bytes=expected_bytes,
        )

    def download(self, source: YouTubeSource, work_dir: Path) -> Path:
        self._require_child(work_dir, self.settings.work_dir)
        last_error: PipelineError | None = None
        for attempt in range(1, self.settings.download_attempts + 1):
            self._remove_download_artifacts(work_dir)
            try:
                self._run(
                    self.download_command(source, work_dir),
                    public_error="Unable to download audio from this YouTube video.",
                )
                last_error = None
                break
            except PipelineError as exc:
                last_error = exc
                if attempt == self.settings.download_attempts:
                    raise
                logger.warning(
                    "Audio download attempt %s/%s failed; retrying with fresh metadata",
                    attempt,
                    self.settings.download_attempts,
                )
                time.sleep(self.settings.download_retry_delay_seconds * attempt)

        if last_error is not None:
            raise last_error

        candidates = [
            path
            for path in work_dir.iterdir()
            if path.name.startswith("source.") and not path.name.endswith(".part")
        ]
        if len(candidates) != 1:
            raise PipelineError("The audio download did not produce one media file.")

        media_path = candidates[0]
        self._require_regular_file(media_path, work_dir)
        if media_path.stat().st_size > self.settings.max_download_bytes:
            raise PipelineError("The audio download exceeds the 500 MB limit.")
        return media_path

    def _remove_download_artifacts(self, work_dir: Path) -> None:
        for path in work_dir.iterdir():
            if not path.name.startswith("source."):
                continue
            self._require_child(path, work_dir)
            if path.is_symlink() or path.is_file():
                path.unlink(missing_ok=True)
            else:
                raise PipelineError("Unsafe temporary media file.")

    def convert_to_wav(self, media_path: Path, wav_path: Path, work_dir: Path) -> Path:
        self._require_regular_file(media_path, work_dir)
        self._require_child(wav_path, work_dir)
        self._run(
            self.ffmpeg_arguments(media_path, wav_path),
            public_error="Unable to convert the downloaded audio.",
        )
        self._require_regular_file(wav_path, work_dir)
        return wav_path

    def _run(self, arguments: list[str], public_error: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                arguments,
                check=True,
                capture_output=True,
                text=True,
                timeout=self.settings.command_timeout_seconds,
            )
        except FileNotFoundError as exc:
            raise PipelineError("A required local media tool is not installed.") from exc
        except subprocess.TimeoutExpired as exc:
            logger.warning("Command timed out: %s", arguments[0])
            raise PipelineError("A local media command timed out.") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or "").strip().splitlines()
            if detail:
                logger.warning("Command failed (%s): %.500s", arguments[0], detail[-1])
            else:
                logger.warning("Command failed (%s) with status %s", arguments[0], exc.returncode)
            raise PipelineError(public_error) from exc

    @staticmethod
    def _expected_download_bytes(metadata: dict[str, Any]) -> int | None:
        downloads = metadata.get("requested_downloads")
        if not isinstance(downloads, list):
            return None

        sizes: list[int] = []
        for download in downloads:
            if not isinstance(download, dict):
                continue
            size = download.get("filesize") or download.get("filesize_approx")
            if isinstance(size, int) and not isinstance(size, bool) and size >= 0:
                sizes.append(size)
        return sum(sizes) if sizes else None

    @staticmethod
    def _require_child(path: Path, parent: Path) -> None:
        try:
            path.resolve(strict=False).relative_to(parent.resolve(strict=True))
        except (FileNotFoundError, ValueError) as exc:
            raise PipelineError("Unsafe temporary media path.") from exc

    @classmethod
    def _require_regular_file(cls, path: Path, parent: Path) -> None:
        cls._require_child(path, parent)
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError as exc:
            raise PipelineError("Expected media file was not created.") from exc
        if path.is_symlink() or not stat.S_ISREG(mode):
            raise PipelineError("Unsafe temporary media file.")
