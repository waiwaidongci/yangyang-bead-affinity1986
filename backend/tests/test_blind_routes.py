"""HTTP wiring tests for late-record and blind-hold routes, with services stubbed."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.app import app
from src.principal import current_user
from src.routes import samebead as route


ANALYST = {"id": uuid4(), "username": "analyst", "role": "analyst"}
REVIEWER = {"id": uuid4(), "username": "reviewer", "role": "reviewer"}


def _hold(run_id, exemplar="e1", status="suspended"):
    return {
        "id": uuid4(), "dataset_id": uuid4(), "run_id": run_id, "exemplar_id": exemplar,
        "status": status, "reason": "late same-bead booking",
        "trigger_record_id": "bead-affin-016", "tolerance_line": 0.425833,
        "original_sha256": "a" * 64, "expected_samples": 7,
        "independent_samples": None, "max_swatch_distance": None,
        "suspended_at": "2026-12-01T08:00:00Z", "resumed_at": None,
    }


@pytest.fixture()
def client(monkeypatch):
    state = {"user": ANALYST}
    # Every role check delegates to current_user, so swapping the current user
    # is enough to exercise analyst vs reviewer routes.
    app.dependency_overrides[current_user] = lambda: state["user"]
    captured = {"state": state}

    def fake_book(dataset_id, data, actor_id):
        captured["book"] = (dataset_id, data, actor_id)
        return {"dataset_id": dataset_id, "booked": [], "created": 0,
                "suspended_runs": [{"run_id": str(uuid4()), "exemplar_ids": ["e1"]}]}

    def fake_recheck(run_id, data, actor_id):
        captured["recheck"] = (run_id, data, actor_id)
        return {"run_id": run_id, "resumed": True, "link_sequence": data.link_sequence,
                "cards": {}, "failed_exemplar_ids": []}

    def fake_holds(*args):
        return [_hold(uuid4())]

    monkeypatch.setattr(route.blind, "book", fake_book)
    monkeypatch.setattr(route.blind, "recheck", fake_recheck)
    monkeypatch.setattr(route.blind, "listing", fake_holds)
    monkeypatch.setattr(route.blind, "run_holds", fake_holds)
    monkeypatch.setattr(route, "write_allowed", lambda *a, **k: True)
    yield TestClient(app), captured
    app.dependency_overrides.clear()


def test_book_late_endpoint_serializes_result(client):
    http, captured = client
    dataset_id = uuid4()
    response = http.post(
        f"/api/bead-swatch-measurements/{dataset_id}/late-records",
        json={"name": "late-a", "rows": [
            {"id": "retest-1", "same_as": "bead-affin-016", "note": "re-test",
             "chroma": 30.0, "red_green_ratio": 1.2, "blue_green_ratio": 0.9},
        ]},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["dataset_id"] == str(dataset_id)
    assert body["suspended_runs"][0]["exemplar_ids"] == ["e1"]
    assert captured["book"][0] == dataset_id


def test_book_late_rejects_out_of_range_value(client):
    http, _ = client
    response = http.post(
        f"/api/bead-swatch-measurements/{uuid4()}/late-records",
        json={"name": "late-a", "rows": [
            {"id": "retest-1", "same_as": "bead-affin-016", "note": "re-test",
             "chroma": 300.0, "red_green_ratio": 1.2, "blue_green_ratio": 0.9},
        ]},
    )
    assert response.status_code == 422


def test_recheck_endpoint_requires_link_sequence(client):
    http, captured = client
    captured["state"]["user"] = REVIEWER
    run_id = uuid4()
    missing = http.post(f"/api/runs/{run_id}/blind-recheck",
                        json={"record_ids": ["retest-1"]})
    assert missing.status_code == 422

    ok = http.post(f"/api/runs/{run_id}/blind-recheck",
                   json={"record_ids": ["retest-1"], "link_sequence": 3})
    assert ok.status_code == 200
    assert ok.json()["link_sequence"] == 3
    assert captured["recheck"][1].link_sequence == 3


def test_recheck_requires_reviewer_role(client):
    http, _ = client
    response = http.post(f"/api/runs/{uuid4()}/blind-recheck",
                         json={"record_ids": ["retest-1"], "link_sequence": 1})
    assert response.status_code == 403


def test_list_holds_endpoints(client):
    http, _ = client
    dataset = http.get(f"/api/bead-swatch-measurements/{uuid4()}/blind-holds")
    assert dataset.status_code == 200
    assert dataset.json()[0]["status"] == "suspended"

    run = http.get(f"/api/runs/{uuid4()}/blind-holds")
    assert run.status_code == 200
    assert run.json()[0]["exemplar_id"] == "e1"
