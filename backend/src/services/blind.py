"""Book late same-bead records and re-check blind validation.

While blind validation is suspended a color card cannot take acceptance work;
a re-check resumes a card only when independent retained samples make up the
original count and pass the original ruler.  A check computed before the latest
late booking is refused so stale same-bead relationships can never resume a
card.
"""
from src.database import pool
from src.domain import blind, samebead
from src.enums import Verdict
from src.errors import Problem
from src.models import audit, datasets, reviews, runs, samebead as store


def _link_rows(entries):
    return [{"record_id": entry["record_id"], "same_as": entry["same_as"]}
            for entry in entries]


def _observations(raw_rows, late_rows):
    observations = samebead.index_observations(raw_rows)
    for row in late_rows:
        observations[row["record_id"]] = {
            "id": row["record_id"], "chroma": row["chroma"],
            "red_green_ratio": row["red_green_ratio"],
            "blue_green_ratio": row["blue_green_ratio"],
        }
    return observations


def _lock_dataset(conn, dataset_id):
    # Serialize late bookings and blind re-checks per dataset so a check can
    # never resume a card from same-bead relationships that changed under it.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(dataset_id),))


def book(dataset_id, data, actor_id):
    with pool.connection() as conn:
        _lock_dataset(conn, dataset_id)
        dataset = datasets.retrieve(conn, dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        existing = store.late_records(conn, dataset_id)
        by_id = {row["record_id"]: row for row in existing}
        links = _link_rows(store.late_records(conn, dataset_id, only_repeats=True))
        observations = _observations(dataset["rows"], existing)
        raw_ids = {row["id"] for row in dataset["rows"]}

        # Validate the batch up front so an intra-batch repeat can resolve.
        seen = set()
        for row in data.rows:
            if row.id in seen:
                raise Problem(422, "duplicate_late_record",
                              f"Late record id {row.id} appears more than once in the batch.")
            if row.id in raw_ids:
                raise Problem(422, "late_record_conflict",
                              f"Late record id {row.id} collides with an original observation.")
            seen.add(row.id)
            observations.setdefault(row.id, row.observation())

        pending = []
        for row in data.rows:
            if row.id in by_id:
                # A retry of an already-booked record is skipped, never counted twice.
                if row.same_as != by_id[row.id]["same_as"]:
                    raise Problem(422, "late_record_conflict",
                                  f"Late record {row.id} was booked differently.")
                continue
            try:
                plan = samebead.plan_late(observations, links, row.model_dump())
            except ValueError as error:
                raise Problem(422, "invalid_late_record", str(error)) from None
            if plan["same_as"] is not None:
                links.append({"record_id": plan["record_id"], "same_as": plan["same_as"]})
            pending.append((row, plan))

        booked = []
        for row, plan in pending:
            entry = store.insert_late(conn, dataset_id, plan["record_id"], plan["same_as"],
                                      plan["source"], row.observation(), plan["note"], actor_id)
            if entry is not None:
                booked.append(entry)
        # Re-validate the whole link set now that the batch is booked.
        try:
            samebead.link_index(_link_rows(store.late_records(conn, dataset_id, only_repeats=True)))
        except ValueError as error:
            raise Problem(422, "invalid_late_record", str(error)) from None

        repeat_ids = [entry["record_id"] for entry in booked if entry["same_as"]]
        suspended = _suspend_touched(conn, dataset, repeat_ids, actor_id) if repeat_ids else []
        if booked:
            audit.record(conn, actor_id, "late.records.booked", dataset_id,
                         {"records": [entry["record_id"] for entry in booked],
                          "suspended_runs": [item["run_id"] for item in suspended]})
        return {"dataset_id": dataset_id, "booked": booked, "created": len(booked),
                "suspended_runs": suspended}


def _suspend_touched(conn, dataset, repeat_ids, actor_id):
    """Suspend each approved card whose retained samples the repeats touch."""
    all_late = store.late_records(conn, dataset["id"], only_repeats=True)
    links = _link_rows(all_late)
    index = samebead.link_index(links)
    touched_sources = {samebead.resolve_source(index, record_id) for record_id in repeat_ids}
    sequence = store.late_sequence(conn, dataset["id"])

    suspended = {}
    for run in runs.latest(conn, "succeeded", 5000, 0):
        if run["dataset_id"] != dataset["id"]:
            continue
        record = runs.retrieve(conn, run["id"])
        review = reviews.retrieve(conn, run["id"])
        if review is None or review["verdict"] != Verdict.APPROVE:
            continue
        report = record["report"] or {}
        fit = report.get("fit")
        if not fit:
            continue
        heldout_ids = set(fit.get("heldout_ids") or [])
        records = report["artifact"]["records"]
        cards = {}
        for rec in records:
            # A repeated bead affects the card whose group it belongs to: its
            # retained-sample evidence is no longer untouched, so incoming
            # acceptance on that card is suspended.
            if samebead.resolve_source(index, rec["id"]) in touched_sources:
                cards.setdefault(rec["exemplar_id"],
                                 samebead.resolve_source(index, rec["id"]))
        for exemplar_id, source in cards.items():
            expected = sum(1 for rec in records
                           if rec["id"] in heldout_ids and rec["exemplar_id"] == exemplar_id)
            store.suspend(conn, dataset["id"], run["id"], exemplar_id,
                          "A later same-bead record touches a bead on this color card.",
                          source, fit["tolerance"], report["dataset_sha256"],
                          expected, sequence)
            suspended.setdefault(str(run["id"]), []).append(exemplar_id)
            audit.record(conn, actor_id, "blind.suspended", run["id"],
                         {"exemplar_id": exemplar_id, "trigger_source": source})
    return [{"run_id": run_id, "exemplar_ids": sorted(cards)}
            for run_id, cards in suspended.items()]


def recheck(run_id, data, actor_id):
    with pool.connection() as conn:
        record = runs.retrieve(conn, run_id, lock=True)
        if record is None:
            raise Problem(404, "run_missing", "Run was not found.")
        _lock_dataset(conn, record["dataset_id"])
        holds = store.run_holds(conn, run_id, lock=True)
        if not holds:
            raise Problem(409, "blind_not_held", "This run has no suspended blind validation.")
        dataset = datasets.retrieve(conn, record["dataset_id"])
        review = reviews.retrieve(conn, run_id)
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "release_not_approved", "Blind re-checks require an approved report.")
        sequence = store.late_sequence(conn, dataset["id"])
        if data.link_sequence != sequence:
            raise Problem(409, "blind_check_stale",
                          "Late records changed after this blind check was computed. "
                          "Recompute against the current ledger before resuming.")
        fit = record["report"].get("fit")
        if not fit:
            raise Problem(409, "blind_not_supported",
                          "This report predates stored fit context and cannot be rechecked.")

        late_rows = store.late_records(conn, dataset["id"])
        selected = [row for row in late_rows if row["record_id"] in set(data.record_ids)]
        missing = set(data.record_ids) - {row["record_id"] for row in selected}
        if missing:
            raise Problem(422, "unknown_late_records",
                          "Some record ids are not booked as late records.")
        links = _link_rows(store.late_records(conn, dataset["id"], only_repeats=True))
        scored = blind.score_late(fit, [
            {"id": row["record_id"], "chroma": row["chroma"],
             "red_green_ratio": row["red_green_ratio"],
             "blue_green_ratio": row["blue_green_ratio"]} for row in selected
        ])

        cards = {}
        failed = []
        for hold in holds:
            if hold["status"] == "resumed":
                cards[hold["exemplar_id"]] = _summarize_resumed(hold)
                continue
            outcome = blind.verify_card(
                fit, record["report"]["artifact"]["records"],
                fit.get("heldout_ids") or [], hold["exemplar_id"], scored, links,
            )
            if outcome["resumed"] and outcome["expected_samples"] == hold["expected_samples"]:
                store.resume(conn, run_id, hold["exemplar_id"], actor_id,
                             outcome["independent_samples"], outcome["max_swatch_distance"],
                             sequence)
                audit.record(conn, actor_id, "blind.resumed", run_id,
                             {"exemplar_id": hold["exemplar_id"],
                              "independent_samples": outcome["independent_samples"]})
            else:
                failed.append(hold["exemplar_id"])
            cards[hold["exemplar_id"]] = outcome
        resumed = not failed
        if not resumed:
            audit.record(conn, actor_id, "blind.recheck_failed", run_id,
                         {"exemplar_ids": failed})
        return {"run_id": run_id, "resumed": resumed, "link_sequence": sequence,
                "cards": cards, "failed_exemplar_ids": failed}


def _summarize_resumed(hold):
    return {"status": "ok", "resumed": True, "tolerance_line": hold["tolerance_line"],
            "expected_samples": hold["expected_samples"],
            "independent_samples": hold["independent_samples"],
            "max_swatch_distance": hold["max_swatch_distance"],
            "accepted_readings": [], "fit_source_bead_ids": [], "over_line_bead_ids": []}


def listing(dataset_id):
    with pool.connection() as conn:
        if datasets.retrieve(conn, dataset_id) is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        return store.holds(conn, dataset_id)


def run_holds(run_id):
    with pool.connection() as conn:
        return store.run_holds(conn, run_id)
