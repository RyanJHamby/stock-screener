"""Lets a clone run the command as python -m stock_signals."""

import sys

from stock_signals.cli import main

sys.exit(main())
