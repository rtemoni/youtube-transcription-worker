from __future__ import annotations

import threading
import time
from pathlib import Path

from conftest import FakeDownloader, FakeTranscriber
from fastapi.testclient import TestClient

from youtube_transcription_worker.app import create_app
from youtube_transcription_worker.config import Settings

VIDEO_ID = "dQw4w9WgXcQ"
VIDEO_URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"


def wait_for_terminal(client: TestClient, job_id: str) -> dict[str, str]:
    for _ in range(200):
        response = client.get(f"/v1/transcriptions/{job_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["status"] in {"ready", "failed"}:
            return payload
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def test_health_and_successful_transcription(settings: Settings) -> None:
    downloader = FakeDownloader()
    transcriber = FakeTranscriber("First line.\nSecond line.")
    app = create_app(settings, downloader, transcriber)

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {
            "status": "ready",
            "model": settings.model_id,
            "modelLoaded": True,
            "workerRunning": True,
            "ytDlpAvailable": True,
            "ffmpegAvailable": True,
            "denoAvailable": True,
        }

        response = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL})
        assert response.status_code == 202
        assert response.json()["status"] == "queued"

        result = wait_for_terminal(client, response.json()["jobId"])
        assert result["status"] == "ready"
        transcript_path = Path(result["transcriptPath"])
        assert transcript_path == (settings.transcript_dir / f"{VIDEO_ID}.txt").resolve()
        assert transcript_path.read_text(encoding="utf-8") == "First line.\nSecond line.\n"
        assert list(settings.work_dir.iterdir()) == []
        assert list(settings.transcript_dir.glob("*.tmp")) == []

    assert transcriber.load_count == 1
    assert transcriber.transcribe_count == 1
    assert downloader.events == ["probe", "download", "convert"]


def test_request_accepts_only_youtube_url_field(settings: Settings) -> None:
    app = create_app(settings, FakeDownloader(), FakeTranscriber())

    with TestClient(app) as client:
        assert client.post("/v1/transcriptions", json={"youtube_url": VIDEO_URL}).status_code == 422
        assert (
            client.post(
                "/v1/transcriptions",
                json={"youtubeUrl": VIDEO_URL, "externalId": "not-allowed"},
            ).status_code
            == 422
        )
        invalid = client.post(
            "/v1/transcriptions",
            json={"youtubeUrl": "https://example.com/video"},
        )
        assert invalid.status_code == 422
        assert "Only youtube.com" in invalid.json()["detail"]


def test_failed_job_has_safe_error_and_cleans_media(settings: Settings) -> None:
    app = create_app(settings, FakeDownloader(fail_at="convert"), FakeTranscriber())

    with TestClient(app) as client:
        created = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}).json()
        result = wait_for_terminal(client, created["jobId"])

        assert result == {
            "jobId": created["jobId"],
            "status": "failed",
            "error": "Unable to convert the downloaded audio.",
        }
        assert list(settings.work_dir.iterdir()) == []
        assert not (settings.transcript_dir / f"{VIDEO_ID}.txt").exists()


def test_model_load_failure_keeps_api_unavailable(settings: Settings) -> None:
    app = create_app(settings, FakeDownloader(), FakeTranscriber(fail_load=True))

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 503
        assert health.json()["modelLoaded"] is False
        assert health.json()["workerRunning"] is False
        assert "Unable to load" in health.json()["error"]

        created = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL})
        assert created.status_code == 503


def test_restart_forgets_jobs_but_reuses_completed_files(settings: Settings) -> None:
    first_app = create_app(settings, FakeDownloader(), FakeTranscriber("Persistent result"))
    with TestClient(first_app) as first_client:
        created = first_client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}).json()
        result = wait_for_terminal(first_client, created["jobId"])
        transcript_path = Path(result["transcriptPath"])

    second_downloader = FakeDownloader()
    second_transcriber = FakeTranscriber()
    second_app = create_app(settings, second_downloader, second_transcriber)
    with TestClient(second_app) as second_client:
        missing = second_client.get(f"/v1/transcriptions/{created['jobId']}")
        assert missing.status_code == 404
        assert transcript_path.read_text(encoding="utf-8") == "Persistent result\n"

        repeated = second_client.post(
            "/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}
        ).json()
        assert repeated["status"] == "ready"
        assert wait_for_terminal(second_client, repeated["jobId"])["transcriptPath"] == str(
            transcript_path
        )

    assert second_downloader.events == []
    assert second_transcriber.transcribe_count == 0


def test_jobs_are_transcribed_one_at_a_time(settings: Settings) -> None:
    class TrackingTranscriber(FakeTranscriber):
        def __init__(self) -> None:
            super().__init__()
            self.active = 0
            self.maximum_active = 0
            self.lock = threading.Lock()

        def transcribe(self, wav_path: Path) -> str:
            with self.lock:
                self.active += 1
                self.maximum_active = max(self.maximum_active, self.active)
            try:
                time.sleep(0.05)
                return super().transcribe(wav_path)
            finally:
                with self.lock:
                    self.active -= 1

    transcriber = TrackingTranscriber()
    app = create_app(settings, FakeDownloader(), transcriber)

    with TestClient(app) as client:
        first = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}).json()
        second_url = "https://www.youtube.com/watch?v=abcdefghijk"
        second = client.post("/v1/transcriptions", json={"youtubeUrl": second_url}).json()
        assert wait_for_terminal(client, first["jobId"])["status"] == "ready"
        assert wait_for_terminal(client, second["jobId"])["status"] == "ready"

    assert transcriber.maximum_active == 1


def test_existing_transcript_is_returned_without_processing(settings: Settings) -> None:
    settings.create_directories()
    transcript_path = settings.transcript_dir / f"{VIDEO_ID}.txt"
    transcript_path.write_text("cached transcript\n", encoding="utf-8")
    downloader = FakeDownloader()
    transcriber = FakeTranscriber("new transcript")
    app = create_app(settings, downloader, transcriber)

    with TestClient(app) as client:
        created = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}).json()
        assert created["status"] == "ready"
        result = wait_for_terminal(client, created["jobId"])
        assert result == {
            "jobId": created["jobId"],
            "status": "ready",
            "transcriptPath": str(transcript_path.resolve()),
        }

    assert transcript_path.read_text(encoding="utf-8") == "cached transcript\n"
    assert downloader.events == []
    assert transcriber.transcribe_count == 0
    assert list(settings.transcript_dir.glob(".*.tmp")) == []


def test_empty_transcript_file_is_not_a_cache_hit(settings: Settings) -> None:
    settings.create_directories()
    transcript_path = settings.transcript_dir / f"{VIDEO_ID}.txt"
    transcript_path.touch()
    downloader = FakeDownloader()
    transcriber = FakeTranscriber("replacement transcript")
    app = create_app(settings, downloader, transcriber)

    with TestClient(app) as client:
        created = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}).json()
        assert created["status"] == "queued"
        assert wait_for_terminal(client, created["jobId"])["status"] == "ready"

    assert transcript_path.read_text(encoding="utf-8") == "replacement transcript\n"
    assert downloader.events == ["probe", "download", "convert"]
    assert transcriber.transcribe_count == 1


def test_duplicate_active_submission_reuses_the_same_job(settings: Settings) -> None:
    probe_started = threading.Event()
    continue_probe = threading.Event()

    class BlockingDownloader(FakeDownloader):
        def probe(self, source):  # type: ignore[no-untyped-def]
            probe_started.set()
            assert continue_probe.wait(timeout=2)
            return super().probe(source)

    downloader = BlockingDownloader()
    transcriber = FakeTranscriber()
    app = create_app(settings, downloader, transcriber)

    with TestClient(app) as client:
        first = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}).json()
        assert probe_started.wait(timeout=2)
        duplicate = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}).json()
        assert duplicate == {"jobId": first["jobId"], "status": "downloading"}

        continue_probe.set()
        assert wait_for_terminal(client, first["jobId"])["status"] == "ready"

    assert downloader.events == ["probe", "download", "convert"]
    assert transcriber.transcribe_count == 1


def test_reports_each_active_job_phase(settings: Settings) -> None:
    probe_started = threading.Event()
    continue_probe = threading.Event()
    transcription_started = threading.Event()
    continue_transcription = threading.Event()

    class BlockingDownloader(FakeDownloader):
        def probe(self, source):  # type: ignore[no-untyped-def]
            probe_started.set()
            assert continue_probe.wait(timeout=2)
            return super().probe(source)

    class BlockingTranscriber(FakeTranscriber):
        def transcribe(self, wav_path: Path) -> str:
            transcription_started.set()
            assert continue_transcription.wait(timeout=2)
            return super().transcribe(wav_path)

    app = create_app(settings, BlockingDownloader(), BlockingTranscriber())
    with TestClient(app) as client:
        created = client.post("/v1/transcriptions", json={"youtubeUrl": VIDEO_URL}).json()
        assert probe_started.wait(timeout=2)
        downloading = client.get(f"/v1/transcriptions/{created['jobId']}").json()
        assert downloading["status"] == "downloading"

        continue_probe.set()
        assert transcription_started.wait(timeout=2)
        transcribing = client.get(f"/v1/transcriptions/{created['jobId']}").json()
        assert transcribing["status"] == "transcribing"

        continue_transcription.set()
        assert wait_for_terminal(client, created["jobId"])["status"] == "ready"
