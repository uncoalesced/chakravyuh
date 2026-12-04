# Engineered by uncoalesced
"""Submission-ready summary for a person to review and file themselves (nothing is filed automatically)."""
from datetime import datetime

from chakravyuh.report import IST, classify


def build_report_from_text(text: str, intel: list, scam_type: str = "") -> dict:
    return {
        "schema": "shield.report/v1",
        "generated_at": datetime.now(IST).isoformat(timespec="seconds"),
        "scam_type": scam_type if scam_type and scam_type != "unclassified" else classify(text),
        "intel": intel,
        "for_manual_submission": {
            "channels": ["National Cyber Crime Reporting Portal (cybercrime.gov.in) / helpline 1930",
                         "Chakshu on Sanchar Saathi (sancharsaathi.gov.in)"],
            "chakshu_numbers": [i["value"] for i in intel if i["kind"] == "phone"],
            "note": "Prepared for a person to review and submit. Identifiers are format-checked only; "
                    "nothing here is verified as real or confirmed as fraudulent."},
    }
