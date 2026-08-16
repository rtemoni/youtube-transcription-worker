from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response, status

from youtube_transcription_worker.config import Settings
from youtube_transcription_worker.downloader import NativeMediaDownloader
from youtube_transcription_worker.errors import PipelineError, ServiceUnavailableError
from youtube_transcription_worker.jobs import Downloader, JobService, Transcriber
from youtube_transcription_worker.model import ParakeetTranscriber
from youtube_transcription_worker.schemas import (
    CreateJobResponse,
    HealthResponse,
    JobResponse,
    TranscriptionRequest,
)
from youtube_transcription_worker.youtube import validate_youtube_url


def create_app(
    settings: Settings | None = None,
    downloader: Downloader | None = None,
    transcriber: Transcriber | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.default()
    resolved_downloader = downloader or NativeMediaDownloader(resolved_settings)
    resolved_transcriber = transcriber or ParakeetTranscriber(resolved_settings)
    service = JobService(resolved_settings, resolved_downloader, resolved_transcriber)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await service.start()
        try:
            yield
        finally:
            await service.stop()

    application = FastAPI(
        title="Local Parakeet YouTube Transcription API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.job_service = service

    @application.post(
        "/v1/transcriptions",
        response_model=CreateJobResponse,
        status_code=status.HTTP_202_ACCEPTED,
    )
    async def create_transcription(request: TranscriptionRequest) -> CreateJobResponse:
        try:
            source = validate_youtube_url(request.youtubeUrl)
            job = await service.submit(source)
        except PipelineError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
        except ServiceUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        return CreateJobResponse(jobId=job.job_id, status=job.status)

    @application.get(
        "/v1/transcriptions/{job_id}",
        response_model=JobResponse,
        response_model_exclude_none=True,
    )
    async def get_transcription(job_id: str) -> JobResponse:
        job = service.get(job_id)
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
        return JobResponse(
            jobId=job.job_id,
            status=job.status,
            transcriptPath=str(job.transcript_path) if job.transcript_path is not None else None,
            error=job.error,
        )

    @application.get(
        "/health",
        response_model=HealthResponse,
        response_model_exclude_none=True,
    )
    async def health(response: Response) -> HealthResponse:
        tools, ready = service.health()
        if not ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(
            status="ready" if ready else "unavailable",
            model=resolved_settings.model_id,
            modelLoaded=resolved_transcriber.loaded,
            workerRunning=service.worker_running,
            ytDlpAvailable=tools.yt_dlp,
            ffmpegAvailable=tools.ffmpeg,
            denoAvailable=tools.deno,
            error=service.model_error,
        )

    return application


app = create_app()
