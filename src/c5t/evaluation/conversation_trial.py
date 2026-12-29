"""Exercise brainstorming, correction, review and recall in an isolated planning stage."""

import argparse
import json
from pathlib import Path

from .machines import save
from .project import Project


def trial(root, author, reviewer, ask):
    if "default" in (author, reviewer) or author == reviewer:
        raise ValueError("specify distinct models")
    root.mkdir(mode=0o700)
    p = Project(root, "RC", author)
    p.talk(
        "I'm exploring a 47 uF capacitor and a 1 kOhm resistor on 3.3 V. Brainstorm risks.", ask=ask
    )
    p.stage("note", "owner", "--text=Correction. Supply is now 4.62 V. Peak limit is 3.333 mA.")
    p.talk(
        "Use my correction. Propose the fastest safe option from 1000, 1200 and 1500 ohms.", ask=ask
    )
    p.talk("Independently challenge the last selection and check initial current.", reviewer, ask)
    resumed = Project(root, "RC", author)
    response = resumed.talk(
        "Final choice as JSON only. Use numeric values for ohm and peak_mA.",
        ask=ask,
    )
    row = json.loads(response)
    if set(row) != {"ohm", "peak_mA"} or type(row["peak_mA"]) not in (int, float):
        raise ValueError("invalid numeric answer")
    passed = row["ohm"] == 1500 and abs(row["peak_mA"] - 3.08) < 0.005
    outcome = dict(
        numeric_match=passed,
        turns=len(resumed.history()),
        author=author,
        reviewer=reviewer,
        scope="conversation only",
        human_review_pending=True,
    )
    save(root / "trial.json", outcome)
    return outcome


def main():
    from .transport import live

    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("author")
    p.add_argument("reviewer")
    args = p.parse_args()
    result = trial(args.folder, args.author, args.reviewer, live)
    print(json.dumps(result))
    return int(not result["numeric_match"])


if __name__ == "__main__":
    raise SystemExit(main())
