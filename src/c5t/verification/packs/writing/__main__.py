"""Run the writing checks, annex, rendering and build commands."""

import sys

from c5t.verification.packs.writing.cli import check_main, main
from c5t.verification.packs.writing.human.cli import main as human_main

if sys.argv[1:2] == ["human"]:
    sys.exit(human_main(sys.argv[2:]))
if sys.argv[1:2] == ["check"]:
    sys.exit(check_main(sys.argv[2:]))
sys.exit(main())
