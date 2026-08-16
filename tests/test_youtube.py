from __future__ import annotations

import pytest

from youtube_transcription_worker.errors import PipelineError
from youtube_transcription_worker.youtube import validate_youtube_url

VIDEO_ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={VIDEO_ID}",
        f"https://m.youtube.com/watch?v={VIDEO_ID}&t=5",
        f"https://youtu.be/{VIDEO_ID}",
        f"https://www.youtube.com/shorts/{VIDEO_ID}",
        f"https://www.youtube.com/embed/{VIDEO_ID}",
        f"https://www.youtube.com/live/{VIDEO_ID}",
    ],
)
def test_accepts_supported_single_video_urls(url: str) -> None:
    source = validate_youtube_url(url)

    assert source.url == url
    assert source.video_id == VIDEO_ID


@pytest.mark.parametrize(
    "url",
    [
        "",
        f"ftp://youtube.com/watch?v={VIDEO_ID}",
        f"https://example.com/watch?v={VIDEO_ID}",
        f"https://youtube.com.evil.test/watch?v={VIDEO_ID}",
        f"https://user@youtube.com/watch?v={VIDEO_ID}",
        f"https://youtube.com:443/watch?v={VIDEO_ID}",
        f"https://youtube.com:not-a-port/watch?v={VIDEO_ID}",
        f"https://youtube.com/watch?v={VIDEO_ID}&list=PL123",
        "https://youtube.com/playlist?list=PL123",
        "https://youtube.com/watch?v=too-short",
        f"https://youtube.com/watch?v={VIDEO_ID}&v=abcdefghijk",
        f"https://youtu.be/{VIDEO_ID}/extra",
    ],
)
def test_rejects_unsupported_or_ambiguous_urls(url: str) -> None:
    with pytest.raises(PipelineError):
        validate_youtube_url(url)
