from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from youtube_transcription_worker.errors import PipelineError

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}


@dataclass(frozen=True, slots=True)
class YouTubeSource:
    url: str
    video_id: str


def validate_youtube_url(raw_url: str) -> YouTubeSource:
    """Validate a single-video YouTube URL and extract its canonical video ID."""

    candidate = raw_url.strip()
    try:
        parsed = urlsplit(candidate)
    except ValueError as exc:
        raise PipelineError("Invalid YouTube URL.") from exc

    if parsed.scheme not in {"http", "https"}:
        raise PipelineError("YouTube URL must use HTTP or HTTPS.")
    try:
        host = (parsed.hostname or "").lower().rstrip(".")
        has_credentials_or_port = (
            parsed.username is not None or parsed.password is not None or parsed.port is not None
        )
    except ValueError as exc:
        raise PipelineError("Invalid YouTube URL.") from exc
    if has_credentials_or_port:
        raise PipelineError("Invalid YouTube URL.")

    if host not in YOUTUBE_HOSTS:
        raise PipelineError("Only youtube.com and youtu.be video URLs are accepted.")

    query = parse_qs(parsed.query, keep_blank_values=True)
    if "list" in query:
        raise PipelineError("Playlist URLs are not accepted.")

    video_id: str | None = None
    path_parts = [part for part in parsed.path.split("/") if part]

    if host in {"youtu.be", "www.youtu.be"}:
        if len(path_parts) == 1:
            video_id = path_parts[0]
    elif parsed.path.rstrip("/") == "/watch":
        values = query.get("v", [])
        if len(values) == 1:
            video_id = values[0]
    elif len(path_parts) == 2 and path_parts[0] in {"embed", "live", "shorts"}:
        video_id = path_parts[1]

    if video_id is None or VIDEO_ID_PATTERN.fullmatch(video_id) is None:
        raise PipelineError("URL must identify one YouTube video.")

    return YouTubeSource(url=candidate, video_id=video_id)
