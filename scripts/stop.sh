#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"
PID_FILE="${PROJECT_DIR}/run/service.pid"

if [[ ! -f "${PID_FILE}" ]]; then
  print "Service is not running."
  exit 0
fi

SERVICE_PID="$(<"${PID_FILE}")"
if [[ "${SERVICE_PID}" != <-> ]]; then
  print -u2 "Ignoring invalid PID file ${PID_FILE}."
  rm -f "${PID_FILE}"
  exit 1
fi

if ! kill -0 "${SERVICE_PID}" 2>/dev/null; then
  print "Service is not running."
  rm -f "${PID_FILE}"
  exit 0
fi

SERVICE_COMMAND="$(ps -p "${SERVICE_PID}" -o command= 2>/dev/null || true)"
if [[ "${SERVICE_COMMAND}" != *youtube-transcription-api* ]]; then
  print -u2 "PID ${SERVICE_PID} does not belong to this service; removing the stale PID file."
  rm -f "${PID_FILE}"
  exit 1
fi

kill -TERM "${SERVICE_PID}"
for _ in {1..60}; do
  if ! kill -0 "${SERVICE_PID}" 2>/dev/null; then
    rm -f "${PID_FILE}"
    print "Service stopped."
    exit 0
  fi
  sleep 1
done

print -u2 "Service is finishing an active job and has not stopped yet (PID ${SERVICE_PID})."
exit 1
