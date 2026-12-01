"""Fit/heldout split stability and late-record scoring against the original fit."""
import numpy as np

from src.domain import algorithm, split
from src.domain.contract import Parameters
from src.domain.fixture import sample_rows


def test_split_is_deterministic_and_stable_under_id_set():
    ids = [row["id"] for row in sample_rows()]
    training_a, heldout_a = split.split_indices(ids)
    training_b, heldout_b = split.split_indices(ids)
    assert np.array_equal(training_a, training_b)
    assert np.array_equal(heldout_a, heldout_b)
    assert set(heldout_a).isdisjoint(set(training_a))
    assert len(heldout_a) == len(ids) // split.HOLDOUT_STEP


def test_fit_reproduces_original_distances_exactly():
    rows = sample_rows()
    result = algorithm.evaluate(rows, Parameters())
    rescored = algorithm.score_against_fit(result["fit"], rows)
    original = {record["id"]: record for record in result["records"]}
    for record in rescored:
        assert record["exemplar_id"] == original[record["id"]]["exemplar_id"]
        assert abs(record["swatch_distance"] - original[record["id"]]["swatch_distance"]) < 1e-9


def test_fit_records_exemplars_and_heldout_ids():
    rows = sample_rows()
    result = algorithm.evaluate(rows, Parameters())
    fit = result["fit"]
    assert {swatch["id"] for swatch in result["diagnostics"]["swatches"]} == \
        {exemplar["id"] for exemplar in fit["exemplars"]}
    assert abs(fit["tolerance"] - result["diagnostics"]["reserve_new_card_at"]) < 1e-6
    heldout = set(fit["heldout_ids"])
    assert len(heldout) == len(rows) // split.HOLDOUT_STEP
    # Every retained id is a real record; the split never drops or duplicates one.
    assert heldout <= {row["id"] for row in rows}
    assert len(heldout) == len(fit["heldout_ids"])
