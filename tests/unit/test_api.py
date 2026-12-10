"""API smoke test with the scripted fake LLM (no network)."""
import json

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from tests.fakes import ScriptedLLM, text, tool


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "api.db")
    monkeypatch.setattr(settings, "OUTPUT_DIR", tmp_path / "out")
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "")
    from app.api import main
    with TestClient(main.app) as c:
        yield c, main


def test_plan_and_dnc(client):
    c, _ = client
    plan = c.get("/api/plan").json()
    assert sum(e["eligible"] for e in plan) == 97
    r = c.post("/api/calls", json={"retailer_id": "R001", "mode": "text"})
    assert r.status_code == 403 and "DNC_BLOCKED" in r.text


def test_call_flow_and_records(client):
    c, main = client
    # The API clock is AS_OF date + real time of day, so use the next day to stay valid at any hour.
    cb_iso = "2026-11-21T17:30:00+05:30"
    main.S.llm_factory = lambda: ScriptedLLM([
        [tool("verify_identity", speaker_role="owner", note="")],
        [text("Ji, busy hain? Kab call karun?")],
        [tool("schedule_callback", iso_datetime=cb_iso, reason="busy", requested_text="5 baje ke baad")],
        [text("Theek hai ji, shaam 5:30 baje call karungi."), tool("end_call", outcome="CALLBACK_SCHEDULED", summary="busy")],
        [text("Dhanyavaad!")],
    ])
    r = c.post("/api/calls", json={"retailer_id": "R023", "mode": "text"}).json()
    cid = r["call_id"]
    assert c.post(f"/api/calls/{cid}/text-turn", json={"text": "haan main hi hoon, par busy hoon"}).status_code == 200
    res = c.post(f"/api/calls/{cid}/text-turn", json={"text": "5 baje ke baad call karna"}).json()
    assert res["ended"]
    cbs = c.get("/api/records/callbacks").json()
    assert len(cbs) == 1 and cbs[0]["scheduled_for"].startswith("2026-11-21T17:30")
    calls = c.get("/api/calls").json()
    assert calls[0]["outcome"] == "CALLBACK_SCHEDULED"
    t = c.get(f"/api/calls/{cid}/transcript").json()
    assert [x["tool"] for x in t["tools"]] == ["verify_identity", "schedule_callback", "end_call"]


def test_mock_dms_idempotent(client):
    c, _ = client
    body = json.dumps({"idempotency_key": "C-1"})
    a = c.post("/mock-dms/orders", content=body, headers={"Idempotency-Key": "C-1"}).json()
    b = c.post("/mock-dms/orders", content=body, headers={"Idempotency-Key": "C-1"}).json()
    assert a["dms_ref"] == b["dms_ref"] and b["duplicate"] is True
    assert c.post("/mock-dms/orders", content=body).status_code == 400
