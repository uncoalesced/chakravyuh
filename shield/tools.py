# Engineered by uncoalesced
"""Deterministic tools the agent can call. They ground the model: identifiers, memory hits, profile checks and URL heuristics
come from code, not from the LLM. Each tool takes the case context ctx = {"text", "intel", "profile"} plus model args."""
import re
from dataclasses import asdict
from urllib.parse import urlparse

from chakravyuh.extract import extract
from shield import memory

_SHORTENERS = {"bit.ly", "tinyurl.com", "cutt.ly", "rb.gy", "is.gd", "t.co", "ngrok-free.app", "page.link"}
_RISKY_TLD = {"xyz", "top", "icu", "click", "buzz", "live", "vip", "work", "cfd", "sbs"}
_BAIT = re.compile(r"kyc|verify|update|refund|reward|claim|support|secure|login|bank|pay|gov", re.I)
_BANKS = ["sbi", "hdfc", "icici", "axis", "kotak", "pnb", "canara", "bank of baroda", "union bank", "idfc", "yes bank",
          "indusind", "greenfield"]
_UTIL = {"electricity": r"electric|power board|bijli|meter", "gas": r"\bgas\b|lpg|cylinder", "water": r"water board|water bill",
         "broadband": r"broadband|wifi|fiber|fibre"}
_FAMILY = re.compile(r"\b(son|beta|daughter|beti|papa|dad|father|mummy|mom|mother|brother|bhai|sister|didi|uncle|boss)\b", re.I)


def _last10(s):
    return re.sub(r"\D", "", s)[-10:]


def extract_ids(ctx, **_):
    return [asdict(i) for i in extract(ctx["text"])]


def recall_similar(ctx, **_):
    return memory.recall(ctx["text"], ctx["intel"], exclude_id=ctx.get("exclude_id"))


def check_urls(ctx, **_):
    out = []
    for i in ctx["intel"]:
        if i["kind"] not in ("url", "apk"):
            continue
        u = i["value"] if "://" in i["value"] else "http://" + i["value"]
        host = (urlparse(u).hostname or "").lower()
        flags = []
        if i["kind"] == "apk" or u.lower().split("?")[0].endswith(".apk"):
            flags.append("links to an Android app file (.apk): sideloaded apps are a common way to steal OTPs")
        if host in _SHORTENERS:
            flags.append("URL shortener hides the real destination")
        if host.startswith("xn--") or ".xn--" in host:
            flags.append("punycode host: can imitate another site")
        if re.fullmatch(r"[\d.]+", host):
            flags.append("raw IP address instead of a domain")
        if host.rsplit(".", 1)[-1] in _RISKY_TLD:
            flags.append("domain ending often used by throwaway scam sites")
        if host.count("-") >= 2 or (_BAIT.search(host) and "-" in host):
            flags.append("hyphenated bait-word domain (kyc/verify/update style)")
        out.append({"url": i["value"], "host": host, "flags": flags})
    return out


def check_profile(ctx, **_):
    p, t = ctx.get("profile") or {}, ctx["text"].lower()
    flags = []
    banks = [b.lower() for b in p.get("banks", [])]
    named = [b for b in _BANKS if b in t]
    if banks and named and not any(b in n or n in b for b in banks for n in named):
        flags.append({"level": "warn", "text": f"Message names {', '.join(n.upper() if len(n) <= 5 else n.title() for n in named)}, but your saved banks are {', '.join(p['banks'])}"})
    utils = [u.lower() for u in p.get("utilities", [])]
    for u, rx in _UTIL.items():
        if utils and re.search(rx, t) and u not in utils:
            flags.append({"level": "warn", "text": f"Mentions a {u} bill/connection, which is not among your saved utilities"})
    contacts = {_last10(c.get("number", "")): c for c in p.get("contacts", []) if c.get("number")}
    nums = [_last10(i["value"]) for i in ctx["intel"] if i["kind"] == "phone"]
    for n in nums:
        if n in contacts:
            flags.append({"level": "info", "text": f"Number matches your saved contact {contacts[n].get('name', '')}"})
    if _FAMILY.search(t) and contacts and not any(n in contacts for n in nums):
        flags.append({"level": "warn", "text": "Claims to be someone you know, but no number here matches your saved contacts: call the saved number to check"})
    if p.get("safeword_hint"):
        flags.append({"level": "info", "text": f"Ask for your family safe-word (hint: {p['safeword_hint']}) before doing anything"})
    return {"profile_set": bool(p), "flags": flags}


_BANKISH = re.compile(r"\bbank\b|\bkyc\b|account|debit card|credit card|customer care|\bsbi\b|hdfc|icici|axis|kotak|pnb|canara|\bupi\b", re.I)
_CALLER = re.compile(r"calling from|call(?:ing)? you|this is .{0,40}(?:bank|branch|care|officer|manager)|helpline", re.I)
_OTP = re.compile(r"(?:share|send|tell|give|read|bata\w*)\W+(?:\w+\W+){0,4}(?:otp|pin|cvv)|(?:otp|pin|cvv)\W+(?:\w+\W+){0,4}(?:share|send|tell|give)", re.I)
_SERVICE_NO = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?(1800(?:[\s-]?\d){4,8}|1860(?:[\s-]?\d){4,8}|1600(?:[\s-]?\d){5,8}|140\d{7,8}|1930)(?!\d)")


def check_claims(ctx, **_):
    """Rule checks against regulator guidance (shield/knowledge.py). level 'warn' escalates the verdict, 'info' is context only."""
    from shield.knowledge import OFFICIAL_SUFFIXES, SBI_TOLL_FREE, SRC
    t = ctx["text"]
    bank = bool(_BANKISH.search(t))
    flags = []
    if bank and _OTP.search(t):
        flags.append({"level": "warn", "text": "Asks you to share an OTP/PIN/CVV. A real bank or RBI-regulated entity never asks for these, on a call, SMS or link"})
    mobiles = [i["value"] for i in ctx["intel"] if i["kind"] == "phone"]
    if bank and mobiles and _CALLER.search(t):
        flags.append({"level": "warn", "text": f"Presents as a bank/care desk but uses an ordinary mobile number ({mobiles[0]}). "
                      f"RBI directs regulated entities to call for service/transactions only from 1600xx numbers (promotions from 140xx); verify on the bank's own site. [{SRC['rbi_1600']}]"})
    for m in _SERVICE_NO.finditer(t):
        d = re.sub(r"\D", "", m.group(1))
        if d == "1930":
            if bank and re.search(r"bank.{0,40}1930|1930.{0,40}bank", t, re.I | re.S):
                flags.append({"level": "warn", "text": f"1930 is the national cyber crime helpline, not a bank's customer-care number [{SRC['ncrp']}]"})
        elif d in SBI_TOLL_FREE:
            flags.append({"level": "info", "text": f"{m.group(1).strip()} is a number SBI publishes on its own contact page [{SRC['sbi']}]"})
        elif d.startswith("1600") or d.startswith("140"):
            flags.append({"level": "info", "text": f"{m.group(1).strip()} is in the series RBI/TRAI reserved for regulated entities' calls; spoof checks still apply, so call back via the bank's official site [{SRC['rbi_1600']}]"})
        else:
            flags.append({"level": "info", "text": f"{m.group(1).strip()} is not in our verified list. Get the bank's number from its official site or app, never from a message or a search result"})
    for i in ctx["intel"]:
        if i["kind"] in ("url", "apk") and bank:
            host = (urlparse(i["value"] if "://" in i["value"] else "http://" + i["value"]).hostname or "").lower()
            if host and not host.endswith(OFFICIAL_SUFFIXES):
                flags.append({"level": "info", "text": f"{host} is not on bank.in/fin.in. RBI required banks to move to .bank.in by 31 Oct 2025 (some older bank domains still work), so check the bank's site directly [{SRC['rbi_bankin']}]"})
    return {"flags": flags}


def draft_family_alert(ctx, summary="", **_):
    h = (ctx.get("profile") or {}).get("helper", {})
    who = h.get("name") or "family"
    ids = ", ".join(i["value"] for i in ctx["intel"][:3]) or "none captured"
    return {"to": h.get("number", ""), "message":
            f"Hi {who}, I got a suspicious message/call. {summary or 'It looks like a scam.'} Details: {ids}. "
            "I have not paid or shared anything. Please call me before I do anything. (Draft: send it yourself.)"}


TOOLS = {"extract_ids": extract_ids, "recall_similar": recall_similar, "check_urls": check_urls,
         "check_profile": check_profile, "check_claims": check_claims, "draft_family_alert": draft_family_alert}

_NOARGS = {"type": "object", "properties": {}}
SCHEMAS = [
    {"name": "extract_ids", "description": "Extract UPI ids, bank accounts, IFSC codes, phone numbers and links from the input (format-checked).", "parameters": _NOARGS},
    {"name": "recall_similar", "description": "Look up the local memory: have these identifiers or a similar script been seen in earlier checks?", "parameters": _NOARGS},
    {"name": "check_urls", "description": "Heuristic risk flags for each link/APK in the input.", "parameters": _NOARGS},
    {"name": "check_profile", "description": "Compare the input with the protected person's profile (their banks, utilities, saved contacts, safe-word).", "parameters": _NOARGS},
    {"name": "check_claims", "description": "Check the input against RBI/TRAI guidance: OTP/PIN requests, bank claims from ordinary mobile numbers, 1600/140 series, bank.in domains, fake helpline numbers.", "parameters": _NOARGS},
    {"name": "draft_family_alert", "description": "Draft a short message the user can send to their trusted helper. Only call when the verdict is SUSPICIOUS or SCAM.",
     "parameters": {"type": "object", "properties": {"summary": {"type": "string", "description": "one sentence on what happened"}}}},
]


def run(name, ctx, args=None):
    if name not in TOOLS:
        return {"error": f"unknown tool {name}"}
    return TOOLS[name](ctx, **(args or {}))
