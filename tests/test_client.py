from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest

import youtube_transcription_worker.client as client
from youtube_transcription_worker.errors import PipelineError

VIDEO_ID = "dQw4w9WgXcQ"
VIDEO_URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"


def test_submit_and_wait_returns_verified_transcript(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    transcript_dir = tmp_path / "transcripts"
    transcript_dir.mkdir()
    transcript_path = transcript_dir / f"{VIDEO_ID}.txt"
    transcript_path.write_text("Test transcript.\n", encoding="utf-8")
    responses: list[dict[str, Any]] = [
        {"jobId": "job-1", "status": "queued"},
        {"jobId": "job-1", "status": "downloading"},
        {
            "jobId": "job-1",
            "status": "ready",
            "transcriptPath": str(transcript_path),
        },
    ]
    calls: list[tuple[str, str, dict[str, str] | None]] = []

    def fake_request(
        method: str,
        url: str,
        payload: dict[str, str] | None = None,
        *,
        timeout: float = 10,
    ) -> dict[str, Any]:
        del timeout
        calls.append((method, url, payload))
        return responses.pop(0)

    monkeypatch.setattr(client, "request_json", fake_request)
    phases: list[tuple[str, str]] = []

    result = client.submit_and_wait(
        VIDEO_URL,
        base_url="http://localhost:9999/",
        transcript_dir=transcript_dir,
        poll_interval=0,
        timeout=1,
        progress=lambda job_id, status: phases.append((job_id, status)),
    )

    assert result == transcript_path.resolve()
    assert calls == [
        (
            "POST",
            "http://localhost:9999/v1/transcriptions",
            {"youtubeUrl": VIDEO_URL},
        ),
        ("GET", "http://localhost:9999/v1/transcriptions/job-1", None),
        ("GET", "http://localhost:9999/v1/transcriptions/job-1", None),
    ]
    assert phases == [("job-1", "downloading"), ("job-1", "ready")]


def test_submit_and_wait_surfaces_failed_job(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    responses = iter(
        [
            {"jobId": "job-1", "status": "queued"},
            {"jobId": "job-1", "status": "failed", "error": "Download rejected."},
        ]
    )
    monkeypatch.setattr(client, "request_json", lambda *args, **kwargs: next(responses))

    with pytest.raises(client.ClientError, match="Download rejected"):
        client.submit_and_wait(
            VIDEO_URL,
            transcript_dir=tmp_path,
            poll_interval=0,
            timeout=1,
        )


def test_submit_and_wait_rejects_transcript_outside_output_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    transcript_dir = tmp_path / "transcripts"
    transcript_dir.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("Unsafe path.\n", encoding="utf-8")
    responses = iter(
        [
            {"jobId": "job-1", "status": "queued"},
            {"jobId": "job-1", "status": "ready", "transcriptPath": str(outside)},
        ]
    )
    monkeypatch.setattr(client, "request_json", lambda *args, **kwargs: next(responses))

    with pytest.raises(client.ClientError, match="invalid or missing"):
        client.submit_and_wait(
            VIDEO_URL,
            transcript_dir=transcript_dir,
            poll_interval=0,
            timeout=1,
        )


def test_submit_and_wait_validates_url_before_calling_api(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def unexpected_request(*args: object, **kwargs: object) -> dict[str, Any]:
        raise AssertionError("API should not be called")

    monkeypatch.setattr(client, "request_json", unexpected_request)

    with pytest.raises(PipelineError, match="Only youtube.com"):
        client.submit_and_wait("https://example.com/video", transcript_dir=tmp_path)


def test_ensure_service_ready_starts_launch_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    def fake_request(*args: object, **kwargs: object) -> dict[str, str]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise client.ClientError("not ready")
        return {"status": "ready"}

    launchctl_calls: list[list[str]] = []

    def fake_run(arguments: list[str], **kwargs: object) -> CompletedProcess[str]:
        launchctl_calls.append(arguments)
        return CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr(client, "request_json", fake_request)
    monkeypatch.setattr(client.subprocess, "run", fake_run)

    client.ensure_service_ready(timeout=1, poll_interval=0)

    assert attempts == 2
    assert launchctl_calls[0][:2] == ["launchctl", "kickstart"]


def test_ensure_service_ready_reports_missing_launch_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        client,
        "request_json",
        lambda *args, **kwargs: (_ for _ in ()).throw(client.ClientError("not ready")),
    )
    monkeypatch.setattr(
        client.subprocess,
        "run",
        lambda *args, **kwargs: CompletedProcess([], 113, stdout="", stderr="not loaded"),
    )

    with pytest.raises(client.ClientError, match="not installed"):
        client.ensure_service_ready(timeout=1, poll_interval=0)
