# Engineered by uncoalesced
"""Regulator-backed facts used by check_claims. Only things checked against RBI/TRAI/bank primary pages are encoded;
everything else says 'confirm on the bank's own site'. Do not paste chatbot-sourced number lists here: one wrong entry in a
fraud tool is worse than none. Facts and sources reviewed 2026-12-04; re-check before relying on dates."""

SRC = {
    "rbi_1600": "RBI direction on 1600xx/140xx series (Jan 2025) and TRAI direction of 19 Nov 2025 (phased: banks from 1 Jan 2026)",
    "rbi_bankin": "RBI circular of 22 Apr 2025: banks to migrate to .bank.in by 31 Oct 2025",
    "sbi": "SBI contact page, sbi.co.in/web/customer-care/contact-centre",
    "ncrp": "I4C: national cyber crime helpline 1930, portal cybercrime.gov.in",
}
# SBI toll-free numbers as published on SBI's own contact page (digits only).
SBI_TOLL_FREE = {"18001234", "18002100", "1800112211", "18004253800", "1800111109"}
OFFICIAL_SUFFIXES = (".bank.in", ".fin.in", ".gov.in", ".nic.in")
