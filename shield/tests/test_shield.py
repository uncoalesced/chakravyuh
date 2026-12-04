# Engineered by uncoalesced
"""Offline-path tests: no network, no API key."""
import json
import pathlib

import pytest

from shield import engine
from shield.engine import analyze

CORPUS = pathlib.Path(__file__).parents[2] / "corpus"


def kyc_text():
    d = json.loads((CORPUS / "kyc_block.json").read_text(encoding="utf-8"))
    return " ".join(t["text"] for t in d["turns"])


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)


def test_offline_flags_kyc_scam_and_extracts_ids():
    r = analyze(text=kyc_text())
    assert r["source"] == "offline" and r["verdict"] == "SCAM"
    kinds = {(i["kind"], i["value"]) for i in r["intel"]}
    assert ("upi", "kyc.desk@okaxis") in kinds and ("ifsc", "YESB0000771") in kinds
    assert r["report"]["schema"] == "shield.report/v1"
    assert "+918800123456" in r["report"]["for_manual_submission"]["chakshu_numbers"]


def test_benign_text_is_safe():
    assert analyze(text="Lunch at 1 pm tomorrow? Mom")["verdict"] == "SAFE"


def test_bad_inputs():
    with pytest.raises(ValueError):
        analyze(text=None)
    with pytest.raises(ValueError):
        analyze(text="x", module="nope")


def test_model_failure_falls_back_offline(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.setattr(engine, "_gemini", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    r = analyze(text=kyc_text())
    assert r["source"] == "offline" and "model unavailable" in r["why"]


def test_http_endpoints():
    from fastapi.testclient import TestClient
    from shield.app import app
    c = TestClient(app)
    assert c.get("/").status_code == 200
    assert "voice_clone" in c.get("/modules").json()["modules"]
    assert len(c.get("/samples").json()) == 4
    r = c.post("/analyze", data={"module": "message", "text": kyc_text()})
    assert r.status_code == 200 and r.json()["verdict"] == "SCAM"
    assert c.post("/analyze", data={"module": "message"}).status_code == 400
