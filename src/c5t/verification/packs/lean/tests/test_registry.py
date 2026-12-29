"""Tests the claim registry: loading, and that the locks match the bundled proof files."""

import pytest

from c5t.verification.packs.lean import registry
from c5t.verification.packs.lean.result import BadInputError
from c5t.verification.packs.lean.tests.conftest import PROJECT, REGISTRY, edit

CLAIMS = registry.load(REGISTRY)


@pytest.mark.parametrize("claim", list(CLAIMS.values()), ids=lambda c: c.claim_id)
def test_bundled_locks_match_the_proofs(claim):
    src = (PROJECT / claim.file).read_text("utf-8")
    assert registry.statement_hash(claim, src) == claim.lock


def test_registry_covers_the_plan_theorems_and_fixtures():
    fixtures = {c.fixture for c in CLAIMS.values()}
    assert {"FX-RC", "FX-2ND", "FX-MSD", "FX-DCM", "FX-DERIV"} <= fixtures


def test_hash_ignores_proof_layout_and_comments(project):
    claim = CLAIMS["LEAN-2ND-STABLE"]
    path = project / claim.file
    before = registry.statement_hash(claim, path.read_text("utf-8"))
    edit(path, "    (hz :", "    -- a comment\n      (hz   :")
    edit(path, "  by_contra hx", "  -- proof changed\n  by_contra hx")
    assert registry.statement_hash(claim, path.read_text("utf-8")) == before


def test_hash_follows_definitions(project):
    claim = CLAIMS["LEAN-DCM-LINE"]
    path = project / claim.file
    before = registry.statement_hash(claim, path.read_text("utf-8"))
    edit(path, ":= kt * (V - ke * w) / R", ":= kt * (V + ke * w) / R")
    assert registry.statement_hash(claim, path.read_text("utf-8")) != before


def test_missing_or_duplicate_declaration(project):
    claim = CLAIMS["LEAN-2ND-STABLE"]
    path = project / claim.file
    text = path.read_text("utf-8")
    with pytest.raises(BadInputError, match="found 0"):
        registry.statement_hash(claim, text.replace("roots_left_half_plane", "other"))
    doubled = text.replace("end C5t.SecondOrder", "") + text.split("namespace C5t.SecondOrder")[1]
    with pytest.raises(BadInputError, match="found 2"):
        registry.statement_hash(claim, doubled)


def test_theorem_without_assign_is_bad_input():
    claim = CLAIMS["LEAN-2ND-STABLE"]
    src = "namespace C5t.SecondOrder\ntheorem roots_left_half_plane : True\n"
    with pytest.raises(BadInputError, match="no ':='"):
        registry.statement_hash(claim, src)


@pytest.mark.parametrize(
    ("body", "match"),
    [
        ("", "no \\[\\[claim\\]\\]"),
        ("[[claim]]\nid = 'a'\n", "missing or empty"),
        ("[[claim]]\nid='a'\nclaim='c'\nfile='f'\ntheorem='t'\ndefs='x'\n", "defs"),
        ("[[claim]]\nid='a'\nclaim='c'\nfile='f'\ntheorem='t'\n" * 2, "twice"),
        ("not toml [", "cannot read"),
    ],
)
def test_bad_registries(tmp_path, body, match):
    path = tmp_path / "r.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(BadInputError, match=match):
        registry.load(path)


def test_unreadable_registry(tmp_path):
    with pytest.raises(BadInputError, match="cannot read"):
        registry.load(tmp_path / "absent.toml")
