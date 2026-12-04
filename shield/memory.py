# Engineered by uncoalesced
"""Local SQLite memory: protected-person profile + every check ever made. recall() is what a stateless chatbot cannot do:
exact identifier hits (same UPI/phone/link seen before) and similar-script hits. Third-party identifiers stay local and
deletable (docs/GUARDRAILS.md s6). ponytail: similarity is bag-of-words cosine; swap for embeddings if recall is weak."""
import json
import math
import os
import pathlib
import re
import sqlite3
import time
from collections import Counter

ROOT = pathlib.Path(__file__).parents[1]
_STOP = set("the a an and or to of in on is are was be you your i we it this that for with at by from as not do "
            "na hai ka ki ke ko se me main aap sir".split())


def _db():
    path = os.environ.get("SHIELD_DB") or str(ROOT / "shield.db")
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.executescript("""
      CREATE TABLE IF NOT EXISTS profile(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS evidence(id INTEGER PRIMARY KEY, ts REAL, module TEXT, text TEXT, verdict TEXT,
                                          scam_type TEXT, impersonating TEXT, seeded INTEGER DEFAULT 0, label TEXT DEFAULT '');
      CREATE TABLE IF NOT EXISTS identifier(evidence_id INTEGER, kind TEXT, value TEXT);
      CREATE INDEX IF NOT EXISTS ix_ident ON identifier(value);""")
    return c


def _vec(text):
    toks = [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP and len(t) > 2]
    return Counter(toks + [a + "_" + b for a, b in zip(toks, toks[1:])])


def _cos(a, b):
    num = sum(a[k] * b[k] for k in a.keys() & b.keys())
    den = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return num / den if den else 0.0


def remember(text, module, verdict, scam_type, impersonating, intel, seeded=False, label=""):
    """Store one check and its identifiers; returns the evidence id."""
    c = _db()
    with c:
        cur = c.execute("INSERT INTO evidence(ts,module,text,verdict,scam_type,impersonating,seeded,label) VALUES(?,?,?,?,?,?,?,?)",
                        (time.time(), module, text, verdict, scam_type, impersonating, int(seeded), label))
        c.executemany("INSERT INTO identifier VALUES(?,?,?)", [(cur.lastrowid, i["kind"], i["value"]) for i in intel])
    c.close()
    return cur.lastrowid


def recall(text, intel, exclude_id=None, min_sim=0.35):
    """-> {"exact": [{kind,value,times,seen_in,prior_verdicts}], "similar": [{label,verdict,scam_type,sim,reference}]}"""
    exact, similar = [], []
    c = _db()
    for i in intel:
        rows = c.execute("SELECT e.verdict, e.scam_type, e.label FROM identifier d JOIN evidence e ON e.id=d.evidence_id "
                         "WHERE d.value=? AND e.id IS NOT ?", (i["value"], exclude_id)).fetchall()
        if rows:
            exact.append({"kind": i["kind"], "value": i["value"], "times": len(rows),
                          "seen_in": sorted({r["label"] or r["scam_type"] or "earlier check" for r in rows}),
                          "prior_verdicts": sorted({r["verdict"] for r in rows if r["verdict"]})})
    q = _vec(text)
    for r in c.execute("SELECT id, text, verdict, scam_type, label, seeded FROM evidence WHERE id IS NOT ?", (exclude_id,)):
        s = _cos(q, _vec(r["text"]))
        if s >= min_sim:
            similar.append({"label": r["label"] or r["scam_type"] or f"check #{r['id']}", "verdict": r["verdict"],
                            "scam_type": r["scam_type"], "sim": round(s, 2), "reference": bool(r["seeded"])})
    c.close()
    similar.sort(key=lambda x: -x["sim"])
    return {"exact": exact, "similar": similar[:3]}


def stats():
    c = _db()
    out = {"checks": c.execute("SELECT COUNT(*) FROM evidence WHERE seeded=0").fetchone()[0],
           "reference_scripts": c.execute("SELECT COUNT(*) FROM evidence WHERE seeded=1").fetchone()[0],
           "identifiers": c.execute("SELECT COUNT(DISTINCT value) FROM identifier").fetchone()[0]}
    c.close()
    return out


def seed_from_corpus():
    """Load the synthetic corpus once as labelled reference scripts so recall fires on the first demo run."""
    from dataclasses import asdict
    from chakravyuh.extract import extract
    c = _db()
    done = c.execute("SELECT 1 FROM evidence WHERE seeded=1 LIMIT 1").fetchone()
    c.close()
    if done:
        return
    for p in sorted((ROOT / "corpus").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        text = " ".join(t["text"] for t in d["turns"])
        remember(text, "reference", "SCAM", d["id"], "", [asdict(i) for i in extract(text)], seeded=True,
                 label=f"reference script: {d['title']}")


def get_profile():
    c = _db()
    r = c.execute("SELECT data FROM profile WHERE id=1").fetchone()
    c.close()
    return json.loads(r["data"]) if r else {}


def set_profile(p: dict):
    c = _db()
    with c:
        c.execute("INSERT INTO profile(id,data) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                  (json.dumps(p, ensure_ascii=False),))
    c.close()
    return p


def forget_all():
    c = _db()
    with c:
        c.executescript("DELETE FROM identifier; DELETE FROM evidence; DELETE FROM profile;")
    c.close()
