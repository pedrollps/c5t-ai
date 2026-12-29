"""Lets ``python -m c5t.verification.packs.lean`` run the check command line."""

from .cli import check_main

raise SystemExit(check_main())
