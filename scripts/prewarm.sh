#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"
PREWARM_COMMAND="${PROJECT_DIR}/.venv/bin/youtube-transcription-prewarm"

if [[ ! -x "${PREWARM_COMMAND}" ]]; then
  print -u2 "Project environment is missing. Run ./scripts/setup.sh first."
  exit 1
fi

cd "${PROJECT_DIR}"
"${PREWARM_COMMAND}"
