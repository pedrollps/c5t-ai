"""Stand-in for a headless coding CLI or helper. Never calls a model.

argv: --model NAME PROMPT. Prints 'worker NAME: PROMPT'. A prompt containing FAIL exits 3,
SLEEP sleeps 5 s, ENV prints the FAKE_EXTRA variable, DOWN:<model> exits 4 for that model.
"""

import os
import sys
import time

model, prompt = sys.argv[2], sys.argv[3]
if "FAIL" in prompt:
    print("partial output")
    print("something broke", file=sys.stderr)
    sys.exit(3)
if f"DOWN:{model}" in prompt:
    print(f"{model} is down", file=sys.stderr)
    sys.exit(4)
if "SLEEP" in prompt:
    time.sleep(5)
if "ENV" in prompt:
    print(os.environ.get("FAKE_EXTRA", "unset"))
    sys.exit(0)
print(f"worker {model}: {prompt}")
