from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from youtube_transcription_worker.config import Settings
from youtube_transcription_worker.errors import PipelineError
from youtube_transcription_worker.host import LAUNCHD_LABEL
from youtube_transcription_worker.youtube import validate_youtube_url

DEFAULT_BASE_URL = "http://127.0.0.1:3410"
ACTIVE_STATUSES = {"queued", "downloading", "transcribing"}
DEFAULT_JOB_TIMEOUT = 12 * 60 * 60
DEFAULT_STARTUP_TIMEOUT = 10 * 60


class ClientError(Exception):
    """A local API or response error that is safe to print."""


def request_json(
    method: str,
    url: str,
    payload: dict[str, str] | None = None,
    *,
    timeout: float = 10.0,
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        url,
        data=body,
        headers={"content-type": "application/json"} if body is not None else {},
        method=method,
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = _response_detail(exc.read())
        raise ClientError(f"API returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise ClientError(f"Cannot reach the local transcription API: {reason}") from exc

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ClientError("The transcription API returned invalid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ClientError("The transcription API returned an unexpected response.")
    return parsed


def submit_and_wait(
    youtube_url: str,
    *,
    base_url: str = DEFAULT_BASE_URL,
    transcript_dir: Path | None = None,
    timeout: float = DEFAULT_JOB_TIMEOUT,
    poll_interval: float = 2.0,
    progress: Callable[[str, str], None] | None = None,
) -> Path:
    source = validate_youtube_url(youtube_url)
    normalized_base_url = base_url.rstrip("/")
    output_root = transcript_dir or Settings.default().transcript_dir

    created = request_json(
        "POST",
        f"{normalized_base_url}/v1/transcriptions",
        {"youtubeUrl": source.url},
    )
    job_id = created.get("jobId")
    if not isinstance(job_id, str) or not job_id:
        raise ClientError("The transcription API did not return a jobId.")

    deadline = time.monotonic() + timeout
    last_status: str | None = None
    while time.monotonic() < deadline:
        job = request_json("GET", f"{normalized_base_url}/v1/transcriptions/{job_id}")
        status = job.get("status")
        if not isinstance(status, str):
            raise ClientError("The transcription API returned an invalid job status.")
        if status != last_status:
            if progress is not None:
                progress(job_id, status)
            last_status = status

        if status == "ready":
            return _verify_transcript_path(job.get("transcriptPath"), output_root)
        if status == "failed":
            error = job.get("error")
            message = error if isinstance(error, str) and error else "transcription failed"
            raise ClientError(f"Transcription job failed: {message}")
        if status not in ACTIVE_STATUSES:
            raise ClientError(f"Unknown transcription job status: {status}")

        time.sleep(poll_interval)

    raise ClientError(f"Timed out waiting for transcription job {job_id}.")


def ensure_service_ready(
    *,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = DEFAULT_STARTUP_TIMEOUT,
    poll_interval: float = 2.0,
    start_launch_agent: bool = True,
) -> None:
    normalized_base_url = base_url.rstrip("/")
    health_url = f"{normalized_base_url}/health"
    try:
        request_json("GET", health_url, timeout=2)
        return
    except ClientError:
        pass

    if start_launch_agent:
        domain_target = f"gui/{os.getuid()}/{LAUNCHD_LABEL}"
        result = subprocess.run(
            ["launchctl", "kickstart", domain_target],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise ClientError(
                "The host transcription service is not installed or could not be started. "
                "Run install.sh again."
            )

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            request_json("GET", health_url, timeout=2)
            return
        except ClientError:
            time.sleep(poll_interval)
    raise ClientError("Timed out waiting for the host transcription service to become ready.")


def _response_detail(raw: bytes) -> str:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "request failed"
    if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
        return payload["detail"]
    return "request failed"


def _verify_transcript_path(raw_path: object, transcript_dir: Path) -> Path:
    if not isinstance(raw_path, str) or not raw_path:
        raise ClientError("Ready job did not include transcriptPath.")

    try:
        expected_root = transcript_dir.resolve(strict=True)
        resolved = Path(raw_path).resolve(strict=True)
        resolved.relative_to(expected_root)
    except (FileNotFoundError, ValueError) as exc:
        raise ClientError("API returned an invalid or missing host transcript path.") from exc
    if not resolved.is_file() or resolved.suffix != ".txt":
        raise ClientError("API transcriptPath is not a text file.")
    return resolved


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Submit one YouTube URL and wait for its local transcript."
    )
    parser.add_argument("youtube_url", help="Single YouTube video URL")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_JOB_TIMEOUT,
        help="Maximum seconds to wait for completion (default: 43200)",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=2.0,
        help="Seconds between job polls (default: 2)",
    )
    parser.add_argument(
        "--startup-timeout",
        type=float,
        default=DEFAULT_STARTUP_TIMEOUT,
        help="Maximum seconds to wait for the host service to load (default: 600)",
    )
    args = parser.parse_args()
    if args.timeout <= 0 or args.poll_interval <= 0 or args.startup_timeout <= 0:
        parser.error("timeouts and poll interval must be positive")
    return args


def report_progress(job_id: str, status: str) -> None:
    print(f"Job {job_id}: {status}", file=sys.stderr)


def main() -> int:
    args = parse_args()
    try:
        ensure_service_ready(timeout=args.startup_timeout, poll_interval=args.poll_interval)
        transcript_path = submit_and_wait(
            args.youtube_url,
            timeout=args.timeout,
            poll_interval=args.poll_interval,
            progress=report_progress,
        )
    except (ClientError, PipelineError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(transcript_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
