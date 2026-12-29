"""Lets `python -m c5t.execution.offload` run the c5t-offload command."""

import sys

from c5t.execution.offload.cli import main

sys.exit(main())
