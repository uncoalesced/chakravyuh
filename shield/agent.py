# Engineered by uncoalesced
"""The agent: perceive -> ground with deterministic tools -> reason with memory + profile -> verdict, with a visible trace.
Works with no model at all (offline), with GPT-6 Luna or NVIDIA NIM (tool calling), and falls through the chain on any error.
Deterministic overrides are applied after the model: a payee seen before in a SCAM check can never be called SAFE."""
import json
import re
from typing import Optional

from shield import memory, tools
from shield.engine import Verdict, _finish, offline
from shield.modules import COMMON, LANGS, MODULES
from shield.providers import ProviderError, perceive, reasoners

MAX_STEPS = 4
MUST_CALL = ("recall_similar", "check_profile", "check_urls", "check_claims")
_RANK = {"SAFE": 0, "SUSPICIOUS": 1, "SCAM": 2}


def _profile_line(p):
    if not p:
        return "No profile saved: judge from the input alone."
    bits = [f"name {p.get('name', '?')}", f"language {p.get('lang', '?')}"]
    for k in ("banks", "utilities"):
        if p.get(k):
            bits.append(f"{k}: {', '.join(p[k])}")
    if p.get("contacts"):
        bits.append("saved contacts: " + ", ".join(f"{c.get('name')} ({c.get('relation', '')})" for c in p["contacts"]))
    return "Protected person: " + "; ".join(bits)


def _summ(name, r):
    if name == "extract_ids":
        return (f"{len(r)} identifier(s): " + ", ".join(f"{i['kind']}={i['value']}" for i in r[:4])) if r else "no identifiers"
    if name == "recall_similar":
        return f"{len(r['exact'])} identifier(s) seen before, {len(r['similar'])} similar script(s)"
    if name == "check_urls":
        return f"{len(r)} link(s), {sum(len(x['flags']) for x in r)} risk flag(s)"
    if name == "check_claims":
        return f"{len(r['flags'])} regulator-guidance flag(s)"
    if name == "check_profile":
        return f"{len(r['flags'])} profile flag(s)" if r["profile_set"] else "no profile saved"
    return "draft ready"


def _json(content):
    m = re.search(r"\{.*\}", content or "", re.S)
    return json.loads(m.group()) if m else {}


def _reason(rs, text, module, lang, ctx, trace, done):
    """Try each reasoner in order. Returns (verdict_dict, provider_name) or (None, None)."""
    sysmsg = (f"{COMMON}\n\nTask: {MODULES[module]['prompt']}\nOutput language: {LANGS.get(lang, 'English')}.\n"
              f"{_profile_line(ctx['profile'])}\n"
              f"Use the tools: you MUST call recall_similar, check_profile and check_claims, and check_urls if the input has a link, before answering. "
              f"Weigh their results. When finished reply with ONLY a JSON object with these fields: "
              f"{json.dumps(Verdict.model_json_schema()['properties'])}. In `transcript` put the input text verbatim.")
    for r in rs:
        msgs = [{"role": "system", "content": sysmsg}, {"role": "user", "content": f"Input:\n{text}"}]
        try:
            for _ in range(MAX_STEPS):
                out = r.chat(msgs, tools=tools.SCHEMAS)
                msgs.append(out["message"])
                if not out["tool_calls"]:
                    try:
                        v = Verdict.model_validate(_json(out["content"])).model_dump()
                    except Exception:
                        msgs.append({"role": "user", "content": "Reply again with ONLY the JSON object, all required fields."})
                        v = Verdict.model_validate(_json(r.chat(msgs)["content"])).model_dump()
                    trace.append({"kind": "model", "name": r.name, "summary": "verdict drafted"})
                    return v, r.name
                for c in out["tool_calls"]:
                    res = tools.run(c["name"], ctx, c["args"])
                    done[c["name"]] = res
                    trace.append({"kind": "tool", "name": c["name"], "by": r.name, "summary": _summ(c["name"], res)})
                    msgs.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(res, ensure_ascii=False)})
            raise ProviderError("tool loop did not finish")
        except (ProviderError, ValueError) as e:
            trace.append({"kind": "error", "name": r.name, "summary": str(e)[:200]})
    return None, None


def run_agent(text: Optional[str] = None, file: Optional[tuple] = None, module: str = "message", lang: str = "en",
              record: bool = True) -> dict:
    if module not in MODULES:
        raise ValueError(f"unknown module {module!r}")
    if not ((text or "").strip() or file):
        raise ValueError("nothing to analyse")
    trace, rs = [], reasoners()
    profile = memory.get_profile()
    memory.seed_from_corpus()

    if file:   # perceive: audio always via Gemini; images go to a vision reasoner when there is one, else Gemini OCR
        data, mime = file
        vision = next((r for r in rs if r.vision), None)
        try:
            if mime.startswith("image") and vision:
                got = vision.chat([{"role": "user", "content": "Transcribe all text in this image faithfully, including numbers, ids and links. Output only the text."}],
                                  images=[(data, mime)], max_tokens=700)["content"]
                trace.append({"kind": "perceive", "name": vision.name, "summary": "read the screenshot"})
            else:
                got = perceive(data, mime)
                trace.append({"kind": "perceive", "name": "gemini", "summary": "transcribed the upload"})
            text = f"{text or ''}\n{got}"
        except ProviderError as e:
            trace.append({"kind": "error", "name": "perceive", "summary": str(e)[:200]})
            if not (text or "").strip():
                raise ValueError(str(e))
    text = text.strip()

    ctx = {"text": text, "profile": profile, "intel": []}
    done = {"extract_ids": tools.run("extract_ids", ctx)}
    ctx["intel"] = done["extract_ids"]
    trace.append({"kind": "tool", "name": "extract_ids", "by": "code", "summary": _summ("extract_ids", done["extract_ids"])})

    v, source = _reason(rs, text, module, lang, ctx, trace, done) if rs else (None, None)
    if v is None:
        v, source = offline(text, module), "offline"
    for name in MUST_CALL:   # code fills in anything the model skipped, so context is always complete
        if name not in done:
            done[name] = tools.run(name, ctx)
            trace.append({"kind": "tool", "name": name, "by": "code", "summary": _summ(name, done[name])})

    mem, pflags, uflags = done["recall_similar"], done["check_profile"]["flags"], done["check_urls"]
    flags, verdict = list(v.get("red_flags", [])), v["verdict"]
    prior_scam = [e for e in mem["exact"] if "SCAM" in e["prior_verdicts"]]
    if prior_scam:
        e = prior_scam[0]
        flags.append(f"{e['kind'].upper()} {e['value']} appeared in {e['times']} earlier check(s) judged a scam ({'; '.join(e['seen_in'])})")
        verdict = "SCAM"
    for f in pflags:
        if f["level"] == "warn":
            flags.append("Profile mismatch: " + f["text"])
            verdict = max(verdict, "SUSPICIOUS", key=_RANK.get)
    cflags = done["check_claims"]["flags"]
    for f in cflags:
        if f["level"] == "warn":
            flags.append("Regulator guidance: " + f["text"])
            verdict = max(verdict, "SUSPICIOUS", key=_RANK.get)
    for u in uflags:
        flags +=[f"{u['host']}: {x}" for x in u["flags"]]
        if u["flags"]:
            verdict = max(verdict, "SUSPICIOUS", key=_RANK.get)
    if verdict != v["verdict"]:
        trace.append({"kind": "override", "name": "code", "summary": f"{v['verdict']} -> {verdict} (grounded evidence)"})
    v.update(verdict=verdict, red_flags=list(dict.fromkeys(flags)))
    if prior_scam:
        v["confidence"] = "high"
    v["transcript"] = v.get("transcript") or text

    out = _finish(v, module, source)
    out["memory"], out["profile_flags"], out["url_flags"], out["trace"] = mem, pflags, uflags, trace
    out["claim_flags"] = cflags
    out["family_alert"] = (done.get("draft_family_alert") or tools.run("draft_family_alert", ctx, {"summary": v["why"]})) \
        if verdict != "SAFE" else None
    if record:
        memory.remember(text, module, verdict, v.get("scam_type", ""), v.get("impersonating", ""), out["intel"])
    out["memory_stats"] = memory.stats()
    return out
