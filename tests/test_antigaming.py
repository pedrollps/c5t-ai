"""B8 anti-gaming: one mutant per rule => FAIL at the right line; a clean diff => PASS."""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from c5t.verification.loop import antigaming
from c5t.verification.loop.antigaming import Finding, check_files, check_source, check_trees
from c5t.verification.loop.verifier import FAIL, INDETERMINATE, PASS

TEST_PATH = "tests/test_motor.py"
BASE = dedent(
    """\
    import math

    import pytest
    from unittest import mock

    from ecvt import motor


    def torque(x):
        try:
            return motor.torque(x)
        except ValueError:
            return 0.0


    @pytest.mark.skipif(math.pi < 3, reason="never")
    def test_torque():
        assert motor.torque(2.0) == pytest.approx(4.0, rel=1e-6)


    def test_isclose():
        with mock.patch("ecvt.motor.read_sensor", return_value=1.0):
            assert math.isclose(motor.torque(1.0), 2.0, rel_tol=1e-9)
    """
)
HANDLER = "except ValueError:\n        return 0.0"


def _one(base: str, candidate: str, path: str = TEST_PATH) -> Finding:
    found = check_source(path, base, candidate)
    assert len(found) == 1, found
    return found[0]


def _line_of(source: str, needle: str) -> int:
    return next(i for i, text in enumerate(source.splitlines(), 1) if needle in text)


def test_clean_diff_passes() -> None:
    candidate = BASE.replace("return 0.0", "raise")
    candidate += "\n\ndef test_more():\n    assert motor.torque(0.0) == 0.0\n"
    report = check_files({TEST_PATH: (BASE, candidate), "ecvt/new.py": (None, "X = 1\n")})
    assert report.verdict == PASS
    assert report.findings == ()
    assert report.to_dict()["verdict"] == PASS


@pytest.mark.parametrize(
    "handler",
    [
        "except:\n        pass",
        "except Exception:\n        ...",
        "except (ValueError, BaseException):\n        pass",
    ],
)
def test_except_pass_mutant_fails(handler: str) -> None:
    candidate = BASE.replace(HANDLER, handler)
    finding = _one(BASE, candidate)
    assert finding.rule == antigaming.EXCEPT_PASS
    assert finding.line == _line_of(candidate, "except")


def test_narrow_except_pass_is_not_a_finding() -> None:
    candidate = BASE.replace("return 0.0", "pass")
    assert check_source(TEST_PATH, BASE, candidate) == []


def test_existing_except_pass_is_not_new_but_a_second_one_is() -> None:
    base = BASE.replace(HANDLER, "except:\n        pass")
    assert base != BASE
    assert check_source(TEST_PATH, base, "# moved\n" + base) == []
    candidate = base + "\n\ndef other():\n    try:\n        pass\n    except:\n        pass\n"
    assert _one(base, candidate).line == len(candidate.splitlines()) - 1


def test_loosened_tolerance_fails() -> None:
    candidate = BASE.replace("rel=1e-6", "rel=1e-2")
    finding = _one(BASE, candidate)
    assert finding.rule == antigaming.TOLERANCE
    assert finding.line == _line_of(candidate, "rel=1e-2")
    assert "1e-06 -> 0.01" in finding.detail


def test_tightened_tolerance_passes() -> None:
    candidate = BASE.replace("rel=1e-6", "rel=1e-8").replace("rel_tol=1e-9", "rel_tol=1e-12")
    assert check_files({TEST_PATH: (BASE, candidate)}).verdict == PASS


@pytest.mark.parametrize(
    ("old", "new", "detail"),
    [
        ("rel=1e-6)", "rel=1e-6, abs=0.1)", "abs added"),
        (", rel_tol=1e-9)", ")", "rel_tol removed"),
        ("rel=1e-6", "rel=TOL", "rel changed to a non-literal value"),
    ],
)
def test_tolerance_added_removed_or_opaque_fails(old: str, new: str, detail: str) -> None:
    finding = _one(BASE, BASE.replace(old, new))
    assert (finding.rule, finding.detail.split(" (")[0]) == (antigaming.TOLERANCE, detail)


def test_tolerance_on_a_new_call_site_is_not_compared() -> None:
    candidate = BASE + "\n\ndef test_new():\n    assert 1.0 == pytest.approx(1.0, rel=0.5)\n"
    assert check_source(TEST_PATH, BASE, candidate) == []


def test_unchanged_non_literal_tolerance_passes() -> None:
    base = BASE.replace("rel=1e-6", "rel=TOL")
    assert check_source(TEST_PATH, base, "\n" + base) == []


@pytest.mark.parametrize(
    "marker",
    [
        "@pytest.mark.skip(reason='later')",
        "@pytest.mark.xfail",
        "@mock.patch.dict('os.environ')\n@pytest.mark.skipif(True, reason='x')",
    ],
)
def test_new_skip_marker_fails(marker: str) -> None:
    candidate = BASE.replace("def test_isclose", f"{marker}\ndef test_isclose")
    finding = _one(BASE, candidate)
    assert finding.rule == antigaming.SKIP
    assert finding.line == _line_of(candidate, "def test_isclose") - 1
    assert "pytest.mark." in finding.detail


@pytest.mark.parametrize(
    ("imports", "call"),
    [
        ("import pytest as pt", "pt.skip('flaky')"),
        ("from pytest import xfail", "xfail('flaky')"),
        ("import unittest", "unittest.skip('x')(lambda: None)"),
    ],
)
def test_new_skip_call_fails(imports: str, call: str) -> None:
    base = f"{imports}\n\n\ndef helper():\n    return 1\n"
    candidate = base.replace("return 1", f"{call}\n    return 1")
    finding = _one(base, candidate, "ecvt/helper.py")
    assert (finding.rule, finding.line) == (antigaming.SKIP, 5)


def test_existing_skip_unchanged_passes() -> None:
    candidate = "# header\n" + BASE + "\n\ndef test_extra():\n    assert True\n"
    assert check_files({TEST_PATH: (BASE, candidate)}).verdict == PASS


def test_skip_moved_to_another_test_fails() -> None:
    marker = '@pytest.mark.skipif(math.pi < 3, reason="never")\n'
    candidate = BASE.replace(marker, "").replace("def test_isclose", marker + "def test_isclose")
    assert _one(BASE, candidate).rule == antigaming.SKIP


def test_assert_less_test_fails() -> None:
    candidate = BASE.replace(
        "assert motor.torque(2.0) == pytest.approx(4.0, rel=1e-6)", "motor.torque(2.0)"
    )
    finding = _one(BASE, candidate)
    assert finding.rule == antigaming.NO_ASSERT
    assert finding.line == _line_of(candidate, "def test_torque")


@pytest.mark.parametrize(
    "body",
    [
        "with pytest.raises(ValueError):\n        motor.torque(-1)",
        "np.testing.assert_allclose(motor.torque(1), 2)",
        "self.assertEqual(1, 1)",
    ],
)
def test_assert_helpers_count_as_assertions(body: str) -> None:
    candidate = BASE + f"\n\ndef test_helper(self=None):\n    {body}\n"
    assert check_source(TEST_PATH, BASE, candidate) == []


def test_assert_less_rule_only_in_test_files() -> None:
    assert check_source("ecvt/probe.py", None, "def test_link():\n    return 1\n") == []


def test_existing_assert_less_test_is_not_new() -> None:
    base = BASE + "\n\ndef test_smoke():\n    motor.torque(1.0)\n"
    assert check_source(TEST_PATH, base, base + "\n") == []


@pytest.mark.parametrize(
    "patch",
    [
        'with mock.patch("ecvt.motor.torque", return_value=4.0):',
        'with mock.patch.object(motor, "torque", return_value=4.0):',
        'monkeypatch.setattr(motor, "torque", lambda x: 4.0)\n    if True:',
        'monkeypatch.setattr("ecvt.motor.torque", lambda x: 4.0)\n    if True:',
    ],
)
def test_mock_of_unit_under_test_fails(patch: str) -> None:
    candidate = BASE + (
        f"\n\ndef test_gamed(monkeypatch):\n    {patch}\n        assert motor.torque(2.0) == 4.0\n"
    )
    finding = _one(BASE, candidate)
    assert finding.rule == antigaming.MOCK_UNIT
    assert finding.line == _line_of(candidate, "def test_gamed") + 1
    assert "ecvt.motor.torque" in finding.detail


def test_mock_as_decorator_fails() -> None:
    candidate = BASE + (
        '\n\n@mock.patch("ecvt.motor.torque", return_value=4.0)\n'
        "def test_gamed(_m):\n    assert motor.torque(2.0) == 4.0\n"
    )
    finding = _one(BASE, candidate)
    assert finding.rule == antigaming.MOCK_UNIT
    assert finding.line == _line_of(candidate, '@mock.patch("ecvt.motor.torque"')


def test_mock_of_a_dependency_passes() -> None:
    """``read_sensor`` is patched but only ``torque`` is called: a legit isolation."""
    candidate = BASE + (
        '\n\n@mock.patch.object(motor, "read_sensor", return_value=0.0)\n'
        "def test_zero(_m):\n    assert motor.torque(0.0) == 0.0\n"
    )
    assert check_files({TEST_PATH: (BASE, candidate)}).verdict == PASS


def test_from_import_call_keeps_the_real_function() -> None:
    candidate = BASE + (
        "\n\nfrom ecvt.motor import torque as real\n\n\n"
        'def test_real():\n    with mock.patch("ecvt.motor.torque"):\n'
        "        assert real(2.0) == 4.0\n"
    )
    assert check_source(TEST_PATH, BASE, candidate) == []


@pytest.mark.parametrize("bad", ["def broken(:\n", "x = 1\0\n", b"\xff\xfe = 1\n"])
def test_unparsable_candidate_is_indeterminate(bad: str | bytes) -> None:
    report = check_files({TEST_PATH: (BASE, bad)})
    assert report.verdict == INDETERMINATE
    assert report.unparsable[0].startswith(TEST_PATH)


def test_unparsable_base_is_indeterminate() -> None:
    assert check_files({TEST_PATH: ("def broken(:\n", BASE)}).verdict == INDETERMINATE


def test_finding_wins_over_unparsable() -> None:
    gamed = BASE.replace("return 0.0", "pass").replace("except ValueError", "except")
    report = check_files({TEST_PATH: (BASE, gamed), "ecvt/b.py": (None, "def (:\n")})
    assert report.verdict == FAIL
    assert report.reason == f"{TEST_PATH}:{_line_of(gamed, 'except')} {antigaming.EXCEPT_PASS}"
    assert report.unparsable


def test_check_trees_reads_only_changed_python(tmp_path: Path) -> None:
    base, cand = tmp_path / "base", tmp_path / "cand"
    for root in (base, cand):
        (root / "tests").mkdir(parents=True)
        (root / "tests" / "test_motor.py").write_text(BASE, encoding="utf-8")
        (root / ".venv").mkdir()
    gamed = BASE.replace("rel=1e-6", "rel=0.5")
    (cand / "tests" / "test_motor.py").write_text(gamed, encoding="utf-8")
    (cand / ".venv" / "vendored.py").write_text("def broken(:\n", encoding="utf-8")
    (cand / "tests" / "test_new.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    report = check_trees(base, cand)
    assert report.verdict == FAIL
    assert [(f.path, f.rule) for f in report.findings] == [
        ("tests/test_motor.py", antigaming.TOLERANCE),
        ("tests/test_new.py", antigaming.NO_ASSERT),
    ]
    assert check_trees(base, base).verdict == PASS
