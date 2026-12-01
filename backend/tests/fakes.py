"""In-memory stand-in for the late-record / blind-hold persistence layer.

The model functions in ``src.models.samebead`` use plain SQL; here we replace
the small surface touched by ``services.blind`` with a dict-backed fake so the
business narrative runs on the real domain functions:

late repeat booked -> affected cards suspended -> independent replenishment
re-checked against the original fit -> resumed only when the original count and
ruler are met and the ledger has not moved.
"""
import copy
from contextlib import contextmanager


class FakeConn:
    def execute(self, *args, **kwargs):
        return self

    def fetchone(self):
        return None

    def fetchall(self):
        return []


class FakePool:
    @contextmanager
    def connection(self):
        yield FakeConn()


class FakeStore:
    def __init__(self):
        self.late = []          # list of dicts, ordered by id
        self.holds = {}         # (run_id, exemplar_id) -> hold dict
        self.audit = []

    # -- late_records surface ------------------------------------------------
    def insert_late(self, conn, dataset_id, record_id, same_as, source_id, values, note, actor):
        if any(row["record_id"] == record_id for row in self.late):
            return None
        row = {"id": len(self.late) + 1, "dataset_id": dataset_id, "record_id": record_id,
               "same_as": same_as, "source_id": source_id, "chroma": values["chroma"],
               "red_green_ratio": values["red_green_ratio"],
               "blue_green_ratio": values["blue_green_ratio"], "note": note,
               "created_at": None}
        self.late.append(row)
        return row

    def late_records(self, conn, dataset_id, only_repeats=False):
        rows = [row for row in self.late if row["dataset_id"] == dataset_id]
        if only_repeats:
            rows = [row for row in rows if row["same_as"] is not None]
        return [dict(row) for row in rows]

    def late_sequence(self, conn, dataset_id):
        ids = [row["id"] for row in self.late if row["dataset_id"] == dataset_id]
        return max(ids) if ids else 0

    # -- blind_holds surface -------------------------------------------------
    def run_holds(self, conn, run_id, lock=False):
        return [dict(hold) for (held_run, _), hold in sorted(self.holds.items())
                if held_run == run_id]

    def suspend(self, conn, dataset_id, run_id, exemplar_id, reason, trigger, tolerance,
                sha, expected, sequence):
        key = (run_id, exemplar_id)
        hold = self.holds.get(key)
        if hold is None:
            hold = {"id": f"hold-{len(self.holds) + 1}", "dataset_id": dataset_id,
                    "run_id": run_id, "exemplar_id": exemplar_id, "status": "suspended",
                    "reason": reason, "trigger_record_id": trigger,
                    "tolerance_line": tolerance, "original_sha256": sha,
                    "expected_samples": expected, "independent_samples": None,
                    "max_swatch_distance": None, "link_sequence": sequence,
                    "suspended_at": None, "resumed_at": None}
            self.holds[key] = hold
        else:
            hold.update(status="suspended", reason=reason, trigger_record_id=trigger,
                        tolerance_line=tolerance, original_sha256=sha,
                        expected_samples=expected, link_sequence=sequence,
                        independent_samples=None, max_swatch_distance=None,
                        resumed_at=None)
        return dict(hold)

    def resume(self, conn, run_id, exemplar_id, actor, independent, max_distance, sequence):
        hold = self.holds[(run_id, exemplar_id)]
        hold.update(status="resumed", independent_samples=independent,
                    max_swatch_distance=max_distance, link_sequence=sequence,
                    resumed_at="now")
        return dict(hold)


def install(monkeypatch, service, dataset, runs, reviews):
    """Wire a fake store and lookup surfaces into ``services.blind``."""
    from src.models import samebead as store_module

    fake = FakeStore()
    for name in ("insert_late", "late_records", "late_sequence", "run_holds",
                 "suspend", "resume"):
        monkeypatch.setattr(store_module, name, getattr(fake, name))
    monkeypatch.setattr(service, "pool", FakePool())
    monkeypatch.setattr(service, "store", fake)
    monkeypatch.setattr(service.audit, "record",
                        lambda conn, actor, action, resource, details: fake.audit.append((action, details)))
    monkeypatch.setattr(service.datasets, "retrieve", lambda conn, dataset_id: copy.deepcopy(dataset))
    monkeypatch.setattr(service.runs, "retrieve",
                        lambda conn, run_id, lock=False: copy.deepcopy(runs[run_id]))
    monkeypatch.setattr(service.runs, "latest",
                        lambda conn, state, limit, offset: [copy.deepcopy(runs[key]) for key in runs])
    monkeypatch.setattr(service.reviews, "retrieve",
                        lambda conn, run_id: {"verdict": "approve"})
    return fake
