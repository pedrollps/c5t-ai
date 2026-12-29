"""Writes the worker's writing guide from the lexicon and profile the check uses, so they agree."""

from __future__ import annotations

from pathlib import Path

from c5t.verification.packs.writing.human.profile import Profile
from c5t.verification.packs.writing.human.vale_rules import lexicon

INTRO = Path(__file__).with_name("guide-intro.md")
FICTION = """
## Fiction (chronicle prose)

- No lists, bold or headings inside a section; it is prose.
- At most {quotes} quoted line per section, and no dialogue exchanges.
- Don't introduce a character as a run of "He was ... He had ..." sentences; show them acting.
"""


def render(p: Profile) -> str:
    parts = [INTRO.read_text("utf-8")]
    if p.genre == "fiction":
        parts.append(FICTION.format(quotes=p.fiction.get("quotes_per_section", 1)))
    parts.append("\n## Words and patterns that fail the check\n")
    for name, g in sorted(lexicon()["groups"].items()):
        if g.get("raw_regex"):
            parts.append(f"- {name}: {g['guide']}")
        else:
            parts.append(
                f"- {name}: {', '.join(g['tokens'])}. "
                f"{g['message'].replace(chr(39) + '%s' + chr(39), 'Each')}"
            )
    parts.append("\n## Limits per 1,000 words for this genre\n")
    parts += [f"- {rule}: at most {limit}" for rule, limit in sorted(p.limits.items())]
    state = p.calibration.get(
        "about", "not yet measured from the owner's prose (defaults from their skill)"
    )
    parts.append(f"\nThese limits were {state}.\n")
    return "\n".join(parts)
