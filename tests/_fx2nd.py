"""FX-2ND test decision: PI gains for G(s) = 1/(s + 3) by coefficient matching.

Closed loop s^2 + (3 + Kp) s + Ki = s^2 + 2 zeta wn s + wn^2 with wn = 7.07 rad/s and
zeta = 0.707 gives Kp = 7, Ki = 50 (option A).
"""

from __future__ import annotations

import sqlite3

from c5t.verification.loop import db

DECISION_ID = "FX-2ND"
OPTION_A = "FX-2ND:A"
OPTION_B = "FX-2ND:B"


def seed(conn: sqlite3.Connection) -> str:
    now = db.utc_now()
    conn.execute(
        "INSERT INTO decisions (decision_id, project, title, question, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            DECISION_ID,
            "c5t-fixtures",
            "PI gains for the FX-2ND plant",
            "Which PI gains put the closed-loop poles of 1/(s+3) at wn=7.07 rad/s, zeta=0.707?",
            now,
            now,
        ),
    )
    for option_id, label, summary, rank in (
        (OPTION_A, "A", "Kp = 7, Ki = 50 from coefficient matching", 1),
        (OPTION_B, "B", "Ziegler-Nichols ultimate-gain tuning", 2),
    ):
        conn.execute(
            "INSERT INTO options (option_id, decision_id, label, summary, rank, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (option_id, DECISION_ID, label, summary, rank, now),
        )
    conn.execute(
        "INSERT INTO assumptions (assumption_id, decision_id, name, value, unit, source,"
        " confidence, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "FX-2ND:plant_pole",
            DECISION_ID,
            "plant_pole",
            "3",
            "1/s",
            "FX-2ND spec",
            "CITED",
            now,
            now,
        ),
    )
    return DECISION_ID
