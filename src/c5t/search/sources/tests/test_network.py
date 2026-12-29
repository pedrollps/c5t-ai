"""Live smoke tests. Skipped unless pytest is run with --run-network (needs internet)."""

import pytest

from c5t.search.sources.adapters import ADAPTERS, library_installed

pytestmark = pytest.mark.network


@pytest.mark.parametrize("name", sorted(ADAPTERS))
def test_live_source_returns_mapped_candidates(name):
    if not library_installed(name):
        pytest.skip(f"{ADAPTERS[name].LIBRARY} not installed")
    cands = ADAPTERS[name].search("simple pendulum period", 3)
    assert cands, f"{name} returned nothing"
    assert all(c.title and c.found_by == [name] for c in cands)
