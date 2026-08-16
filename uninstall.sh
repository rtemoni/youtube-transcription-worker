#!/bin/zsh
set -euo pipefail

LAUNCHD_LABELS=(
  "io.github.rtemoni.youtube-transcription-worker"
  "com.clawagent.youtube-transcription-worker"
)

if (( $# != 0 )); then
  print -u2 "Usage: ./uninstall.sh"
  exit 2
fi

DOMAIN="gui/$(id -u)"
for label in "${LAUNCHD_LABELS[@]}"; do
  launch_agent_path="${HOME}/Library/LaunchAgents/${label}.plist"
  launchctl bootout "${DOMAIN}/${label}" >/dev/null 2>&1 || true
  if [[ -f "${launch_agent_path}" ]]; then
    launchctl bootout "${DOMAIN}" "${launch_agent_path}" >/dev/null 2>&1 || true
    rm -f "${launch_agent_path}"
  fi
done

if command -v uv >/dev/null 2>&1; then
  uv tool uninstall youtube-transcription-worker >/dev/null 2>&1 || true
fi

print "YouTube transcription worker uninstalled."
print "Preserved data: ${YTW_DATA_DIR:-${HOME}/Library/Application Support/YouTubeTranscriptionWorker}"
print "Preserved model cache: ${YTW_MODEL_CACHE_DIR:-${HF_HUB_CACHE:-${HOME}/Library/Caches/huggingface/hub}}"
print "Preserved logs: ${YTW_LOG_DIR:-${HOME}/Library/Logs/YouTubeTranscriptionWorker}"
