#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"
PID_FILE="${PROJECT_DIR}/run/service.pid"

if [[ ! -f "${PID_FILE}" ]]; then
  print "Service is not running."
  exit 1
fi

SERVICE_PID="$(<"${PID_FILE}")"
if [[ "${SERVICE_PID}" != <-> ]] || ! kill -0 "${SERVICE_PID}" 2>/dev/null; then
  print "Service is not running (stale PID file)."
  exit 1
fi

SERVICE_COMMAND="$(ps -p "${SERVICE_PID}" -o command= 2>/dev/null || true)"
if [[ "${SERVICE_COMMAND}" != *youtube-transcription-api* ]]; then
  print "Service is not running (PID belongs to another process)."
  exit 1
fi

print "Service process is running with PID ${SERVICE_PID}."
curl -fsS http://127.0.0.1:3410/health
print
