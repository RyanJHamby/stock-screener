#!/usr/bin/env python3
"""Set up the screener, run a small scan and open the dashboard.

Usage:
    python3 quickstart.py                  # set up, scan 100 stocks, open the dashboard
    python3 quickstart.py --no-dashboard   # stop after the scan

Safe to run again: it reuses the virtual environment in venv/.
"""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / "venv"
MIN_PYTHON = (3, 12)


def venv_python() -> Path:
    """Return the path of the virtual environment's Python."""
    if sys.platform == "win32":
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"


def run(*command) -> int:
    """Run a command from the repository root and return its exit code."""
    return subprocess.run([str(part) for part in command], cwd=ROOT).returncode


def main() -> int:
    """Run each step in turn and return the exit code."""
    parser = argparse.ArgumentParser(description="Set up, run a small scan, open the dashboard")
    parser.add_argument("--no-dashboard", action="store_true", help="Stop after the scan")
    args = parser.parse_args()

    if sys.version_info < MIN_PYTHON:
        print(f"Python 3.12 or newer is needed; this is {sys.version.split()[0]}.")
        return 1

    python = venv_python()
    if not python.exists():
        print("Creating a virtual environment in venv/ ...", flush=True)
        if run(sys.executable, "-m", "venv", VENV):
            return 1

    print("Installing dependencies ...", flush=True)
    if run(python, "-m", "pip", "install", "--quiet", "-r", "requirements.txt"):
        return 1

    print("Scanning 100 stocks ...", flush=True)
    scan_failed = run(python, "run_optimized_scan.py", "--test-mode") != 0
    if scan_failed:
        print("\nThe scan failed; the error is above. It needs access to Yahoo Finance and Nasdaq.")
    else:
        print("\nReport: data/daily_scans/latest_optimized_scan.txt")

    if args.no_dashboard:
        return int(scan_failed)

    if scan_failed:
        print("Opening the dashboard with the reports saved in this repository.")
    print("Press Ctrl+C to stop the dashboard.", flush=True)
    try:
        return run(python, "dashboard.py")
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
