"""Walk a human or chat operator through an unscored assisted trial."""

import json

from .machines import save
from .session import run_arm


def manual(tools, stage, text):
    print(stage, text, sep="\n", flush=True)
    (tools.root / (stage + ".txt")).write_text(text, encoding="utf-8")
    return input(), {}


def demo(root):
    root = root.resolve()
    r = run_arm(root, "assisted", 0, "manual", 4500, manual)
    info = dict(kind="manual", scored=False, status=r["status"], error=r.get("error"))
    save(root / "demo.json", info)
    print(json.dumps(info))
    return int(r["status"] != "complete")
