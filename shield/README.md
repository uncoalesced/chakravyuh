# Fraud Shield (starter kit)

Paste or upload anything suspicious (message, screenshot, voice note, call recording, payee) and get a verdict, risk signals,
what to do now, deterministic captured identifiers (via `chakravyuh.extract`) and a report to submit manually.
It is an agent, not a one-shot classifier: a local SQLite **memory** (same UPI/phone/link seen before, similar scripts), a **profile**
of the protected person (their real banks, utilities, saved contacts, safe-word hint), deterministic **tools**, a visible **trace**, and
**Stall it for me** (the Chakravyuh persona replies to the scammer while payee details are captured). Code overrides the model when
memory or the profile gives grounded evidence. With no key or on any model error it falls through the provider chain to an offline check.

## Models (env vars, keys never in the repo)
| Var | Meaning |
|---|---|
| `OPENAI_API_KEY`, `OPENAI_MODEL` (default `gpt-6-luna`) | GPT-6 Luna: text + image, tool calling. No audio |
| `NVIDIA_API_KEY`, `NIM_MODEL`, `NIM_BASE_URL`, `NIM_VISION=1` | NVIDIA NIM (OpenAI-compatible). Default model `nvidia/nemotron-3-ultra-550b-a55b` |
| `SHIELD_PROVIDER` | `auto` (OpenAI first, NIM fallback) or `nim` |
| `GEMINI_API_KEY` | audio transcription and OCR when no vision model is set |

## Run
```
pip install -e ".[dev]" google-genai uvicorn python-multipart fastapi
$env:GEMINI_API_KEY="..."         # key from aistudio.google.com
uvicorn shield.app:app --host 0.0.0.0 --port 8080
```
Open http://localhost:8080 (phone on same Wi-Fi: http://<laptop-ip>:8080). Model: `SHIELD_MODEL` (default `gemini-2.5-flash`).
Tests (no network): `pytest shield/tests`.

## Layout
| File | Role |
|---|---|
| `modules.py` | one prompt per kind of input (`message`, `call`, `voice_clone`, `payee`). Add a module = add a dict entry |
| `engine.py` | `analyze(text, file, module, lang)`: Gemini structured output (`Verdict`) + extract merge + offline fallback |
| `report.py` | `shield.report/v1` for 1930 / Chakshu, prepared for a person to submit |
| `app.py` | FastAPI: `/`, `/modules`, `/samples` (from `corpus/`), `/analyze` |
| `web/index.html` | single-file mobile UI, EN/HI/KN, no build step |

## Hackathon day (PromptWars x Quad, 3 h build)
1. Briefing: write the problem in one sentence + the user it protects (grandparent, rural borrower, shop owner).
2. Map it to a module (edit its prompt, or add one). Everything else already works end to end. Hit the demo path first.
3. One hero flow, polished. Vernacular + voice-friendly beats feature count.
4. Last 30 min: expose a link for Hack2Skill (`cloudflared tunnel --url http://localhost:8080`), record a 60 s fallback capture, seed 3 demo inputs.
5. Pitch: cited stat (`docs/PROBLEM.md`), live demo, who it reaches and how, honest limits. Say in one line that the starter scaffolding and
   the identifier extractor come from the Chakravyuh project and the product was built that day.

## Claims (docs/GUARDRAILS.md)
Risk signals, never "verified" or "confirmed fraud". No deepfake-detector claim: voice/face impersonation is handled with verification steps
(callback on the saved number, family safe-word, never pay on the call). Synthetic data and fictional organisations only in demos.
