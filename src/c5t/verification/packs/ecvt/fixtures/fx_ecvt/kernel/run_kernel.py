"""Stand-in eCVT kernel (practice numbers, no eCVT data): one re-engage run as a trace CSV."""

import argparse
import random
import tomllib
from pathlib import Path

STEP_MS = 1
END_MS = 3000
REQUEST_MS = 1000


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--params", type=Path, required=True)
    a = p.parse_args()
    param = tomllib.loads(a.params.read_text("utf-8"))["param"]
    delay_s = param["clutch_engage_delay"]["value"] + param["controller_extra_delay"]["value"]
    delay_ms = round(1000 * delay_s)
    noise = random.Random(a.seed)
    lines = ["t,drive_cmd,drive_state,speed_rpm"]
    for ms in range(0, END_MS + 1, STEP_MS):
        cmd = "DRIVE" if ms >= REQUEST_MS else "NEUTRAL"
        state = "ENGAGED" if ms >= REQUEST_MS + delay_ms else "OPEN"
        speed = 3000.0 + noise.gauss(0.0, 5.0)
        lines.append(f"{ms / 1000:.3f},{cmd},{state},{speed:.6f}")
    a.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
