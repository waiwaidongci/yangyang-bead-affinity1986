"""Deterministic training / retained-sample split shared by fit and re-checks.

The split is keyed only by observation id so that a later booking cannot move a
bead between the fitting set and the blind-verification (retained) set.  Both
``domain.algorithm`` and the blind re-check derive the same membership here.
"""
import numpy as np


HOLDOUT_STEP = 5
SPLIT_SEED = 75


def split_indices(ids):
    """Return ``(training, heldout)`` index arrays aligned with ``ids`` order.

    Rows are ordered by id, then permuted with a fixed seed; every
    ``HOLDOUT_STEP`` permuted row is retained for blind verification and the
    rest are available for fitting.
    """
    ordered = np.array(sorted(range(len(ids)), key=lambda index: ids[index]))
    shuffled = np.random.default_rng(SPLIT_SEED).permutation(ordered)
    heldout = shuffled[::HOLDOUT_STEP]
    training = np.delete(shuffled, np.s_[::HOLDOUT_STEP])
    return training, heldout


def training_mask(ids):
    """Boolean array aligned with ``ids``: True for fitting rows."""
    mask = np.ones(len(ids), dtype=bool)
    _, heldout = split_indices(ids)
    mask[heldout] = False
    return mask
