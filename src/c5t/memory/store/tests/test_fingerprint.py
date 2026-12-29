"""Tests for error and diff fingerprints: same failure, same fingerprint; noise ignored."""

from __future__ import annotations

import pytest

from c5t.memory.store.fingerprint import diff_sha256, error_fp, normalize_error


def test_same_failure_with_other_numbers_paths_and_addresses() -> None:
    one = 'File "/home/a1/ratio.py", line 42: overshoot 8.3 > 8.0 at 0x7ffe12'
    two = 'File "C:\\Users\\dev\\w\\ratio.py", line 57: overshoot 9.1 > 8.0 at 0x7ffd99'
    assert error_fp(one) == error_fp(two)
    assert len(error_fp(one)) == 16
    assert error_fp(one) != error_fp("undershoot below limit")


def test_words_after_a_path_are_kept() -> None:
    assert "file not found" in normalize_error("/home/x file not found")


def test_diff_ignores_line_endings_trailing_spaces_and_index_lines() -> None:
    a = "diff --git a/x b/x\nindex 1a2b3c4..5d6e7f8 100644\n-a = 1\n+a = 2\n"
    b = "diff --git a/x b/x\r\nindex 9999999..0000000 100644\r\n-a = 1  \r\n+a = 2\r\n"
    assert diff_sha256(a) == diff_sha256(b)
    assert diff_sha256(a) != diff_sha256("-a = 1\n+a = 3\n")


def test_empty_inputs_are_refused() -> None:
    with pytest.raises(ValueError, match="error"):
        error_fp("   ")
    with pytest.raises(ValueError, match="diff"):
        diff_sha256("index 1a2b3c4..5d6e7f8\n")
