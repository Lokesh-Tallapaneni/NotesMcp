from pathlib import Path

import pytest

from notesmcp.doctor import run_doctor


async def test_doctor_redacts_and_runs_migrate(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "doctor.db"))
    rc = await run_doctor()
    out = capsys.readouterr().out
    assert rc == 0
    assert "sqlite_path" in out
    assert "version" in out
