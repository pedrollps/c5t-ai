"""c5t search pack.

Finds candidate sources (papers) through ready-made libraries and writes them to
candidates.toml. It dedupes against the locked sources.toml and never gives a verdict:
a candidate is only a lead until a person locks it as a source.
"""

__version__ = "0.2.0a1"
