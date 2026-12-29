"""Source of the work-style regression set (SYNTHETIC, 2026-12-22).

Copied from the F4 memory benchmark (f4-memory-bench/bench/workflow_data.py) with only the
header changed, so this pack's numbers can be compared with the benchmark's. Every item and
question is made up, modeled on a gearbox project (decisions, superseded parameters, dead
ends with error/diff keys, equations, noisy run logs, unanswerable questions, verbatim
repeats). It was written by the same author as the layered design, so it is a design check,
not an outside benchmark. Run ``make_workflow_fixture.py`` to rebuild fixtures/workflow/.
"""

import hashlib
import random

SUBS = ["ratio_control", "clutch", "battery", "sensors", "motor_drive", "thermal"]

# (subsystem, stored text, paraphrased question, second paraphrase or None)
DECISIONS = [
    (
        "ratio_control",
        "Use a PI controller for the CVT ratio"
        " loop; derivative action was dropped because the ratio sensor is too noisy.",
        "Why is there no D term in the transmission ratio controller?",
        "Which controller type did we pick for the ratio loop?",
    ),
    (
        "ratio_control",
        "Maximum percent overshoot of the ratio controller step response is 8 percent.",
        "What peak overshoot limit did we settle on for the ratio loop?",
        "How much overshoot is allowed on a ratio step?",
    ),
    (
        "ratio_control",
        "The ratio loop runs at 1 kHz on the STM32 timer interrupt.",
        "What sample rate does the ratio control loop use?",
        None,
    ),
    (
        "ratio_control",
        "Target damping ratio zeta of the closed ratio loop is 0.7.",
        "Which damping coefficient was chosen for the closed-loop ratio dynamics?",
        "What zeta did we decide for the ratio loop?",
    ),
    (
        "clutch",
        "Engagement speed of the centrifugal clutch is set to 1800 rpm.",
        "At what engine speed should the clutch start to grab?",
        "When does the clutch engage?",
    ),
    (
        "clutch",
        "Clutch shoe material is sintered bronze"
        " instead of organic lining because organic lining glazed in the hill test.",
        "Why did we switch away from organic friction lining on the clutch shoes?",
        None,
    ),
    (
        "clutch",
        "Clutch spring preload is measured with the bench jig, never estimated from the datasheet.",
        "How must the clutch spring preload be obtained?",
        None,
    ),
    (
        "battery",
        "Battery pack is 4S LiFePO4, 20 Ah, chosen over Li-ion for thermal safety.",
        "What cell chemistry did the team pick for the pack and why?",
        "Why not lithium-ion cells?",
    ),
    (
        "battery",
        "Minimum state of charge before a run is 40 percent.",
        "What is the lowest SOC allowed to start a test run?",
        None,
    ),
    (
        "battery",
        "The BMS cuts the motor drive when any cell exceeds 60 degrees Celsius.",
        "At what cell temperature does the battery management system shut off the drive?",
        None,
    ),
    (
        "sensors",
        "Ratio is estimated from primary and secondary"
        " pulley hall sensors, not from the linear potentiometer.",
        "Where does the ratio measurement come from?",
        "Do we use the linear pot to measure ratio?",
    ),
    (
        "sensors",
        "Hall sensor signals are filtered with a 4-sample moving average.",
        "What filter is applied to the pulley speed pickups?",
        None,
    ),
    (
        "sensors",
        "CAN bus runs at 500 kbit/s with 11-bit identifiers.",
        "What bitrate is the vehicle CAN network using?",
        None,
    ),
    (
        "motor_drive",
        "The actuator motor is driven by a DRV8701 H-bridge with current limit at 12 A.",
        "Which gate driver controls the shift actuator and what current limit does it have?",
        None,
    ),
    (
        "motor_drive",
        "PWM frequency of the actuator drive is 20 kHz to stay above audible noise.",
        "Why is the shift motor switching frequency 20 kHz?",
        "What switching frequency does the actuator PWM use?",
    ),
    (
        "motor_drive",
        "Actuator position loop uses the encoder, with a homing routine at power up.",
        "How does the shift actuator find its zero position?",
        None,
    ),
    (
        "thermal",
        "Belt temperature limit is 95 degrees Celsius measured by the IR sensor.",
        "What is the maximum allowed belt temp?",
        None,
    ),
    (
        "thermal",
        "CVT housing gets a 40 mm intake duct after the overheating in the endurance test.",
        "What cooling change did we make to the transmission case after it overheated?",
        None,
    ),
    (
        "thermal",
        "Thermal model uses a lumped two-node network fitted to the endurance data.",
        "What kind of heat model are we using for the CVT?",
        None,
    ),
    (
        "ratio_control",
        "Gain scheduling on vehicle speed was rejected; a single gain set is used.",
        "Did we go with speed-dependent gains for the ratio controller?",
        None,
    ),
]

# params that were superseded: (subsystem, old text, new text, question)
SUPERSEDED = [
    (
        "ratio_control",
        "Proportional gain Kp of the ratio loop is 2.5.",
        "Proportional gain Kp of the ratio loop is 1.6 after the oscillation fix.",
        "What is the current proportional gain of the ratio controller?",
    ),
    (
        "ratio_control",
        "Integral gain Ki of the ratio loop is 0.9.",
        "Integral gain Ki of the ratio loop is 0.6.",
        "What integral gain does the ratio loop use now?",
    ),
    (
        "clutch",
        "Clutch flyweight mass is 85 g per arm.",
        "Clutch flyweight mass is 72 g per arm.",
        "How heavy are the clutch flyweights now?",
    ),
    (
        "battery",
        "Pack fuse rating is 30 A.",
        "Pack fuse rating is 40 A.",
        "Which fuse rating is on the battery pack?",
    ),
    (
        "sensors",
        "Hall sensor sample rate is 2 kHz.",
        "Hall sensor sample rate is 5 kHz.",
        "How fast are the hall sensors sampled?",
    ),
    (
        "motor_drive",
        "Actuator current limit is 8 A.",
        "Actuator current limit is 12 A after the stall test.",
        "What current cap is set on the actuator motor?",
    ),
    (
        "thermal",
        "IR sensor emissivity setting is 0.95.",
        "IR sensor emissivity setting is 0.90 for the rubber belt.",
        "What emissivity is configured on the belt IR sensor?",
    ),
    (
        "clutch",
        "Secondary spring rate is 9 N/mm.",
        "Secondary spring rate is 11 N/mm.",
        "What spring rate does the secondary sheave spring have?",
    ),
]

EQUATIONS = [
    (
        "ratio_control",
        "CVT ratio i = r_secondary / r_primary, the ratio of effective pulley radii.",
        "How is the transmission ratio defined?",
    ),
    (
        "ratio_control",
        "Closed-loop bandwidth estimate omega_b"
        " = omega_n * sqrt(1 - 2 zeta^2 + sqrt(4 zeta^4 - 4 zeta^2 + 2)).",
        "Which formula gives the closed loop bandwidth from natural frequency and damping?",
    ),
    (
        "clutch",
        "Centrifugal force on the flyweight F = m * omega^2 * r.",
        "What expression gives the outward force on a clutch weight?",
    ),
    (
        "clutch",
        "Clutch torque capacity T = mu * F_n * r_eff * n_shoes.",
        "How do we compute how much torque the clutch can transmit?",
    ),
    (
        "battery",
        "Pack energy E = V_nominal * C_Ah, 12.8 V * 20 Ah = 256 Wh.",
        "How much energy does the pack store?",
    ),
    (
        "thermal",
        "Belt heat input Q = (1 - eta) * P_engine.",
        "How is the heat dumped into the belt estimated?",
    ),
    (
        "thermal",
        "Lumped thermal node: C dT/dt = Q - (T - T_amb) / R_th.",
        "What differential equation describes the belt temperature node?",
    ),
    ("motor_drive", "Motor torque T_m = k_t * I.", "How does actuator torque relate to current?"),
    (
        "sensors",
        "Shaft speed n = 60 * f_pulse / pulses_per_rev.",
        "How is shaft rpm computed from the hall pulse frequency?",
    ),
    (
        "ratio_control",
        "Discrete PI: u[k] = u[k-1] + Kp (e[k] - e[k-1]) + Ki Ts e[k].",
        "What is the incremental form of the digital PI law?",
    ),
]

DEAD_TOPICS = [
    ("ratio_control", "raising Kp above 2.5 made the ratio oscillate at 6 Hz"),
    ("ratio_control", "adding a derivative term amplified hall sensor noise"),
    ("ratio_control", "anti-windup by clamping the integrator caused a ratio jump at launch"),
    ("ratio_control", "feedforward from throttle position overshot on tip-in"),
    ("ratio_control", "running the loop at 200 Hz caused aliasing of the belt slip"),
    ("clutch", "lighter 60 g flyweights engaged too late on the hill"),
    ("clutch", "organic lining glazed after three hill runs"),
    ("clutch", "stiffer engagement spring stalled the engine at launch"),
    ("clutch", "greasing the clutch pivots contaminated the shoes"),
    ("clutch", "estimating spring preload from the datasheet was 30 percent off"),
    ("battery", "Li-ion pack exceeded 60 C in the endurance run"),
    ("battery", "balancing at 10 mA could not keep cells together"),
    ("battery", "a 30 A fuse blew during actuator stall"),
    ("battery", "sharing ground with the ignition caused BMS resets"),
    ("battery", "charging at 1C warmed the pack too much in the box"),
    ("sensors", "linear potentiometer wore out after 2 hours of vibration"),
    ("sensors", "unshielded hall cable picked up ignition noise"),
    ("sensors", "8-sample filter added too much delay to the ratio estimate"),
    ("sensors", "CAN at 1 Mbit/s had errors on the long harness"),
    ("sensors", "sampling halls at 2 kHz missed pulses at top speed"),
    ("motor_drive", "PWM at 8 kHz was audible and annoyed the judges"),
    ("motor_drive", "current limit of 8 A stalled the actuator under load"),
    ("motor_drive", "homing against the hard stop bent the lead screw"),
    ("motor_drive", "the L298 driver overheated at 5 A"),
    ("motor_drive", "open-loop step counting lost position after vibration"),
    ("thermal", "the CVT cover without a duct reached 110 C on the belt"),
    ("thermal", "a single-node thermal model missed the cover lag"),
    ("thermal", "emissivity 0.95 read the rubber belt 6 C low"),
    ("thermal", "painting the housing black did not lower belt temperature"),
    ("thermal", "a 25 mm duct moved too little air"),
]

UNANSWERABLE = [
    "What tire pressure did we choose for the endurance race?",
    "Which brake caliper model is on the rear axle?",
    "What is the steering rack ratio?",
    "Who is the supplier for the roll cage tubing?",
    "What gear oil viscosity goes in the gearbox?",
    "What is the wheelbase of the 2027 car?",
    "Which suspension damper settings were chosen for the rock garden?",
    "What is the fuel tank volume?",
    "Did we decide on a regenerative braking strategy?",
    "What is the camber angle of the front wheels?",
    "Which seat belt harness brand do we use?",
    "What is the engine idle speed setpoint?",
    "What weld filler was used on the frame?",
    "How heavy is the complete vehicle with driver?",
    "What is the top speed target for the acceleration event?",
    "Which telemetry radio frequency was licensed?",
    "What is the ground clearance at full droop?",
    "What paint color was approved for the body panels?",
    "What is the battery charger brand?",
    "Which steering wheel quick release did we buy?",
    "What is the torque spec for the wheel nuts?",
    "What spark plug gap is used?",
    "Did we adopt a launch control for the engine?",
    "What anti-roll bar diameter was selected?",
    "Which data logger replaced the old one in 2025?",
    "What is the coolant mixture ratio for the engine?",
    "What gear ratio does the final drive use?",
    "Which bearing part number is on the primary shaft?",
    "What is the axle shaft material?",
    "How many laps did the car complete at the 2025 endurance?",
]


def _h(s, n):
    return hashlib.sha256(s.encode()).hexdigest()[:n]


# build() was split into the helpers below to keep each function small; the order of the
# random calls is unchanged, so the output is byte-for-byte the benchmark's.

VOCAB = [
    "ratio loop",
    "clutch",
    "pack",
    "hall sensors",
    "actuator",
    "belt",
    "CVT housing",
    "PI gains",
    "flyweights",
    "CAN bus",
    "IR sensor",
    "spring",
    "duct",
    "BMS",
    "encoder",
    "PWM",
]
VERBS = ["logged", "tested", "checked", "retuned", "inspected", "re-ran", "measured", "recorded"]


def _item(kind, sub, text, item_id, status="verified", **kw):
    return {"id": item_id, "kind": kind, "sub": sub, "text": text, "status": status, **kw}


def _decisions(items, qs):
    for i, (sub, text, q, q2) in enumerate(DECISIONS):
        adr = f"ADR-{101 + i:04d}"
        items.append(_item("decision", sub, f"{adr}: {text}", adr))
        qs.append({"type": "id", "q": f"What did {adr} decide?", "gold": adr, "scope": sub})
        qs.append({"type": "paraphrase", "q": q, "gold": adr, "scope": sub})
        if q2:
            qs.append({"type": "paraphrase2", "q": q2, "gold": adr, "scope": sub})


def _superseded(items, qs):
    for i, (sub, old, new, q) in enumerate(SUPERSEDED):
        new_id, old_id = f"PARAM-{i:02d}-v2", f"PARAM-{i:02d}-v1"
        items.append(_item("param", sub, new, new_id))
        items.append(_item("param", sub, old, old_id, status="superseded", superseded_by=new_id))
        qs.append({"type": "superseded", "q": q, "gold": new_id, "stale": old_id, "scope": sub})


def _equations(items, qs):
    for i, (sub, text, q) in enumerate(EQUATIONS):
        eq = f"EQ-{i + 1:02d}"
        items.append(_item("equation", sub, f"{eq}: {text}", eq))
        qs.append({"type": "id", "q": f"Show equation {eq}.", "gold": eq, "scope": sub})
        qs.append({"type": "paraphrase", "q": q, "gold": eq, "scope": sub})


def _dead_ends(items, qs):
    for i, (sub, what) in enumerate(DEAD_TOPICS):
        fp, diff = _h("fp" + what, 8), _h("diff" + what, 12)
        text = f"Dead end: {what}. error_fp={fp} diff={diff}"
        items.append(_item("dead_end", sub, text, f"DEAD-{i:02d}", error_fp=fp, diff=diff))
        q = f"Has diff {diff} already failed for error {fp}?"
        qs.append({"type": "exact_key", "q": q, "gold": f"DEAD-{i:02d}", "scope": sub})


def _run_logs(items, rnd):
    # noise: run logs with overlapping vocabulary (unverified notes, L3 only)
    for i in range(300):
        a, b = rnd.sample(VOCAB, 2)
        v = rnd.choice(VERBS)
        val = round(rnd.uniform(0.5, 120), 1)
        sub = rnd.choice(SUBS)
        text = f"Run {1000 + i}: {v} {a} and {b}; reading {val}; no decision taken."
        items.append(_item("run_log", sub, text, f"RUN-{1000 + i}", status="unverified"))


def _order(qs, rnd):
    # repeats: the same intent asked again later in the session
    base = [q for q in qs if q["type"] in ("paraphrase", "exact_key")]
    qs.extend({**q, "type": "repeat_verbatim"} for q in rnd.sample(base, 30))
    rnd.shuffle(qs)
    # move repeats to the end so they come after the first ask
    first = [q for q in qs if not q["type"].startswith("repeat")]
    return first + [q for q in qs if q["type"].startswith("repeat")]


def _move_scopes(qs, rnd):
    # task scope: 70 percent of answerable questions come from a task in the same subsystem
    for q in qs:
        if q["gold"] and rnd.random() > 0.7:
            q["scope"] = rnd.choice([s for s in SUBS if s != q["scope"]])


def build():
    """Return items (list of dicts) and questions (list of dicts), deterministic."""
    rnd = random.Random(42)  # noqa: S311 - deterministic synthetic workflow fixture
    items, qs = [], []
    _decisions(items, qs)
    _superseded(items, qs)
    _equations(items, qs)
    _dead_ends(items, qs)
    _run_logs(items, rnd)
    for q in UNANSWERABLE:
        qs.append({"type": "unanswerable", "q": q, "gold": None, "scope": rnd.choice(SUBS)})
    qs = _order(qs, rnd)
    _move_scopes(qs, rnd)
    return items, qs


# deterministic glossary used by the layered prototype (synonym groups, English)
GLOSSARY = [
    ["overshoot", "peak overshoot", "percent overshoot"],
    ["damping ratio", "zeta", "damping coefficient"],
    ["state of charge", "soc"],
    ["kp", "proportional gain"],
    ["ki", "integral gain"],
    ["d term", "derivative"],
    ["ratio loop", "ratio controller", "transmission ratio controller", "ratio control loop"],
    ["rpm", "engine speed", "shaft speed"],
    ["sample rate", "sampling rate", "loop rate"],
    ["bms", "battery management system"],
    ["actuator", "shift actuator", "shift motor"],
    ["pwm frequency", "switching frequency"],
    ["hall sensors", "pulley speed pickups", "hall sensor"],
    ["temperature", "temp"],
    ["cvt housing", "transmission case", "cvt cover"],
    ["lithium-ion", "li-ion"],
    ["linear potentiometer", "linear pot"],
]
