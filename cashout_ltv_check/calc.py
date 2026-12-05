from datetime import date
from fractions import Fraction
from math import ceil
from typing import Any, Dict, List, Tuple

from .model import CASH_BACK_FLOOR, CASH_BACK_RATE, Finding, add_months, last_day, money

HUNDRED = Fraction(100)


def round_pct(raw: Fraction, mode: str) -> int:
    if mode == "truncate2_ceil":
        raw = Fraction(int((raw * 100) // 1), 100)
    return int(ceil(raw))


def ratios(loan: Dict[str, Any]) -> Dict[str, Tuple[Fraction, int]]:
    value = loan["appraised_value"]
    if loan["purpose"] == "purchase":
        value = min(value, loan["sales_price"])
    base = loan["first_lien_amount"] + loan["financed_mi"] + sum(loan["subs"], Fraction(0))
    first = loan["first_lien_amount"] + loan["financed_mi"]
    drawn = sum((h["drawn"] for h in loan["helocs"]), Fraction(0))
    lines = Fraction(0)
    for h in loan["helocs"]:
        used = h["line"] if h["modified_line"] is None else max(h["modified_line"], h["drawn"])
        lines += used
    nums = {"ltv": first, "cltv": base + drawn, "hcltv": base + lines}
    out: Dict[str, Tuple[Fraction, int]] = {}
    for k, n in nums.items():
        raw = HUNDRED * n / value
        out[k] = (raw, round_pct(raw, loan["rounding"]))
    return out


def highest(rounded: Dict[str, Tuple[Fraction, int]]) -> Tuple[str, int]:
    name = max(("ltv", "cltv", "hcltv"), key=lambda k: rounded[k][1])
    return name, rounded[name][1]


def clocks(loan: Dict[str, Any]) -> Tuple[List[Finding], List[Finding]]:
    errors: List[Finding] = []
    infos: List[Finding] = []
    if loan["purpose"] != "cashout":
        return errors, infos
    check = "cashout-clocks"
    exc = loan["exceptions"]
    lien = loan["lien"]
    exempt = (loan["agency"] == "fannie" and "co_owner_buyout" in exc) or (loan["agency"] == "freddie" and lien is not None and lien["is_heloc"])
    if lien is not None and lien["paid_off"] and not exempt:
        anchor: date = lien["note_date"]
        earliest = add_months(anchor, 12)
        if last_day(anchor):
            infos.append(Finding(check, "info", "first lien note date " + anchor.isoformat() + " is a month-end date; the 12-month date " + earliest.isoformat() + " uses calendar months"))
        if loan["note_date"] < earliest:
            errors.append(Finding(check, "error", "first lien note date " + anchor.isoformat() + " is under 12 months before note_date " + loan["note_date"].isoformat() + "; earliest " + earliest.isoformat()))
    if not ({"inheritance", "legal_award", "delayed_financing"} & set(exc)):
        end_name = "disbursement_date" if loan["agency"] == "fannie" else "note_date"
        end = loan[end_name]
        six = add_months(loan["title_since"], 6)
        if end < six:
            errors.append(Finding(check, "error", "title held since " + loan["title_since"].isoformat() + "; six months end " + six.isoformat() + ", after " + end_name + " " + end.isoformat() + " (" + loan["agency"] + ")"))
    return errors, infos


def extras(loan: Dict[str, Any]) -> List[Finding]:
    out: List[Finding] = []
    check = "delayed-financing-and-cashback"
    df = loan["delayed"]
    if df is not None:
        limit_date = add_months(df["purchase_date"], 6)
        if loan["disbursement_date"] > limit_date:
            out.append(Finding(check, "error", "purchase_date " + df["purchase_date"].isoformat() + " is more than six months before disbursement_date " + loan["disbursement_date"].isoformat() + "; latest " + limit_date.isoformat()))
        cap = df["investment"] + df["costs"]
        if loan["first_lien_amount"] > cap:
            out.append(Finding(check, "error", "first_lien_amount " + money(loan["first_lien_amount"]) + " is above documented investment plus financed costs " + money(cap)))
    if loan["cash_back"] is not None:
        limit = max(CASH_BACK_RATE * loan["first_lien_amount"], CASH_BACK_FLOOR)
        if loan["cash_back"] > limit:
            out.append(Finding(check, "error", "cash_back " + money(loan["cash_back"]) + " is above the limit " + money(limit)))
    return out
