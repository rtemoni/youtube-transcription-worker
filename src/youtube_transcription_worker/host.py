from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from youtube_transcription_worker.config import Settings

LAUNCHD_LABEL = "io.github.rtemoni.youtube-transcription-worker"


@dataclass(frozen=True, slots=True)
class HostPaths:
    data_dir: Path
    model_cache_dir: Path
    log_dir: Path
    launch_agent_path: Path

    @classmethod
    def default(cls) -> HostPaths:
        home = Path.home()
        settings = Settings.default()
        log_dir_value = os.environ.get("YTW_LOG_DIR")
        log_dir = (
            Path(log_dir_value).expanduser()
            if log_dir_value
            else home / "Library" / "Logs" / "YouTubeTranscriptionWorker"
        )
        return cls(
            data_dir=settings.data_dir,
            model_cache_dir=settings.model_cache_dir,
            log_dir=log_dir,
            launch_agent_path=home
            / "Library"
            / "LaunchAgents"
            / f"{LAUNCHD_LABEL}.plist",
        )

    @property
    def transcript_dir(self) -> Path:
        return self.data_dir / "transcripts"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def log_path(self) -> Path:
        return self.log_dir / "service.log"

    def create_directories(self) -> None:
        for directory in (
            self.data_dir,
            self.transcript_dir,
            self.work_dir,
            self.model_cache_dir,
            self.log_dir,
            self.launch_agent_path.parent,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def migrate_repository_data(source_data_dir: Path, host_paths: HostPaths) -> list[str]:
    messages: list[str] = []
    source_data_dir = source_data_dir.resolve(strict=False)
    host_paths.create_directories()

    source_cache = source_data_dir / "model-cache"
    if source_cache.is_dir() and source_cache.resolve() != host_paths.model_cache_dir.resolve():
        moved = _merge_cache(source_cache, host_paths.model_cache_dir)
        if moved:
            messages.append(f"Migrated model cache to {host_paths.model_cache_dir}")

    source_transcripts = source_data_dir / "transcripts"
    if (
        source_transcripts.is_dir()
        and source_transcripts.resolve() != host_paths.transcript_dir.resolve()
    ):
        copied = _copy_transcripts(source_transcripts, host_paths.transcript_dir)
        if copied:
            messages.append(
                f"Copied {copied} transcript{'s' if copied != 1 else ''} to "
                f"{host_paths.transcript_dir}"
            )

    return messages


def _merge_cache(source: Path, destination: Path) -> bool:
    moved = False
    for source_child in source.iterdir():
        destination_child = destination / source_child.name
        if destination_child.exists() or destination_child.is_symlink():
            continue
        shutil.move(str(source_child), str(destination_child))
        moved = True
    return moved


def _copy_transcripts(source: Path, destination: Path) -> int:
    copied = 0
    for source_path in source.glob("*.txt"):
        try:
            source_stat = source_path.lstat()
        except FileNotFoundError:
            continue
        if source_path.is_symlink() or not stat.S_ISREG(source_stat.st_mode):
            continue
        destination_path = destination / source_path.name
        if destination_path.exists() or destination_path.is_symlink():
            continue
        shutil.copy2(source_path, destination_path)
        copied += 1
    return copied


def write_launch_agent(
    host_paths: HostPaths,
    *,
    api_executable: Path,
    ffmpeg_executable: Path,
    deno_executable: Path,
) -> Path:
    host_paths.create_directories()
    executable_paths = [
        api_executable.resolve(strict=True),
        ffmpeg_executable.resolve(strict=True),
        deno_executable.resolve(strict=True),
    ]
    binary_directories = [str(path.parent) for path in executable_paths]
    binary_directories.extend(["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"])
    path_value = ":".join(dict.fromkeys(binary_directories))

    payload = {
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": [str(api_executable.resolve(strict=True))],
        "RunAtLoad": True,
        "KeepAlive": True,
        "WorkingDirectory": str(host_paths.data_dir.resolve(strict=True)),
        "EnvironmentVariables": {
            "PATH": path_value,
            "YTW_DATA_DIR": str(host_paths.data_dir.resolve(strict=True)),
            "YTW_MODEL_CACHE_DIR": str(host_paths.model_cache_dir.resolve(strict=True)),
            "HF_HUB_CACHE": str(host_paths.model_cache_dir.resolve(strict=True)),
            "YTW_LOG_DIR": str(host_paths.log_dir.resolve(strict=True)),
            "YTW_FFMPEG_COMMAND": str(ffmpeg_executable.resolve(strict=True)),
            "YTW_DENO_COMMAND": str(deno_executable.resolve(strict=True)),
            "PYTHONUNBUFFERED": "1",
        },
        "StandardOutPath": str(host_paths.log_path),
        "StandardErrorPath": str(host_paths.log_path),
    }

    temporary = host_paths.launch_agent_path.with_suffix(".plist.tmp")
    try:
        with temporary.open("wb") as handle:
            plistlib.dump(payload, handle, fmt=plistlib.FMT_XML, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(0o644)
        os.replace(temporary, host_paths.launch_agent_path)
    finally:
        temporary.unlink(missing_ok=True)
    return host_paths.launch_agent_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Configure the host transcription service.")
    parser.add_argument("--source-data-dir", type=Path)
    parser.add_argument("--api-executable", type=Path, required=True)
    parser.add_argument("--ffmpeg-executable", type=Path, required=True)
    parser.add_argument("--deno-executable", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    host_paths = HostPaths.default()
    if args.source_data_dir is not None:
        for message in migrate_repository_data(args.source_data_dir, host_paths):
            print(message)
    launch_agent = write_launch_agent(
        host_paths,
        api_executable=args.api_executable,
        ffmpeg_executable=args.ffmpeg_executable,
        deno_executable=args.deno_executable,
    )
    print(f"Configured launch agent: {launch_agent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
