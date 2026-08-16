from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class JobStatus(StrEnum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    TRANSCRIBING = "transcribing"
    READY = "ready"
    FAILED = "failed"


class TranscriptionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    youtubeUrl: str = Field(min_length=1, max_length=2048)


class CreateJobResponse(BaseModel):
    jobId: str
    status: JobStatus


class JobResponse(BaseModel):
    jobId: str
    status: JobStatus
    transcriptPath: str | None = None
    error: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ready", "unavailable"]
    model: str
    modelLoaded: bool
    workerRunning: bool
    ytDlpAvailable: bool
    ffmpegAvailable: bool
    denoAvailable: bool
    error: str | None = None
