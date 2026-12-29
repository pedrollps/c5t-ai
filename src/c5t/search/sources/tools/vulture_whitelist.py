"""Names vulture reports that are used, but not in a way it can see.

Run as: vulture src vulture_whitelist.py
(The bare `_.name` lines are vulture's whitelist convention; they never run.)
"""

# pyalex reads these settings from its config object at request time.
_.openalex_url
_.max_retries
_.email

# Dataclass fields: written to candidates.toml / the result JSON through asdict().
_.venue
_.pdf_url
_.unit
