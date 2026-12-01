"""End-to-end orchestration of late same-bead bookings and blind re-checks.

Uses the real domain functions on the deterministic demo fixture plus an
in-memory fake for the late-record / hold tables.  Narrative:

approved run -> late repeat of a retained sample suspends its card -> a fresh
independent replenishment re-checked against the original fit resumes it only
when the original count and line are met.
"""
from uuid import uuid4

import pytest

from src.domain import algorithm, split
from src.domain.contract import Parameters
from src.domain.fixture import sample_rows
from src.enums import Role
from src.schemas.samebead import BlindRecheckInput, LateBatchInput, LateRecordInput
from src.services import blind as service

from . import fakes


def _approved_run(dataset_id):
    rows = sample_rows()
    result = algorithm.evaluate(rows, Parameters())
    return rows, {
        "id": uuid4(), "dataset_id": dataset_id, "state": "succeeded",
        "report": {
            "dataset_sha256": "a" * 64,
            "metrics": result["metrics"],
            "diagnostics": result["diagnostics"],
            "artifact": {"records": result["records"]},
            "fit": result["fit"],
            "handoff": {"eligible": True},
        },
    }


@pytest.fixture()
def scene(monkeypatch):
    dataset_id = uuid4()
    rows, run = _approved_run(dataset_id)
    dataset = {"id": dataset_id, "checksum": "a" * 64, "rows": rows,
               "row_count": len(rows)}
    runs = {run["id"]: run}
    fake = fakes.install(monkeypatch, service, dataset, runs, None)
    return {"dataset": dataset, "run": run, "store": fake}


def _late(repeat_of, row, suffix="1"):
    return LateRecordInput(id=f"retest-{suffix}", same_as=repeat_of, note="late re-test",
                           chroma=row["chroma"], red_green_ratio=row["red_green_ratio"],
                           blue_green_ratio=row["blue_green_ratio"])


def _independent(row, suffix):
    return LateRecordInput(id=f"spare-{suffix}", same_as=None, note="",
                           chroma=row["chroma"], red_green_ratio=row["red_green_ratio"],
                           blue_green_ratio=row["blue_green_ratio"])


def _heldout_rows(scene):
    run = scene["run"]
    heldout = set(run["report"]["fit"]["heldout_ids"])
    rows = {row["id"]: row for row in scene["dataset"]["rows"]}
    return [(record["id"], rows[record["id"]]) for record in run["report"]["artifact"]["records"]
            if record["id"] in heldout]


def _fitted_and_heldout(run):
    """One fitted record and one retained record on the same card."""
    records = run["report"]["artifact"]["records"]
    heldout = set(run["report"]["fit"]["heldout_ids"])
    fitted = next(rec for rec in records if rec["id"] not in heldout and not rec["is_exemplar"])
    held = next(rec for rec in records
                if rec["id"] in heldout and rec["exemplar_id"] == fitted["exemplar_id"])
    return fitted, held


def test_booking_a_repeat_suspends_only_the_touched_cards(scene):
    run = scene["run"]
    record_id, row = _heldout_rows(scene)[0]
    card = next(rec["exemplar_id"] for rec in run["report"]["artifact"]["records"]
                if rec["id"] == record_id)
    booking = service.book(scene["dataset"]["id"],
                           LateBatchInput(name="late-a", rows=[_late(record_id, row)]),
                           uuid4())
    assert booking["created"] == 1
    assert [item["run_id"] for item in booking["suspended_runs"]] == [str(run["id"])]
    assert booking["suspended_runs"][0]["exemplar_ids"] == [card]
    holds = scene["store"].run_holds(None, run["id"])
    assert {hold["exemplar_id"] for hold in holds} == {card}
    assert all(hold["status"] == "suspended" for hold in holds)


def test_booking_the_same_batch_twice_is_not_double_counted(scene):
    record_id, row = _heldout_rows(scene)[0]
    payload = LateBatchInput(name="late-a", rows=[_late(record_id, row)])
    first = service.book(scene["dataset"]["id"], payload, uuid4())
    second = service.book(scene["dataset"]["id"], payload, uuid4())
    assert first["created"] == 1
    assert second["created"] == 0
    assert len(scene["store"].late) == 1


def test_same_source_retained_sample_is_dropped_and_stays_suspended(scene):
    # A late booking reveals a retained sample is actually the same physical
    # bead as a fitted record; it stops being independent evidence, so the
    # original count is no longer met and acceptance cannot resume.
    run = scene["run"]
    fitted, held = _fitted_and_heldout(run)
    row = next(row for row in scene["dataset"]["rows"] if row["id"] == held["id"])
    service.book(scene["dataset"]["id"],
                 LateBatchInput(name="late-a", rows=[_late(held["id"], row)]), uuid4())
    store = scene["store"]
    # A subsequent re-identification links the retained sample to the fitted bead.
    store.late.append({"id": len(store.late) + 1, "dataset_id": scene["dataset"]["id"],
                       "record_id": held["id"], "same_as": fitted["id"],
                       "source_id": fitted["id"], "chroma": 0.0, "red_green_ratio": 1.0,
                       "blue_green_ratio": 1.0, "note": "re-identified", "created_at": None})
    sequence = store.late_sequence(None, scene["dataset"]["id"])
    result = service.recheck(run["id"], BlindRecheckInput(
        record_ids=[held["id"]], link_sequence=sequence), uuid4())
    assert result["resumed"] is False
    assert any(card["fit_source_bead_ids"] for card in result["cards"].values())
    assert all(hold["status"] == "suspended" for hold in store.run_holds(None, run["id"]))


def test_independent_replenishment_resumes_the_card(scene):
    run = scene["run"]
    fitted, held = _fitted_and_heldout(run)
    row = next(row for row in scene["dataset"]["rows"] if row["id"] == held["id"])
    payload = LateBatchInput(name="late-a", rows=[_late(held["id"], row),
                                                   _independent(row, "1")])
    service.book(scene["dataset"]["id"], payload, uuid4())
    sequence = scene["store"].late_sequence(None, scene["dataset"]["id"])
    result = service.recheck(run["id"], BlindRecheckInput(
        record_ids=["retest-1", "spare-1"], link_sequence=sequence), uuid4())
    holds = scene["store"].run_holds(None, run["id"])
    assert holds and all(hold["status"] == "resumed" for hold in holds)
    assert result["resumed"] is True


def test_recheck_refuses_when_ledger_moved_after_the_check(scene):
    run = scene["run"]
    heldout = _heldout_rows(scene)
    first_id, first_row = heldout[0]
    service.book(scene["dataset"]["id"],
                 LateBatchInput(name="late-a", rows=[_late(first_id, first_row)]), uuid4())
    # Snapshot the fence, then a later concurrent booking advances the ledger.
    stale_sequence = scene["store"].late_sequence(None, scene["dataset"]["id"])
    second_id, second_row = heldout[1]
    service.book(scene["dataset"]["id"],
                 LateBatchInput(name="late-b", rows=[_late(second_id, second_row, "2")]), uuid4())
    from src.errors import Problem
    with pytest.raises(Problem) as exc:
        service.recheck(run["id"], BlindRecheckInput(
            record_ids=["retest-1"], link_sequence=stale_sequence), uuid4())
    assert exc.value.status == 409
