# Local YouTube Transcription API

A localhost-only API for transcribing individual YouTube videos on Apple Silicon. It runs
[yt-dlp](https://github.com/yt-dlp/yt-dlp), FFmpeg, and
[Parakeet MLX](https://github.com/senstella/parakeet-mlx) natively on macOS so inference can use
the Apple GPU.
Completed transcripts are UTF-8 text files stored in
`~/Library/Application Support/YouTubeTranscriptionWorker/transcripts`.

## Quickstart

Clone the repository and run the one-time installer. It installs an isolated host-level Python
tool, migrates existing
transcripts and model files, prewarms the shared model cache, registers a macOS LaunchAgent, and
places `transcribe` in `~/.local/bin` for Bash and Zsh:

```bash
git clone https://github.com/rtemoni/youtube-transcription-worker.git
cd youtube-transcription-worker
./install.sh
```

Open a new terminal, then pass a single YouTube URL to the command. It starts or reuses the shared
host service, downloads the video's audio, waits for transcription, and prints the completed host
file path:

```bash
transcribe 'https://www.youtube.com/watch?v=87DyyMV0kCY'
```

```console
Job <job-id>: downloading
Job <job-id>: transcribing
/Users/you/Library/Application Support/YouTubeTranscriptionWorker/transcripts/87DyyMV0kCY.txt
```

Run the same command again and the service detects the existing non-empty transcript, skips the
download and Parakeet inference, and returns the path immediately:

```console
$ transcribe 'https://www.youtube.com/watch?v=87DyyMV0kCY'
Job <job-id>: ready
/Users/you/Library/Application Support/YouTubeTranscriptionWorker/transcripts/87DyyMV0kCY.txt
```

The curl API remains available for other projects that need to manage asynchronous jobs
themselves. Ensure the LaunchAgent is running, then submit the video:

```bash
youtube-transcription-service start

curl -sS -X POST http://127.0.0.1:3410/v1/transcriptions \
  -H 'content-type: application/json' \
  -d '{"youtubeUrl":"https://www.youtube.com/watch?v=87DyyMV0kCY"}'
```

The submission returns a job ID:

```json
{"jobId":"<job-id>","status":"queued"}
```

Poll that job until it is ready:

```bash
curl -sS http://127.0.0.1:3410/v1/transcriptions/<job-id>
```

```json
{
  "jobId": "<job-id>",
  "status": "ready",
  "transcriptPath": "/Users/you/Library/Application Support/YouTubeTranscriptionWorker/transcripts/87DyyMV0kCY.txt"
}
```

The completed file begins with the following 200 words:

```console
$ cat "$HOME/Library/Application Support/YouTubeTranscriptionWorker/transcripts/87DyyMV0kCY.txt"
Thank you everyone for coming. I'm Eric from Alignment and Safety Research for OpenAI. I'm here with Mike from Security and Infrastructure. Today I'm gonna talk about what I think is the most qualitatively interesting example of AI capabilities that I've ever seen, and how this inadvertently led to the OpenAI Hugging Face incident. Okay, so a couple weeks ago, Hugging Face, which is an open source data set and model provider, put out a statement, uh security disclosure saying they were under a cyber attack. And what made this event uh unprecedented was that they said it was driven end to end by an autonomous AI agent system. In the few days following that attack, we at OpenAI disclosed that we in fact had caused this incident inadvertently as a side effect of one of the cybersecurity evaluations that we were running on one of our frontier models. And so what Mike and I are gonna do in this talk is describe the lead up to the incident, what ended up happening, and the remediation we've been doing in the last few days and weeks uh to improve this. Okay, let me start with a few caveats and framing.
```

## Requirements

- Apple Silicon Mac running macOS
- Python 3.11–3.14
- [`uv`](https://docs.astral.sh/uv/)
- FFmpeg (`brew install ffmpeg`)
- [Deno](https://deno.com/) 2.3 or newer (`brew install deno`)

## Setup and operation

For the normal one-time installation:

```bash
./install.sh
transcribe 'https://www.youtube.com/watch?v=VIDEO_ID'
```

The installed service can be managed from any directory:

```bash
youtube-transcription-service status
youtube-transcription-service restart
youtube-transcription-service stop
youtube-transcription-service start
```

The service binds only to `http://127.0.0.1:3410`. Startup waits for the Parakeet model to
load before reporting that the API is ready. The LaunchAgent starts it for the logged-in user and
keeps one shared model process available to every native project on the Mac.

Host files use standard per-user macOS locations:

```text
~/.local/share/uv/tools/youtube-transcription-worker/        installed Python tool
~/Library/Application Support/YouTubeTranscriptionWorker/   transcripts and work state
~/Library/Caches/huggingface/hub/                            shared Hugging Face model cache
~/Library/Logs/YouTubeTranscriptionWorker/service.log       service log
~/Library/LaunchAgents/io.github.rtemoni.youtube-transcription-worker.plist
```

`YTW_DATA_DIR`, `YTW_MODEL_CACHE_DIR`, `YTW_LOG_DIR`, `HF_HUB_CACHE`, and `HF_HOME` can override
the default data and model-cache locations when `install.sh` is run. The explicit
`YTW_MODEL_CACHE_DIR` setting has highest priority.

To stop the LaunchAgent and remove the installed commands:

```bash
./uninstall.sh
```

Uninstalling preserves transcripts, the shared model cache, and service logs. Their locations are
printed at the end so they can be reviewed or removed manually.

## API

Submit one video URL:

```bash
curl -sS -X POST http://127.0.0.1:3410/v1/transcriptions \
  -H 'content-type: application/json' \
  -d '{"youtubeUrl":"https://www.youtube.com/watch?v=VIDEO_ID"}'
```

The response is immediate. A new video is `queued`; one with an existing transcript is `ready`:

```json
{"jobId":"b284a906-26e3-4b3a-8be0-aa2e92f53400","status":"queued"}
```

Poll the job:

```bash
curl -sS http://127.0.0.1:3410/v1/transcriptions/JOB_ID
```

When ready, the response contains the absolute path to
`~/Library/Application Support/YouTubeTranscriptionWorker/transcripts/<video-id>.txt`. Valid
status values are `queued`, `downloading`,
`transcribing`, `ready`, and `failed`.

Health information is available from:

```bash
curl -sS http://127.0.0.1:3410/health
```

## Runtime behavior

- Only individual `youtube.com` and `youtu.be` video URLs are accepted.
- Playlists, current/upcoming livestreams, inaccessible videos, videos longer than 8 hours,
  and downloads over 500 MB are rejected.
- One job runs at a time. Jobs wait in memory and are not restored after a restart.
- Completed transcript files survive restarts and act as the persistent cache. Re-submitting the
  same video returns its existing non-empty transcript without downloading or transcribing again.
- Duplicate submissions while a video is still processing reuse the active job instead of adding
  another job to the queue.
- New transcripts are published with an atomic rename, so partial transcript files are never
  exposed.
- Downloaded media and converted WAV files are deleted after every successful or failed job.

The Hugging Face cache stores model revisions as shared `refs`, `blobs`, and `snapshots`. Multiple
projects should call this one API rather than loading separate copies of the model into Metal
memory. Dockerized callers cannot reach this localhost binding without an explicit host-networking
configuration.

Only download and transcribe videos when YouTube, the rights holder, or applicable law permits
you to do so.

## Development

```bash
./scripts/setup.sh
uv run pytest
uv run ruff check .
```

Tests use fake download and transcription adapters; they do not download videos or model files.

## License

This project is source-available under the
[PolyForm Noncommercial License 1.0.0](LICENSE). Personal and other noncommercial uses are
permitted; commercial use requires separate permission from the licensor. Dependencies and the
downloaded Parakeet model remain subject to their own licenses, as listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
