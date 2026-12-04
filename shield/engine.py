# Engineered by uncoalesced
"""analyze() -> Verdict dict. Gemini does the judging; chakravyuh.extract adds deterministic identifiers on top
(so ids are never hallucinated); with no key or on any Gemini error an offline heuristic answers instead."""
import os
from dataclasses import asdict
from typing import Literal, Optional

from pydantic import BaseModel

from chakravyuh.extract import extract
from shield.modules import COMMON, LANGS, MODULES, OFFLINE_FLAGS
from shield.report import build_report_from_text

MODEL = os.environ.get("SHIELD_MODEL", "gemini-2.5-flash")


class Verdict(BaseModel):
    verdict: Literal["SAFE", "SUSPICIOUS", "SCAM"]
    scam_type: str
    confidence: Literal["low", "medium", "high"]
    why: str                      # one or two sentences, plain language
    impersonating: str            # who the sender pretends to be, or ""
    red_flags: list[str]
    what_to_do_now: list[str]
    what_not_to_do: list[str]
    transcript: str               # text/OCR/transcription of the input, used for id extraction


def _finish(v: dict, module: str, source: str) -> dict:
    """Merge deterministic intel and the submission-ready report; tag where the answer came from."""
    text = v.get("transcript", "")
    v["intel"] = [asdict(i) for i in extract(text)]
    v["report"] = build_report_from_text(text, v["intel"], v.get("scam_type", ""))
    v["module"], v["source"] = module, source
    return v


def offline(text: str, module: str = "message") -> dict:
    t = text.lower()
    flags = [f for words, f in OFFLINE_FLAGS.items() if any(w in t for w in words)]
    intel = extract(text)
    risky = any(i.kind in ("apk", "upi", "account") for i in intel)
    n = len(flags) + (2 if any(i.kind == "apk" for i in intel) else 1 if risky else 0)
    verdict = "SCAM" if n >= 3 else "SUSPICIOUS" if n >= 1 else "SAFE"
    return _finish({
        "verdict": verdict, "scam_type": "unclassified", "confidence": "low",
        "why": "Offline keyword check only (no AI model available). Treat as a rough signal.",
        "impersonating": "", "red_flags": flags or ["No obvious risk signals found"],
        "what_to_do_now": ["Do not pay or share OTP/PIN", "Call the organisation on its official number", "Ask a family member"],
        "what_not_to_do": ["Do not install apps from links", "Do not act under time pressure"],
        "transcript": text}, module, "offline")


def _gemini(text: Optional[str], file: Optional[tuple], module: str, lang: str) -> dict:
    from google import genai
    from google.genai import types
    parts = [f"{COMMON}\n\nTask: {MODULES[module]['prompt']}\nOutput language: {LANGS.get(lang, 'English')}."]
    if text:
        parts.append(f"Input:\n{text}")
    if file:
        parts.append(types.Part.from_bytes(data=file[0], mime_type=file[1]))
    r = genai.Client().models.generate_content(
        model=MODEL, contents=parts,
        config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=Verdict,
                                           temperature=0.2))
    return Verdict.model_validate_json(r.text).model_dump()


def analyze(text: Optional[str] = None, file: Optional[tuple] = None, module: str = "message", lang: str = "en") -> dict:
    """file = (bytes, mime_type). Never raises for model problems: falls back to offline() and says so."""
    if module not in MODULES:
        raise ValueError(f"unknown module {module!r}")
    if not (text or file):
        raise ValueError("nothing to analyse")
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        try:
            return _finish(_gemini(text, file, module, lang), module, "gemini")
        except Exception as e:  # network, quota, bad schema: keep the demo alive
            out = offline(text or "", module)
            out["why"] += f" (model unavailable: {type(e).__name__})"
            return out
    return offline(text or "", module)
