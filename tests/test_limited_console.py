"""Output on consoles that can't show every symbol."""

import json
import os
import subprocess
import sys

from tests.test_stock_signals import scan  # noqa: F401 (a fixture)


def test_symbols_do_not_stop_a_limited_console(scan, tmp_path):  # noqa: F811
    scan["buys"][0]["reasons"] = ["\U0001f7e2 Strong"]
    path = tmp_path / "scan.json"
    path.write_text(json.dumps(scan))

    done = subprocess.run(
        [sys.executable, "-m", "stock_signals", "today", "--scan", str(path)],
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        capture_output=True,
    )

    assert done.returncode == 0, done.stderr
    assert b"? Strong" in done.stdout
