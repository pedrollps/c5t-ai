"""Drive the verification, decision and memory machines through files and JSON commands."""

import json
import subprocess
import sys
from time import monotonic


def save(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, allow_nan=False)
    return path


class Machines:
    def __init__(self, root, model, deadline):
        self.root = root
        self.model = model
        self.deadline = deadline

    def remaining(self):
        left = self.deadline - monotonic()
        if left <= 0:
            raise TimeoutError("arm deadline exceeded")
        return left

    def call(self, module, *args):
        proc = subprocess.run(  # noqa: S603 - controlled modules and arguments
            [sys.executable, "-m", "c5t." + module, *map(str, args)],
            text=True,
            capture_output=True,
            timeout=self.remaining(),
            check=False,
        )
        if proc.returncode:
            raise RuntimeError(
                f"{module} exit {proc.returncode}: {(proc.stderr or proc.stdout)[-400:]}"
            )
        return json.loads(proc.stdout)

    def check(self, stage, case, row):
        p = dict(R=row["ohm"], C=case.capacitance_uF * 1e-6, V=case.supply_V)
        request = dict(
            path="python",
            model="rc",
            params=p,
            output="v_c",
            solver=dict(t_end=case.deadline_s),
            reference=dict(name="rc_step_charge", abs_tol=1e-6),
        )
        src = save(self.root / (stage + "-request.json"), request)
        result = self.call("verification.packs.model.cli", "model.reference", "--input", src)
        save(self.root / (stage + "-check.json"), result)
        if result["status"] != "PASS":
            raise RuntimeError("solver failed its independent reference check")
        metrics = case.metrics(row["ohm"])
        return dict(
            solver_against_reference=result["status"],
            current_within_limit=metrics["peak_mA"] <= case.limit_mA,
            deadline_met=metrics["worst_s"] <= case.deadline_s,
            tau_consistent=abs(row["tau_s"] / metrics["tau_s"] - 1) <= 0.01,
        )

    def review(self, draft, review):
        seats = [dict(name="operator", role="chair")]
        seats.extend(dict(name=k, role="model", model=self.model) for k in ("designer", "reviewer"))
        args = ("decisions.meeting", "--root", self.root / "meeting")
        self.call(
            *args,
            "open",
            "--id",
            "RC1",
            "--question",
            "Which resistor meets both limits?",
            "--seats",
            save(self.root / "seats.json", seats),
        )
        option = dict(
            id="O1",
            title=f"{draft['ohm']} ohm",
            why=draft["reason"],
            cost=draft["risk"],
            number_origin="designer estimate",
            evidence=[dict(kind="source", ref="design.json")],
        )
        posts = [
            dict(kind="PROPOSE", seat="designer", round=1, option=option),
            dict(kind="CHALLENGE", seat="reviewer", round=1, target="O1", body=review["challenge"]),
        ]
        result = self.call(*args, "post", "RC1", save(self.root / "posts.json", posts))
        save(self.root / "review-state.json", result)
        return result["posted"][-1]

    def respond(self, challenge, reply):
        post = dict(kind="REBUTTAL", seat="designer", round=1, reply_to=challenge, body=reply)
        state = self.call(
            "decisions.meeting",
            "--root",
            self.root / "meeting",
            "post",
            "RC1",
            save(self.root / "response.json", post),
        )
        save(self.root / "meeting-state.json", state)

    def recall(self, note):
        config = self.root / "memory.toml"
        config.write_text(
            '[memory]\ndb = "memory.db"\nreceipts = "memory.jsonl"\n', encoding="utf-8"
        )
        args = ("memory.store", "--config", config)
        item = dict(
            id="NOTE-01", kind="note", text=note, scope="rc", source="note", status="unverified"
        )
        self.call(*args, "add", "--items", save(self.root / "notes.json", dict(items=[item])))
        found = self.call(*args, "lookup", "NOTE-01")
        save(self.root / "recall.json", found)
        if not self.call(*args, "verify")["ok"] or not found["found"]:
            raise RuntimeError("memory retrieval or receipt verification failed")
        return found["hits"][0]["text"]
