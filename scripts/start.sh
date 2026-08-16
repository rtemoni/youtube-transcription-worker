#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"
PID_FILE="${PROJECT_DIR}/run/service.pid"
LOG_FILE="${PROJECT_DIR}/logs/service.log"
SERVICE_COMMAND="${PROJECT_DIR}/.venv/bin/youtube-transcription-api"
SUBMIT_COMMAND="${PROJECT_DIR}/.venv/bin/youtube-transcription-submit"
YOUTUBE_URL="${1:-}"

if (( $# > 1 )); then
  print -u2 "Usage: ./scripts/start.sh [youtube-url]"
  exit 2
fi

mkdir -p "${PROJECT_DIR}/logs" "${PROJECT_DIR}/run"

if [[ ! -x "${SERVICE_COMMAND}" || ! -x "${SUBMIT_COMMAND}" ]]; then
  print -u2 "Project environment is missing. Run ./scripts/setup.sh first."
  exit 1
fi

submit_if_requested() {
  if [[ -n "${YOUTUBE_URL}" ]]; then
    "${SUBMIT_COMMAND}" "${YOUTUBE_URL}"
  fi
}

if curl -fsS --max-time 2 http://127.0.0.1:3410/health >/dev/null 2>&1; then
  print "Service is already ready at http://127.0.0.1:3410."
  submit_if_requested
  exit 0
fi

if [[ -f "${PID_FILE}" ]]; then
  EXISTING_PID="$(<"${PID_FILE}")"
  if [[ "${EXISTING_PID}" == <-> ]] && kill -0 "${EXISTING_PID}" 2>/dev/null; then
    EXISTING_COMMAND="$(ps -p "${EXISTING_PID}" -o command= 2>/dev/null || true)"
    if [[ "${EXISTING_COMMAND}" == *youtube-transcription-api* ]]; then
      print "Service is running with PID ${EXISTING_PID}; waiting for readiness."
      SERVICE_PID="${EXISTING_PID}"
    fi
  fi
  if [[ -z "${SERVICE_PID:-}" ]]; then
    rm -f "${PID_FILE}"
  fi
fi

if [[ -z "${SERVICE_PID:-}" ]]; then
  cd "${PROJECT_DIR}"
  nohup "${SERVICE_COMMAND}" >>"${LOG_FILE}" 2>&1 &
  SERVICE_PID=$!
  print "${SERVICE_PID}" >"${PID_FILE}"
fi

for _ in {1..120}; do
  if ! kill -0 "${SERVICE_PID}" 2>/dev/null; then
    print -u2 "Service exited before becoming ready. See ${LOG_FILE}."
    rm -f "${PID_FILE}"
    exit 1
  fi

  if curl -fsS --max-time 2 http://127.0.0.1:3410/health >/dev/null 2>&1; then
    print "Service is ready at http://127.0.0.1:3410 (PID ${SERVICE_PID})."
    submit_if_requested
    exit 0
  fi

  sleep 5
done

print -u2 "Service is still loading after 10 minutes. Check ${LOG_FILE}."
exit 1
