"""Schedule serial paired trials and seal results for masked review."""

import hashlib
import json
import secrets
from dataclasses import asdict

from .case import WEIGHTS, cases, grade
from .machines import save
from .rehearsal import scripted
from .session import run_arm
from .transport import live


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _usage(row, calls):
    ids = [c["session_id"] for c in calls]
    reports = {c["model"]["reported"] for c in calls}
    row["reported"] = next(iter(reports)) if len(reports) == 1 else None
    for k in ("input_tokens", "output_tokens"):
        values = [(c["usage"] or {}).get(k) for c in calls]
        row[k] = sum(values) if None not in values else None
    return len(ids) == 5 and all(ids) and len(set(ids)) == 5


def _score(root, index, result, budget, rehearse):
    row = {k: result[k] for k in ("arm", "elapsed", "status")}
    row["case"] = index
    if row["status"] != "complete":
        return row
    if not rehearse and not _usage(row, result["calls"]):
        return dict(row, status="invalid_sessions")
    s = grade(index, result["answers"], row["elapsed"], budget)
    if rehearse:
        return dict(row, checks_ok=s["feasible"] and s["rmse_V"] < 1e-8)
    token = secrets.token_hex(10)
    save(
        root / "review" / (token + ".json"),
        dict(answers=result["answers"], briefs=list(map(asdict, cases(index)))),
    )
    return dict(row, **s, key=token)


def hashes(root):
    return {
        str(p.relative_to(root)): digest(p)
        for p in sorted(root.rglob("*"))
        if p.is_file() and p != root / "manifest.json"
    }


def campaign(root, model, count, budget, rehearse=False):
    root = root.resolve()
    root.mkdir(mode=0o700)
    (root / "review").mkdir()
    arms = ["plain", "assisted"]
    schedule = [(i, a) for i in range(count) for a in (arms if i % 2 == 0 else arms[::-1])]
    protocol = dict(
        kind="rehearsal" if rehearse else "live",
        model=model,
        seconds=budget,
        schedule=schedule,
        weights=WEIGHTS,
    )
    save(root / "protocol.json", protocol)
    rows = []
    for index, arm in schedule:
        result = run_arm(
            root / f"{index:03}-{arm}", arm, index, model, budget, scripted if rehearse else live
        )
        row = _score(root, index, result, budget, rehearse)
        rows.append(row)
        if row["status"] != "complete" or not row.get("checks_ok", True):
            break
    else:
        save(root / "report.json", dict(rows=rows, protocol=protocol, completed=True, unstarted=[]))
        return True, digest(save(root / "manifest.json", hashes(root)))
    save(
        root / "report.json",
        dict(rows=rows, protocol=protocol, completed=False, unstarted=schedule[len(rows) :]),
    )
    return False, digest(save(root / "manifest.json", hashes(root)))


def finalize(root, checksum, ratings):
    manifest = root / "manifest.json"
    if digest(manifest) != checksum or hashes(root) != json.loads(manifest.read_bytes()):
        raise ValueError("changed evidence")
    data = json.loads((root / "report.json").read_bytes())
    if data["protocol"]["kind"] != "live" or not data["completed"]:
        raise ValueError("requires a completed live campaign")
    rows = data["rows"]
    apply_ratings(rows, ratings)
    return summarize(data, rows)


def apply_ratings(rows, ratings):
    if set(ratings) != {row["key"] for row in rows}:
        raise ValueError("incorrect review keys")
    for row in rows:
        score = ratings[row["key"]]
        if type(score) is not int or not 0 <= score <= 5:
            raise ValueError("invalid rating")
        row.update(communication=score, total=row["automatic"] + score)


def summarize(data, rows):
    models = {row["reported"] for row in rows}
    data["same_model_confirmed"] = len(models) == 1 and all(models)
    for arm in ("plain", "assisted"):
        scores = [r["total"] for r in rows if r["arm"] == arm]
        data[arm] = dict(mean=sum(scores) / len(scores), worst=min(scores))
    return data
