"""Check historical leakage, training isolation, initialization and free-run scoring."""

from __future__ import annotations

import numpy as np
import pytest

from c5t.verification.packs.model.block_validation import validate_blocks
from c5t.verification.packs.model.blocks import Fold, plan


@pytest.mark.parametrize(
    ("fold", "overlap"),
    [(Fold(0, 600, 540, 1024, 50), 10), (Fold(424, 1024, 0, 600, 50), 176)],
)
def test_tanks_round_two_splits_are_rejected(fold, overlap):
    with pytest.raises(ValueError, match=f"overlaps {overlap} scored samples"):
        fold.audit(1024)


def test_rejects_overlap_even_in_initial_state():
    with pytest.raises(ValueError, match="initialization"):
        Fold(0, 541, 540, 1024, 50).audit(1024)


@pytest.mark.parametrize(("samples", "n_init"), [(24841, 20), (1024, 50), (65062, 50)])
def test_expanding_prefix_and_complete_validation_partition(samples, n_init):
    folds = plan(samples, n_init)
    boundary = samples // 2
    for fold in folds:
        assert fold.fit_start == 0
        assert boundary == fold.fit_stop == fold.validation_start
        assert fold.score_start == boundary + n_init < fold.validation_stop
        boundary = fold.validation_stop
    assert boundary == samples


def test_validation_is_blind_to_outputs_except_initial_state():
    u = np.arange(73.0)
    y = u * 2
    lengths = []

    def fit(x, target, dt, seed):
        assert dt == 0.5 and seed == 21 + len(lengths)
        assert x.base is target.base is None
        assert not x.flags.writeable and not target.flags.writeable
        assert np.array_equal(target, y[: len(x)])
        lengths.append(len(x))

        def predict(drive):
            assert drive.y0 == 2 * len(x) and drive.dy0 == 4
            assert drive.u.base is None
            values = drive.u * 2 + len(lengths)
            values[:2] += 1000
            return np.arange(len(values)) * dt, values

        return predict

    result = validate_blocks(u, y, 0.5, 2, fit, seed=21)
    assert lengths == [36, 48, 60]
    assert [r["rmse"] for r in result["folds"]] == [1, 2, 3]
    assert result["mean_rmse"] == 2


def test_cut_short_fails_even_when_the_prediction_is_constant():
    def fit(*_args):
        return lambda drive: (np.arange(len(drive.u) - 1), drive.u[:-1])

    with pytest.raises(ValueError, match="incomplete"):
        validate_blocks(np.ones(120), np.ones(120), 1, 2, fit)


@pytest.mark.parametrize(("samples", "n_init"), [(60, 1), (60, 10), (60, -1), (60, 2.5)])
def test_unsafe_windows_are_rejected(samples, n_init):
    with pytest.raises(ValueError):
        plan(samples, n_init)
