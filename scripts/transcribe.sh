#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"

if (( $# != 1 )) || [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  print -u2 "Usage: transcribe <youtube-url>"
  if (( $# == 1 )); then
    exit 0
  fi
  exit 2
fi

exec "${PROJECT_DIR}/scripts/start.sh" "$1"
