# Engineered by uncoalesced
"""Agent, memory, tools, providers and stall: all with fakes, no network."""
import json

import pytest
from fastapi.testclient import TestClient

from shield import agent, memory, tools
from shield.providers import ProviderError, Reasoner, reasoners

SCAM = "Your KYC is pending, pay one rupee to kyc.desk@okaxis immediately or account blocked. Install http://kyc-update.example/a.apk"
FRESH = "Hello sir this is the bank, send money to newscam.one@ybl right now urgent, call 9123456780"


class FakeReasoner(Reasoner):
    """Scripted model: calls tools by name, then returns a verdict JSON (possibly lying with SAFE)."""
    def __init__(self, calls, final):
        super().__init__("fake", None, "k", "m", vision=False)
        self.calls, self.final, self.n = list(calls), final, 0

    def chat(self, messages, tools=None, images=None, **_):
        self.n += 1
        if self.calls:
            name = self.calls.pop(0)
            tc = {"id": f"c{self.n}", "name": name, "args": {}}
            return {"content": "", "tool_calls": [tc], "message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": tc["id"], "type": "function", "function": {"name": name, "arguments": "{}"}}]}}
        return {"content": json.dumps(self.final), "tool_calls": [], "message": {"role": "assistant", "content": json.dumps(self.final)}}


def verdict(v="SAFE"):
    return {"verdict": v, "scam_type": "x", "confidence": "low", "why": "w", "impersonating": "", "red_flags": [],
            "what_to_do_now": [], "what_not_to_do": [], "transcript": "t"}


def test_memory_recalls_same_payee_across_checks():
    first = agent.run_agent(text=SCAM)
    assert first["verdict"] == "SCAM" and first["memory"]["exact"]          # seeded corpus already knows this id
    second = agent.run_agent(text="Pay to kyc.desk@okaxis now for refund")
    hit = second["memory"]["exact"][0]
    assert hit["value"] == "kyc.desk@okaxis" and hit["times"] >= 2 and second["verdict"] == "SCAM"
    assert any("earlier check" in f for f in second["red_flags"])


def test_fresh_payee_has_no_hit_then_is_remembered():
    a = agent.run_agent(text=FRESH)
    assert not a["memory"]["exact"]
    b = agent.run_agent(text="send to newscam.one@ybl please")
    assert b["memory"]["exact"][0]["times"] == 1


def test_profile_flags_wrong_bank_and_unknown_family_number():
    memory.set_profile({"banks": ["SBI"], "utilities": ["gas"], "contacts": [{"name": "Rahul", "relation": "son", "number": "+919000000001"}],
                        "helper": {"name": "Rahul", "number": "+919000000001"}, "safeword_hint": "pet"})
    r = agent.run_agent(text="Papa this is your son, new number 9876501234, HDFC account blocked, send money urgently")
    texts = " | ".join(f["text"] for f in r["profile_flags"])
    assert "HDFC" in texts and "saved contacts" in texts and "safe-word" in texts
    assert r["verdict"] != "SAFE" and r["family_alert"]["to"] == "+919000000001"


def test_url_tool_flags_apk_and_shortener():
    ctx = {"text": "x", "profile": {}, "intel": [{"kind": "apk", "value": "https://kyc-update.example/a.apk"},
                                                 {"kind": "url", "value": "https://bit.ly/abc"}]}
    flags = [f for u in tools.run("check_urls", ctx) for f in u["flags"]]
    assert any(".apk" in f for f in flags) and any("shortener" in f for f in flags)


def test_model_tool_loop_and_grounded_override(monkeypatch):
    fake = FakeReasoner(["recall_similar", "check_profile"], verdict("SAFE"))   # model wrongly says SAFE
    monkeypatch.setattr(agent, "reasoners", lambda: [fake])
    r = agent.run_agent(text=SCAM)
    assert r["source"] == "fake" and r["verdict"] == "SCAM"                     # seeded memory overrides the model
    names = [s["name"] for s in r["trace"] if s["kind"] == "tool"]
    assert {"extract_ids", "recall_similar", "check_profile", "check_urls"} <= set(names)
    assert any(s["kind"] == "override" for s in r["trace"])


def test_provider_failure_falls_back_to_next_then_offline(monkeypatch):
    class Boom(Reasoner):
        def chat(self, *a, **k):
            raise ProviderError("down")
    good = FakeReasoner([], verdict("SUSPICIOUS"))
    monkeypatch.setattr(agent, "reasoners", lambda: [Boom("a", None, "k", "m", False), good])
    assert agent.run_agent(text=FRESH)["source"] == "fake"
    monkeypatch.setattr(agent, "reasoners", lambda: [Boom("a", None, "k", "m", False)])
    r = agent.run_agent(text=FRESH)
    assert r["source"] == "offline" and any(s["kind"] == "error" for s in r["trace"])


def test_reasoner_selection_from_env(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "a")
    monkeypatch.setenv("NVIDIA_API_KEY", "b")
    assert [r.name for r in reasoners()] == ["openai", "nim"]
    monkeypatch.setenv("SHIELD_PROVIDER", "nim")
    assert [r.name for r in reasoners()] == ["nim", "openai"]
    assert reasoners()[1].model == "gpt-6-luna" and reasoners()[1].vision and not reasoners()[0].vision


def test_audio_without_gemini_key_and_no_text_is_a_clean_error():
    with pytest.raises(ValueError):
        agent.run_agent(file=(b"abc", "audio/wav"))


def test_endpoints_profile_stall_wipe():
    from shield.app import app
    c = TestClient(app)
    assert c.put("/profile", json={"name": "R", "lang": "en", "banks": ["SBI"]}).status_code == 200
    assert c.get("/modules").json()["profile"]["name"] == "R"
    r1 = c.post("/stall", data={"text": "Sir your account is blocked, pay now"}).json()
    r2 = c.post("/stall", data={"sid": r1["sid"], "text": "Pay to scam.desk@okaxis"}).json()
    assert r1["reply"] and r2["sid"] == r1["sid"] and any(i["value"] == "scam.desk@okaxis" for i in r2["intel"])
    assert c.post("/analyze", data={"text": "scam.desk@okaxis pay"}).json()["memory"]["exact"]   # stall intel was remembered
    assert c.delete("/memory").json()["memory"]["checks"] == 0


def _claims(text, intel=()):
    return tools.run("check_claims", {"text": text, "profile": {}, "intel": list(intel)})["flags"]


def test_claims_otp_request_and_mobile_caller_escalate():
    f = _claims("This is SBI customer care, please share the OTP now", [{"kind": "phone", "value": "+919876501234"}])
    texts = " | ".join(x["text"] for x in f if x["level"] == "warn")
    assert "OTP" in texts and "ordinary mobile number" in texts
    assert agent.run_agent(text="This is your bank calling you, share your OTP now")["verdict"] != "SAFE"


def test_claims_1930_is_not_a_bank_number_and_sbi_number_is_recognised():
    assert any("cyber crime helpline" in x["text"] for x in _claims("Canara Bank customer care 1930"))
    f = _claims("Call SBI on 1800 1234 for help")
    assert any("SBI publishes" in x["text"] and x["level"] == "info" for x in f)
    assert any("not in our verified list" in x["text"] for x in _claims("HDFC bank helpline 1800 1600"))


def test_claims_bankin_domain_is_context_not_escalation():
    f = _claims("SBI account update", [{"kind": "url", "value": "https://sbi.bank.in/x"}, {"kind": "url", "value": "https://sbi-kyc.example/x"}])
    assert [x["level"] for x in f] == ["info"] and "sbi-kyc.example" in f[0]["text"]
