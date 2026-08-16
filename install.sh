#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
LEGACY_COMMAND_TARGET="${SCRIPT_DIR}/scripts/transcribe.sh"
PATH_MARKER="# Local Parakeet YouTube transcription command"
LAUNCHD_LABEL="io.github.rtemoni.youtube-transcription-worker"
LEGACY_LAUNCHD_LABEL="com.clawagent.youtube-transcription-worker"

if (( $# != 0 )); then
  print -u2 "Usage: ./install.sh"
  exit 2
fi

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  print -u2 "This service requires an Apple Silicon Mac."
  exit 1
fi

for required_command in uv ffmpeg deno launchctl; do
  if ! command -v "${required_command}" >/dev/null 2>&1; then
    print -u2 "Required command is missing: ${required_command}"
    exit 1
  fi
done

TOOL_BIN_DIR="$(uv tool dir --bin)"
TRANSCRIBE_COMMAND="${TOOL_BIN_DIR}/transcribe"
if [[ -L "${TRANSCRIBE_COMMAND}" ]] && [[ "$(readlink "${TRANSCRIBE_COMMAND}")" == "${LEGACY_COMMAND_TARGET}" ]]; then
  rm -f "${TRANSCRIBE_COMMAND}"
fi

print "Installing the host-level Python tool..."
uv tool install --reinstall --python 3.13 "${SCRIPT_DIR}"

HOST_CONFIGURE_COMMAND="${TOOL_BIN_DIR}/youtube-transcription-host-configure"
PREWARM_COMMAND="${TOOL_BIN_DIR}/youtube-transcription-prewarm"
SERVICE_COMMAND="${TOOL_BIN_DIR}/youtube-transcription-service"
API_COMMAND="${TOOL_BIN_DIR}/youtube-transcription-api"

for installed_command in \
  "${TRANSCRIBE_COMMAND}" \
  "${HOST_CONFIGURE_COMMAND}" \
  "${PREWARM_COMMAND}" \
  "${SERVICE_COMMAND}" \
  "${API_COMMAND}"; do
  if [[ ! -x "${installed_command}" ]]; then
    print -u2 "uv did not install the expected command: ${installed_command}"
    exit 1
  fi
done

HOST_DATA_DIR="${YTW_DATA_DIR:-${HOME}/Library/Application Support/YouTubeTranscriptionWorker}"
if [[ -n "${YTW_MODEL_CACHE_DIR:-}" ]]; then
  HOST_MODEL_CACHE_DIR="${YTW_MODEL_CACHE_DIR}"
elif [[ -n "${HF_HUB_CACHE:-}" ]]; then
  HOST_MODEL_CACHE_DIR="${HF_HUB_CACHE}"
elif [[ -n "${HF_HOME:-}" ]]; then
  HOST_MODEL_CACHE_DIR="${HF_HOME}/hub"
else
  HOST_MODEL_CACHE_DIR="${HOME}/Library/Caches/huggingface/hub"
fi
HOST_LOG_DIR="${YTW_LOG_DIR:-${HOME}/Library/Logs/YouTubeTranscriptionWorker}"
LAUNCH_AGENT_PATH="${HOME}/Library/LaunchAgents/${LAUNCHD_LABEL}.plist"
LEGACY_LAUNCH_AGENT_PATH="${HOME}/Library/LaunchAgents/${LEGACY_LAUNCHD_LABEL}.plist"

export YTW_DATA_DIR="${HOST_DATA_DIR}"
export YTW_MODEL_CACHE_DIR="${HOST_MODEL_CACHE_DIR}"
export YTW_LOG_DIR="${HOST_LOG_DIR}"

"${HOST_CONFIGURE_COMMAND}" \
  --source-data-dir "${SCRIPT_DIR}/data" \
  --api-executable "${API_COMMAND}" \
  --ffmpeg-executable "$(command -v ffmpeg)" \
  --deno-executable "$(command -v deno)"

print "Prewarming the shared Parakeet model cache..."
"${PREWARM_COMMAND}"

if [[ -f "${SCRIPT_DIR}/run/service.pid" ]]; then
  "${SCRIPT_DIR}/scripts/stop.sh" || true
fi

if launchctl print "gui/$(id -u)/${LEGACY_LAUNCHD_LABEL}" >/dev/null 2>&1; then
  launchctl bootout "gui/$(id -u)/${LEGACY_LAUNCHD_LABEL}" || true
fi
if [[ -f "${LEGACY_LAUNCH_AGENT_PATH}" ]]; then
  launchctl bootout "gui/$(id -u)" "${LEGACY_LAUNCH_AGENT_PATH}" >/dev/null 2>&1 || true
  rm -f "${LEGACY_LAUNCH_AGENT_PATH}"
fi

"${SERVICE_COMMAND}" restart

ensure_path_entry() {
  local shell_file="$1"

  if [[ -f "${shell_file}" ]] && grep -Fq "${PATH_MARKER}" "${shell_file}"; then
    return
  fi

  if [[ -s "${shell_file}" ]]; then
    print >>"${shell_file}"
  fi
  print -r -- "${PATH_MARKER}" >>"${shell_file}"
  print -r -- 'if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then' >>"${shell_file}"
  print -r -- '  export PATH="$HOME/.local/bin:$PATH"' >>"${shell_file}"
  print -r -- 'fi' >>"${shell_file}"
}

ensure_path_entry "${HOME}/.zprofile"
ensure_path_entry "${HOME}/.zshrc"
ensure_path_entry "${HOME}/.bash_profile"
ensure_path_entry "${HOME}/.bashrc"

print
print "Host transcription service installed."
print "  Command: ${TRANSCRIBE_COMMAND}"
print "  Transcripts: ${HOST_DATA_DIR}/transcripts"
print "  Model cache: ${HOST_MODEL_CACHE_DIR}"
print "  LaunchAgent: ${LAUNCH_AGENT_PATH}"
print
print "Run: transcribe 'https://www.youtube.com/watch?v=VIDEO_ID'"
