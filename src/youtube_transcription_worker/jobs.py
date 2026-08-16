from __future__ import annotations

import asyncio
import logging
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from youtube_transcription_worker.config import Settings
from youtube_transcription_worker.downloader import MediaInfo, ToolAvailability
from youtube_transcription_worker.errors import PipelineError, ServiceUnavailableError
from youtube_transcription_worker.schemas import JobStatus
from youtube_transcription_worker.youtube import YouTubeSource

logger = logging.getLogger(__name__)


class Downloader(Protocol):
    def tools_available(self) -> ToolAvailability: ...

    def probe(self, source: YouTubeSource) -> MediaInfo: ...

    def download(self, source: YouTubeSource, work_dir: Path) -> Path: ...

    def convert_to_wav(self, media_path: Path, wav_path: Path, work_dir: Path) -> Path: ...


class Transcriber(Protocol):
    @property
    def loaded(self) -> bool: ...

    def load(self) -> None: ...

    def transcribe(self, wav_path: Path) -> str: ...


@dataclass(slots=True)
class JobRecord:
    job_id: str
    source: YouTubeSource
    status: JobStatus = JobStatus.QUEUED
    transcript_path: Path | None = None
    error: str | None = None


class JobService:
    def __init__(
        self,
        settings: Settings,
        downloader: Downloader,
        transcriber: Transcriber,
    ) -> None:
        self.settings = settings
        self.downloader = downloader
        self.transcriber = transcriber
        self.jobs: dict[str, JobRecord] = {}
        self._active_jobs_by_video_id: dict[str, str] = {}
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._worker_task: asyncio.Task[None] | None = None
        self._accepting = False
        self._model_error: str | None = None

    @property
    def model_error(self) -> str | None:
        return self._model_error

    @property
    def worker_running(self) -> bool:
        return self._worker_task is not None and not self._worker_task.done()

    @property
    def ready(self) -> bool:
        tools = self.downloader.tools_available()
        return self._accepting and self.transcriber.loaded and tools.ready and self.worker_running

    async def start(self) -> None:
        self.settings.create_directories()
        await asyncio.to_thread(self._clear_stale_work_files)

        try:
            await asyncio.to_thread(self.transcriber.load)
        except Exception:
            logger.exception("Unable to load Parakeet model %s", self.settings.model_id)
            self._model_error = "Unable to load the Parakeet model. Check the service log."
            return

        self._accepting = True
        self._worker_task = asyncio.create_task(self._worker(), name="transcription-worker")

    async def stop(self) -> None:
        self._accepting = False
        if self._worker_task is None:
            return

        while True:
            try:
                queued_job_id = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if queued_job_id is not None:
                queued_job = self.jobs.get(queued_job_id)
                if queued_job is not None and queued_job.status is JobStatus.QUEUED:
                    queued_job.status = JobStatus.FAILED
                    queued_job.error = "Service stopped before this job started."
                    self._remove_active_job(queued_job)
            self._queue.task_done()

        await self._queue.put(None)
        await self._worker_task
        self._worker_task = None

    async def submit(self, source: YouTubeSource) -> JobRecord:
        if not self.ready:
            raise ServiceUnavailableError("The transcription service is not ready.")

        cached_path = self._cached_transcript_path(source.video_id)
        if cached_path is not None:
            job = JobRecord(
                job_id=str(uuid4()),
                source=source,
                status=JobStatus.READY,
                transcript_path=cached_path,
            )
            self.jobs[job.job_id] = job
            logger.info("Using cached transcript for YouTube video %s", source.video_id)
            return job

        active_job_id = self._active_jobs_by_video_id.get(source.video_id)
        active_job = self.jobs.get(active_job_id) if active_job_id is not None else None
        if active_job is not None and active_job.status in {
            JobStatus.QUEUED,
            JobStatus.DOWNLOADING,
            JobStatus.TRANSCRIBING,
        }:
            logger.info(
                "Reusing active job %s for YouTube video %s",
                active_job.job_id,
                source.video_id,
            )
            return active_job

        job = JobRecord(job_id=str(uuid4()), source=source)
        self.jobs[job.job_id] = job
        self._active_jobs_by_video_id[source.video_id] = job.job_id
        await self._queue.put(job.job_id)
        return job

    def get(self, job_id: str) -> JobRecord | None:
        return self.jobs.get(job_id)

    def health(self) -> tuple[ToolAvailability, bool]:
        tools = self.downloader.tools_available()
        return tools, self.ready

    async def _worker(self) -> None:
        while True:
            job_id = await self._queue.get()
            try:
                if job_id is None:
                    return
                job = self.jobs.get(job_id)
                if job is not None:
                    await self._process(job)
            finally:
                self._queue.task_done()

    async def _process(self, job: JobRecord) -> None:
        work_dir = self.settings.work_dir / job.job_id
        try:
            work_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
            job.status = JobStatus.DOWNLOADING

            await asyncio.to_thread(self.downloader.probe, job.source)
            media_path = await asyncio.to_thread(self.downloader.download, job.source, work_dir)
            wav_path = await asyncio.to_thread(
                self.downloader.convert_to_wav,
                media_path,
                work_dir / "audio.wav",
                work_dir,
            )

            job.status = JobStatus.TRANSCRIBING
            transcript = await asyncio.to_thread(self.transcriber.transcribe, wav_path)
            job.transcript_path = await asyncio.to_thread(
                self._write_transcript,
                job,
                transcript,
            )
            job.status = JobStatus.READY
        except PipelineError as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
        except Exception:
            logger.exception("Unexpected failure while processing job %s", job.job_id)
            job.status = JobStatus.FAILED
            job.error = "The local transcription job failed unexpectedly."
        finally:
            self._remove_active_job(job)
            await asyncio.to_thread(self._remove_work_path, work_dir)

    def _cached_transcript_path(self, video_id: str) -> Path | None:
        target = self.settings.transcript_dir / f"{video_id}.txt"
        try:
            self._require_child(target, self.settings.transcript_dir)
            target_stat = target.lstat()
        except FileNotFoundError:
            return None
        except PipelineError:
            logger.warning("Ignoring unsafe cached transcript path %s", target)
            return None

        if target.is_symlink() or not stat.S_ISREG(target_stat.st_mode) or target_stat.st_size == 0:
            return None
        return target.resolve(strict=True)

    def _remove_active_job(self, job: JobRecord) -> None:
        if self._active_jobs_by_video_id.get(job.source.video_id) == job.job_id:
            self._active_jobs_by_video_id.pop(job.source.video_id, None)

    def _write_transcript(self, job: JobRecord, transcript: str) -> Path:
        text = transcript.strip()
        if not text:
            raise PipelineError("The video did not produce any transcript text.")

        target = self.settings.transcript_dir / f"{job.source.video_id}.txt"
        temporary = self.settings.transcript_dir / f".{job.source.video_id}.{job.job_id}.tmp"
        self._require_child(target, self.settings.transcript_dir)
        self._require_child(temporary, self.settings.transcript_dir)

        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

        return target.resolve(strict=True)

    def _clear_stale_work_files(self) -> None:
        for path in self.settings.work_dir.iterdir():
            self._remove_work_path(path)

    @staticmethod
    def _remove_work_path(path: Path) -> None:
        try:
            if path.is_symlink() or path.is_file():
                path.unlink(missing_ok=True)
            elif path.is_dir():
                shutil.rmtree(path)
        except FileNotFoundError:
            return
        except OSError:
            logger.exception("Unable to remove temporary work path %s", path)

    @staticmethod
    def _require_child(path: Path, parent: Path) -> None:
        try:
            path.resolve(strict=False).relative_to(parent.resolve(strict=True))
        except (FileNotFoundError, ValueError) as exc:
            raise PipelineError("Unsafe transcript output path.") from exc
