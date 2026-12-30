"""The dashboard has no login, so it must only listen on this machine."""

import runpy
import sys
from pathlib import Path

import flask

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard.py"


def test_dashboard_listens_on_loopback_only(monkeypatch):
    calls = []
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kwargs: calls.append(kwargs))
    monkeypatch.setattr(sys, "argv", ["dashboard.py", "--no-browser"])

    runpy.run_path(str(DASHBOARD), run_name="__main__")

    assert [call["host"] for call in calls] == ["127.0.0.1"]
