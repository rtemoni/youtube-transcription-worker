from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

from youtube_transcription_worker.client import (
    ClientError,
    ensure_service_ready,
    request_json,
)
from youtube_transcription_worker.host import LAUNCHD_LABEL, HostPaths

BASE_URL = "http://127.0.0.1:3410"


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _target() -> str:
    return f"{_domain()}/{LAUNCHD_LABEL}"


def _run_launchctl(arguments: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["launchctl", *arguments],
        check=False,
        capture_output=True,
        text=True,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or "launchctl failed"
        raise ClientError(detail)
    return result


def _bootstrap(launch_agent_path: str, *, attempts: int = 20, delay: float = 0.5) -> None:
    last_result: subprocess.CompletedProcess[str] | None = None
    for _ in range(attempts):
        last_result = _run_launchctl(
            ["bootstrap", _domain(), launch_agent_path],
            check=False,
        )
        if last_result.returncode == 0:
            time.sleep(delay)
            if _run_launchctl(["print", _target()], check=False).returncode == 0:
                return
        time.sleep(delay)
    detail = "launchctl bootstrap failed"
    if last_result is not None:
        detail = (last_result.stderr or last_result.stdout).strip() or detail
    raise ClientError(detail)


def start() -> None:
    paths = HostPaths.default()
    if not paths.launch_agent_path.is_file():
        raise ClientError("The host service is not installed. Run install.sh again.")
    if _run_launchctl(["print", _target()], check=False).returncode != 0:
        _bootstrap(str(paths.launch_agent_path))
    _run_launchctl(["kickstart", _target()])
    ensure_service_ready(start_launch_agent=False)
    print("Service is ready at http://127.0.0.1:3410.")


def stop() -> None:
    if _run_launchctl(["print", _target()], check=False).returncode != 0:
        print("Service is not running.")
        return
    _run_launchctl(["bootout", _target()])
    print("Service stopped.")


def restart() -> None:
    _run_launchctl(["bootout", _target()], check=False)
    time.sleep(1)
    start()


def status() -> None:
    if _run_launchctl(["print", _target()], check=False).returncode != 0:
        raise ClientError("The LaunchAgent is not loaded.")
    health = request_json("GET", f"{BASE_URL}/health", timeout=3)
    print(json.dumps(health, indent=2, sort_keys=True))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Manage the host transcription service.")
    parser.add_argument("action", choices=("start", "stop", "restart", "status"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    actions = {"start": start, "stop": stop, "restart": restart, "status": status}
    try:
        actions[args.action]()
    except (ClientError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
