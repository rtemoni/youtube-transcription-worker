from __future__ import annotations

from subprocess import CompletedProcess

import pytest

import youtube_transcription_worker.service as service


def test_bootstrap_retries_launchd_unload_race(monkeypatch: pytest.MonkeyPatch) -> None:
    results = iter(
        [
            CompletedProcess([], 5, stdout="", stderr="Input/output error"),
            CompletedProcess([], 0, stdout="", stderr=""),
            CompletedProcess([], 0, stdout="", stderr=""),
        ]
    )
    calls: list[list[str]] = []

    def fake_launchctl(
        arguments: list[str],
        *,
        check: bool = True,
    ) -> CompletedProcess[str]:
        del check
        calls.append(arguments)
        return next(results)

    monkeypatch.setattr(service, "_run_launchctl", fake_launchctl)
    monkeypatch.setattr(service.time, "sleep", lambda _: None)

    service._bootstrap("/tmp/service.plist", attempts=3)

    assert len(calls) == 3
    assert calls[0][0] == "bootstrap"
    assert calls[-1][0] == "print"


def test_bootstrap_surfaces_last_launchd_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        service,
        "_run_launchctl",
        lambda *args, **kwargs: CompletedProcess(
            [], 5, stdout="", stderr="Input/output error"
        ),
    )
    monkeypatch.setattr(service.time, "sleep", lambda _: None)

    with pytest.raises(service.ClientError, match="Input/output error"):
        service._bootstrap("/tmp/service.plist", attempts=2)
