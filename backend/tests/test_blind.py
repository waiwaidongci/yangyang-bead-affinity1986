"""Pure-domain tests for blind re-verification of a color card."""
from src.domain import blind


def record(record_id, exemplar, distance, is_heldout):
    return {"id": record_id, "exemplar_id": exemplar, "swatch_distance": distance,
            "is_exemplar": False, "review": distance > 0.5, "_heldout": is_heldout}


def fit_context(tolerance=0.5):
    return {"tolerance": tolerance,
            "exemplars": [{"id": "e1", "chroma": 1.0, "red_green_ratio": 1.0,
                           "blue_green_ratio": 1.0}]}


def late(record_id, exemplar, distance):
    return {"id": record_id, "exemplar_id": exemplar, "swatch_distance": distance}


def _records():
    # Two fitted training records, two retained (heldout) records for card e1.
    return [record("fit-a", "e1", 0.1, False),
            record("fit-b", "e1", 0.2, False),
            record("held-1", "e1", 0.3, True),
            record("held-2", "e1", 0.4, True)]


def test_original_retained_samples_clear_the_card_when_nothing_moved():
    outcome = blind.verify_card(fit_context(), _records(), ["held-1", "held-2"], "e1", [], [])
    assert outcome["status"] == blind.STATUS_OK
    assert outcome["expected_samples"] == 2
    assert outcome["independent_samples"] == 2
    assert outcome["max_swatch_distance"] == 0.4


def test_late_independent_samples_replenish_a_short_card():
    # A late record repeats held-1; its retest is the same bead, so the count is
    # restored by an independent replacement, not by counting the repeat twice.
    links = [{"record_id": "retest-1", "same_as": "held-1"}]
    late_rows = [late("retest-1", "e1", 0.35), late("spare-1", "e1", 0.25)]
    outcome = blind.verify_card(fit_context(), _records(), ["held-1", "held-2"],
                                "e1", late_rows, links)
    assert outcome["expected_samples"] == 2
    # held-1/retest-1 collapse to one source by max error; held-2 and spare-1 add two.
    assert outcome["independent_samples"] == 3
    assert outcome["status"] == blind.STATUS_OK


def test_repeat_readings_of_one_bead_count_once_by_max_error():
    # Adding a second late reading of held-1's bead must not raise the count.
    links = [{"record_id": "retest-1", "same_as": "held-1"}]
    outcome = blind.verify_card(
        fit_context(), _records(), ["held-1", "held-2"], "e1",
        [late("retest-1", "e1", 0.45)], links,
    )
    # held-1 and retest-1 are one bead; held-2 is the other.
    assert outcome["expected_samples"] == 2
    assert outcome["independent_samples"] == 2
    assert outcome["max_swatch_distance"] == 0.45  # max error wins


def test_shortfall_blocks_resume_even_if_all_errors_pass():
    # held-2 is later found to be the same physical bead as a fitted record, so
    # it stops being independent evidence and the original count is not met.
    links = [{"record_id": "held-2", "same_as": "fit-b"}]
    outcome = blind.verify_card(
        fit_context(), _records(), ["held-1", "held-2"], "e1", [], links,
    )
    assert outcome["expected_samples"] == 2
    assert outcome["independent_samples"] == 1
    assert outcome["status"] == blind.STATUS_SHORT
    assert outcome["resumed"] is False


def test_same_source_as_fitted_bead_is_dropped():
    # A late record from the same physical bead as a fitted record is not
    # independent blind evidence and cannot make up the count.
    records = [record("fit-a", "e1", 0.1, False), record("held-1", "e1", 0.3, True)]
    links = [{"record_id": "late-fit", "same_as": "fit-a"}]
    outcome = blind.verify_card(
        fit_context(), records, ["held-1"], "e1",
        [late("late-fit", "e1", 0.1)], links,
    )
    assert outcome["status"] == blind.STATUS_OK  # held-1 already covers the count
    assert outcome["fit_source_bead_ids"] == ["fit-a"]
    assert outcome["independent_samples"] == 1


def test_over_original_line_blocks_resume():
    records = [record("held-1", "e1", 0.2, True)]
    outcome = blind.verify_card(
        fit_context(tolerance=0.5), records, ["held-1"], "e1",
        [late("late-bad", "e1", 0.8)], [],
    )
    assert outcome["status"] == blind.STATUS_OVER_LINE
    assert outcome["resumed"] is False
    assert outcome["over_line_bead_ids"] == ["late-bad"]


def test_other_card_readings_do_not_count_toward_this_card():
    records = _records() + [record("held-x", "e2", 0.1, True)]
    outcome = blind.verify_card(
        fit_context(), records, ["held-1", "held-2", "held-x"], "e1",
        [late("late-e2", "e2", 0.2)], [],
    )
    assert outcome["expected_samples"] == 2
    assert outcome["independent_samples"] == 2
    assert outcome["status"] == blind.STATUS_OK
