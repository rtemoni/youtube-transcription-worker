from __future__ import annotations

import subprocess
from pathlib import Path


def test_start_script_rejects_multiple_urls() -> None:
    project_root = Path(__file__).resolve().parents[1]

    result = subprocess.run(
        [project_root / "scripts" / "start.sh", "first", "second"],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )

    assert result.returncode == 2
    assert "Usage: ./scripts/start.sh [youtube-url]" in result.stderr


def test_transcribe_command_requires_exactly_one_url() -> None:
    project_root = Path(__file__).resolve().parents[1]

    result = subprocess.run(
        [project_root / "scripts" / "transcribe.sh"],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )

    assert result.returncode == 2
    assert "Usage: transcribe <youtube-url>" in result.stderr


def test_installer_rejects_arguments() -> None:
    project_root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [project_root / "install.sh", "unexpected"],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )

    assert result.returncode == 2
    assert "Usage: ./install.sh" in result.stderr


def test_uninstaller_rejects_arguments() -> None:
    project_root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [project_root / "uninstall.sh", "unexpected"],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )

    assert result.returncode == 2
    assert "Usage: ./uninstall.sh" in result.stderr
