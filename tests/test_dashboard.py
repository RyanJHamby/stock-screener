"""The dashboard has no login, so it must stay on this machine and in the scan folder."""

import runpy
import sys
from pathlib import Path

import flask
import pytest

import dashboard

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard.py"


def test_dashboard_listens_on_loopback_only(monkeypatch):
    calls = []
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kwargs: calls.append(kwargs))
    monkeypatch.setattr(sys, "argv", ["dashboard.py", "--no-browser"])

    runpy.run_path(str(DASHBOARD), run_name="__main__")

    assert [call["host"] for call in calls] == ["127.0.0.1"]


@pytest.fixture
def scan_dir(monkeypatch, tmp_path):
    folder = tmp_path / "daily_scans"
    folder.mkdir()
    (folder / "optimized_scan_1.txt").write_text("Scan Date: 2026-12-29\n")
    (tmp_path / "secret.txt").write_text("Scan Date: private\n")
    monkeypatch.setattr(dashboard, "SCAN_DIR", folder)
    return folder


def get_scan(path):
    return dashboard.app.test_client().get("/api/scan", query_string={"path": str(path)}).json


def test_opens_a_scan_in_the_scan_folder(scan_dir):
    assert get_scan(scan_dir / "optimized_scan_1.txt")["scan_date"] == "2026-12-29"


def test_refuses_files_outside_the_scan_folder(scan_dir):
    (scan_dir / "link.txt").symlink_to(scan_dir.parent / "secret.txt")

    for path in [
        scan_dir.parent / "secret.txt",
        scan_dir / ".." / "secret.txt",
        scan_dir / "link.txt",
        scan_dir,
    ]:
        assert get_scan(path) == {"error": "File not found"}
