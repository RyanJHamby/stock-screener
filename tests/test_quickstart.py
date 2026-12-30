"""quickstart.py runs its steps in order and handles a failed step."""

import sys

import pytest

import quickstart


@pytest.fixture
def steps(monkeypatch, tmp_path):
    """Record the commands instead of running them; `failing` names the ones that fail."""

    class Steps(list):
        failing = ()

    recorded = Steps()

    def fake_run(*command):
        line = " ".join(str(part) for part in command[1:])
        recorded.append(line)
        return int(any(name in line for name in recorded.failing))

    monkeypatch.setattr(quickstart, "run", fake_run)
    monkeypatch.setattr(quickstart, "VENV", tmp_path / "venv")
    monkeypatch.setattr(sys, "argv", ["quickstart.py"])
    return recorded


def test_runs_every_step_in_order(steps):
    assert quickstart.main() == 0
    assert [line.split()[0] for line in steps] == ["-m", "-m", "run_optimized_scan.py", "dashboard.py"]
    assert steps[2] == "run_optimized_scan.py --test-mode"


def test_reuses_an_existing_environment(steps):
    python = quickstart.venv_python()
    python.parent.mkdir(parents=True)
    python.touch()

    quickstart.main()

    assert not any(line.startswith("-m venv") for line in steps)


def test_stops_when_the_install_fails(steps):
    steps.failing = ("pip install",)

    assert quickstart.main() == 1
    assert not any("run_optimized_scan" in line for line in steps)


def test_failed_scan_still_opens_the_dashboard(steps):
    steps.failing = ("run_optimized_scan",)

    assert quickstart.main() == 0
    assert steps[-1] == "dashboard.py"


def test_no_dashboard_reports_a_failed_scan(steps, monkeypatch):
    steps.failing = ("run_optimized_scan",)
    monkeypatch.setattr(sys, "argv", ["quickstart.py", "--no-dashboard"])

    assert quickstart.main() == 1
    assert "dashboard.py" not in steps
