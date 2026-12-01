"""Pure-domain tests for late same-bead links."""
import pytest

from src.domain import samebead


def obs(record_id):
    return {"id": record_id, "chroma": 10.0, "red_green_ratio": 1.0, "blue_green_ratio": 1.0}


def test_resolve_source_follows_chained_repeats():
    links = [{"record_id": "r3", "same_as": "r2"},
             {"record_id": "r2", "same_as": "r1"}]
    index = samebead.link_index(links)
    assert samebead.resolve_source(index, "r3") == "r1"
    assert samebead.resolve_source(index, "r1") == "r1"


def test_cycle_is_rejected():
    index = samebead.link_index([{"record_id": "a", "same_as": "b"},
                                 {"record_id": "b", "same_as": "a"}])
    with pytest.raises(ValueError, match="cycle"):
        samebead.resolve_source(index, "a")


def test_plan_independent_replenishment_has_own_source():
    observations = samebead.index_observations([obs("orig"), obs("spare")])
    plan = samebead.plan_late(observations, [], {"id": "spare", "same_as": None, "note": ""})
    assert plan == {"record_id": "spare", "same_as": None, "source": "spare", "note": ""}


def test_plan_repeat_resolves_to_earliest_source():
    observations = samebead.index_observations([obs("orig"), obs("retest")])
    links = []
    plan = samebead.plan_late(observations, links, {
        "id": "retest", "same_as": "orig", "note": "same bead re-measured"})
    assert plan["source"] == "orig"
    assert plan["same_as"] == "orig"


def test_plan_repeat_rejects_immediate_self_repeat():
    observations = samebead.index_observations([obs("orig"), obs("retest")])
    with pytest.raises(ValueError, match="different recorded bead"):
        samebead.plan_late(observations, [], {"id": "orig", "same_as": "orig",
                                               "note": "self"})


def test_plan_repeat_requires_known_target():
    observations = samebead.index_observations([obs("orig"), obs("retest")])
    with pytest.raises(ValueError, match="Unknown repeated record id"):
        samebead.plan_late(observations, [], {"id": "retest", "same_as": "ghost",
                                               "note": "missing"})


def test_plan_repeat_rejects_duplicate_booking():
    observations = samebead.index_observations([obs("orig"), obs("retest")])
    links = [{"record_id": "retest", "same_as": "orig"}]
    with pytest.raises(ValueError, match="already repeats"):
        samebead.plan_late(observations, links, {"id": "retest", "same_as": "orig",
                                                  "note": "again"})


def test_plan_repeat_note_length_enforced():
    observations = samebead.index_observations([obs("orig"), obs("retest")])
    with pytest.raises(ValueError, match="note"):
        samebead.plan_late(observations, [], {"id": "retest", "same_as": "orig",
                                               "note": "x"})


def test_source_ids_reports_every_repeated_source():
    links = [{"record_id": "r2", "same_as": "r1"},
             {"record_id": "r3", "same_as": "r1"}]
    assert samebead.source_ids(links) == {"r1"}
