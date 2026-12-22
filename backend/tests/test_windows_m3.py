"""Exercise Windows orchestration without claiming Windows host evidence."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from scripts import windows_m3 as runner

SHA = "a" * 40


@pytest.mark.parametrize("code,passed", [(0, True), (1, False), (0, False), (1, True)])
def test_wrapper(monkeypatch, tmp_path, code, passed):
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "verify_checkout", lambda expected: None)
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", "ignored")
    calls = []

    def fake(command, **kwargs):
        assert "AUTOTRADER_DATABASE_URL" not in kwargs["env"]
        calls.append(command)
        if "scripts.owner_m3" in command:
            folder = tmp_path / "logs/m3-test"
            folder.mkdir(parents=True)
            (folder / "report.json").write_text(json.dumps(dict(commit=SHA, passed=passed)))
            return SimpleNamespace(returncode=code)
        assert kwargs["check"]
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake)
    assert runner.run(SHA) == int(code != 0 or not passed)
    assert "--require-hashes" in calls[1] and "--only-binary=:all:" in calls[1]
    assert calls[2][-1] == "tests/test_paper_controls.py"
    report = json.loads((tmp_path / "logs/owner-summary.json").read_bytes())
    assert report["paper_controls_exit"] == 0 and report["owner_runner_exit"] == code
    with pytest.raises(ValueError, match="fresh"):
        runner.run(SHA)


def test_revision_guard(monkeypatch):
    replies = iter(["main", SHA, SHA, "", "main", SHA, SHA, " M app/file.py"])
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: next(replies))
    runner.verify_checkout(SHA)
    with pytest.raises(ValueError):
        runner.verify_checkout(SHA)
    with pytest.raises(ValueError):
        runner.verify_checkout("main")
