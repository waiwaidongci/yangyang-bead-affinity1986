import hashlib
import json
import logging

from src.database import pool
from src.domain import algorithm, decision
from src.domain.contract import Parameters
from src.models import audit, datasets, runs
from src.models import samebead as late


logger = logging.getLogger(__name__)


def effective_rows(conn, dataset):
    """Raw observations plus booked late records; original ids stay intact."""
    records = late.late_records(conn, dataset["id"])
    if not records:
        return dataset["rows"]
    return [*dataset["rows"], *[
        {"id": row["record_id"], "chroma": row["chroma"],
         "red_green_ratio": row["red_green_ratio"], "blue_green_ratio": row["blue_green_ratio"]}
        for row in records
    ]]


def _checksum(rows):
    return hashlib.sha256(
        json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(),
    ).hexdigest()


def process_one():
    with pool.connection() as conn:
        job = runs.claim(conn)
        if job is None:
            return False
        dataset = datasets.retrieve(conn, job["dataset_id"])
        rows = effective_rows(conn, dataset)
        late_count = late.late_sequence(conn, dataset["id"])
    report = None
    failure = None
    try:
        parameters = Parameters.model_validate(job["parameters"])
        result = algorithm.evaluate(rows, parameters)
        records = result["records"]
        if not records or any(set(record) != set(records[0]) for record in records):
            raise ValueError("Calculation returned inconsistent output rows.")
        report = {
            "dataset_sha256": dataset["checksum"],
            "effective_sha256": _checksum(rows),
            "late_sequence": late_count,
            "stale": False,
            "observations": len(rows),
            "metrics": result["metrics"],
            "diagnostics": result["diagnostics"],
            "handoff": decision.handoff(result),
            "artifact": {"columns": list(records[0]), "records": records},
            "fit": result["fit"],
        }
        json.dumps(report, allow_nan=False)
    except ValueError as error:
        failure = str(error)[:300]
        report = None
    except Exception:
        logger.exception("Run %s failed", job["id"])
        failure = "Calculation failed. Review the runtime log and submit a new run."
        report = None
    with pool.connection() as conn:
        # A late booking during the run invalidates the result for review.
        if report is not None and late.late_sequence(conn, job["dataset_id"]) != late_count:
            report["stale"] = True
        saved = runs.finish(conn, job["id"], job["claim_token"], report, failure)
        if saved:
            audit.record(conn, job["created_by"], "run.failed" if failure else "run.succeeded", job["id"], {"attempt": job["attempts"]})
    return True
