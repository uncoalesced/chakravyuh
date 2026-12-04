# Engineered by uncoalesced
"""Fraud Shield web app. Run: uvicorn shield.app:app --host 0.0.0.0 --port 8080
Keys (all optional, env only): OPENAI_API_KEY (GPT-6 Luna), NVIDIA_API_KEY (NIM), GEMINI_API_KEY (audio/OCR)."""
import json
import pathlib
import time
import uuid
from dataclasses import asdict
from typing import Optional

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from chakravyuh.fsm import PersonaFSM
from shield import memory
from shield.agent import run_agent
from shield.modules import LANGS, MODULES
from shield.providers import reasoners

ROOT = pathlib.Path(__file__).parents[1]
WEB = pathlib.Path(__file__).parent / "web"
MAX_UPLOAD = 15 * 1024 * 1024   # shortcut: inline upload only (no chunked/File API); add if you need long audio
app = FastAPI(title="Fraud Shield")
_stalls = {}                    # session id -> PersonaFSM (in-memory, demo scale)


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/mark.svg")
def mark():
    return FileResponse(WEB / "mark.svg", media_type="image/svg+xml")


@app.get("/modules")
def modules():
    rs = reasoners()
    return {"modules": {k: v["title"] for k, v in MODULES.items()}, "langs": LANGS,
            "providers": [r.name for r in rs] or ["offline"], "memory": memory.stats(), "profile": memory.get_profile()}


@app.get("/samples")
def samples():
    """Synthetic scammer scripts from corpus/, flattened to one text each: ready demo inputs."""
    out = []
    for p in sorted((ROOT / "corpus").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        out.append({"id": d["id"], "title": d["title"], "text": " ".join(t["text"] for t in d["turns"])})
    return out


@app.put("/profile")
def put_profile(p: dict = Body(...)):
    return memory.set_profile(p)


@app.delete("/memory")
def wipe():
    memory.forget_all()
    return {"ok": True, "memory": memory.stats()}


@app.post("/analyze")
async def analyze_endpoint(module: str = Form("message"), lang: str = Form("en"),
                           text: Optional[str] = Form(None), file: Optional[UploadFile] = File(None)):
    blob = None
    if file is not None and file.filename:
        data = await file.read()
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "file too large (15 MB max)")
        blob = (data, file.content_type or "application/octet-stream")
    try:
        return run_agent(text=(text or "").strip() or None, file=blob, module=module, lang=lang)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/stall")
def stall(sid: str = Form(""), text: str = Form(...)):
    """'Stall it for me': the Chakravyuh persona replies to the scammer's text; new payee details go into memory."""
    sid = sid or uuid.uuid4().hex[:8]
    if sid not in _stalls:
        lang = memory.get_profile().get("lang", "en")
        rs = reasoners()
        llm = (lambda system, hist: rs[0].chat([{"role": "system", "content": system}, *hist], max_tokens=120)["content"]) if rs else None
        _stalls[sid] = PersonaFSM(lang=lang if lang in ("en", "hi") else "en", llm=llm)
    fsm = _stalls[sid]
    r = fsm.on_scammer_turn(text, time.monotonic())
    new = [asdict(i) for i in r.new_intel]
    if new:
        memory.remember(text, "stall", "SUSPICIOUS", "", "", new, label="stalled conversation")
    return {"sid": sid, "reply": r.text, "state": r.state, "end_call": r.end_call, "new_intel": new,
            "intel": [asdict(i) for i in fsm.extractor.all], "memory": memory.stats()}
