from __future__ import annotations

import plistlib
from pathlib import Path

from youtube_transcription_worker.host import (
    LAUNCHD_LABEL,
    HostPaths,
    migrate_repository_data,
    write_launch_agent,
)


def host_paths(tmp_path: Path) -> HostPaths:
    return HostPaths(
        data_dir=tmp_path / "host-data",
        model_cache_dir=tmp_path / "host-cache",
        log_dir=tmp_path / "host-logs",
        launch_agent_path=tmp_path / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist",
    )


def test_migrates_model_cache_and_copies_transcripts(tmp_path: Path) -> None:
    source_data = tmp_path / "repository-data"
    source_cache_file = source_data / "model-cache" / "models--parakeet" / "blob"
    source_cache_file.parent.mkdir(parents=True)
    source_cache_file.write_bytes(b"model")
    source_transcript = source_data / "transcripts" / "abcdefghijk.txt"
    source_transcript.parent.mkdir()
    source_transcript.write_text("Transcript.\n", encoding="utf-8")
    paths = host_paths(tmp_path)

    messages = migrate_repository_data(source_data, paths)

    assert not source_cache_file.exists()
    assert (paths.model_cache_dir / "models--parakeet" / "blob").read_bytes() == b"model"
    assert source_transcript.read_text(encoding="utf-8") == "Transcript.\n"
    assert (paths.transcript_dir / source_transcript.name).read_text(encoding="utf-8") == (
        "Transcript.\n"
    )
    assert len(messages) == 2


def test_migration_never_overwrites_existing_host_files(tmp_path: Path) -> None:
    source_data = tmp_path / "repository-data"
    source_model = source_data / "model-cache" / "model"
    source_model.parent.mkdir(parents=True)
    source_model.write_text("source", encoding="utf-8")
    source_transcript = source_data / "transcripts" / "abcdefghijk.txt"
    source_transcript.parent.mkdir()
    source_transcript.write_text("source", encoding="utf-8")
    paths = host_paths(tmp_path)
    paths.create_directories()
    (paths.model_cache_dir / "model").write_text("host", encoding="utf-8")
    (paths.transcript_dir / source_transcript.name).write_text("host", encoding="utf-8")

    migrate_repository_data(source_data, paths)

    assert (paths.model_cache_dir / "model").read_text(encoding="utf-8") == "host"
    assert (paths.transcript_dir / source_transcript.name).read_text(encoding="utf-8") == "host"
    assert source_model.read_text(encoding="utf-8") == "source"
    assert source_transcript.read_text(encoding="utf-8") == "source"


def test_writes_launch_agent_with_host_paths(tmp_path: Path) -> None:
    paths = host_paths(tmp_path)
    executable_dir = tmp_path / "bin"
    executable_dir.mkdir()
    api = executable_dir / "youtube-transcription-api"
    ffmpeg = executable_dir / "ffmpeg"
    deno = executable_dir / "deno"
    for executable in (api, ffmpeg, deno):
        executable.write_text("executable", encoding="utf-8")

    result = write_launch_agent(
        paths,
        api_executable=api,
        ffmpeg_executable=ffmpeg,
        deno_executable=deno,
    )

    with result.open("rb") as handle:
        payload = plistlib.load(handle)
    assert payload["Label"] == LAUNCHD_LABEL
    assert payload["ProgramArguments"] == [str(api.resolve())]
    assert payload["RunAtLoad"] is True
    assert payload["KeepAlive"] is True
    assert payload["EnvironmentVariables"]["YTW_DATA_DIR"] == str(paths.data_dir.resolve())
    assert payload["EnvironmentVariables"]["HF_HUB_CACHE"] == str(
        paths.model_cache_dir.resolve()
    )
    assert payload["StandardOutPath"] == str(paths.log_path)
