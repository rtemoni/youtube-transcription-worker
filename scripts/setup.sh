#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  print -u2 "This service requires an Apple Silicon Mac."
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  print -u2 "uv is required: https://docs.astral.sh/uv/getting-started/installation/"
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  print -u2 "FFmpeg is required. Install it with: brew install ffmpeg"
  exit 1
fi

if ! command -v deno >/dev/null 2>&1; then
  print -u2 "Deno is required for YouTube downloads. Install it with: brew install deno"
  exit 1
fi

mkdir -p "${PROJECT_DIR}/data/transcripts" "${PROJECT_DIR}/data/work"
mkdir -p "${PROJECT_DIR}/data/model-cache" "${PROJECT_DIR}/logs" "${PROJECT_DIR}/run"

cd "${PROJECT_DIR}"
uv sync --locked

print "Setup complete. Run ./scripts/prewarm.sh before starting the service."
