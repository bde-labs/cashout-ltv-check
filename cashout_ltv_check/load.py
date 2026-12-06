import json
from decimal import Decimal, DecimalException
from fractions import Fraction
from typing import Any, Dict, List, Sequence

from .model import (AGENCIES, AMORTIZATIONS, EXCEPTIONS, MAX_ITEMS, OCCUPANCIES, PURPOSES, ROUNDINGS, InputError, parse_date)

BIG = Decimal(10) ** 10


def read_text(raw: bytes, limit: int) -> str:
    if len(raw) > limit:
        raise InputError("larger than " + str(limit) + " bytes")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")


def bad(where: str, why: str) -> InputError:
    return InputError(where + ": " + why)


def parse_json(text: str) -> Any:
    try:
        return json.loads(text, parse_float=Decimal)
    except (ValueError, RecursionError, DecimalException):
        raise InputError("invalid JSON")


def obj(v: Any, where: str, required: Sequence[str], optional: Sequence[str] = ()) -> Dict[str, Any]:
    if not isinstance(v, dict):
        raise bad(where, "must be an object")
    for k in required:
        if k not in v:
            raise bad(where, "missing key " + k)
    for k in v:
        if k not in required and k not in optional:
            raise bad(where, "unknown key " + str(k)[:40])
    return dict(v)


def items(v: Any, where: str) -> List[Any]:
    if not isinstance(v, list):
        raise bad(where, "must be a list")
    if len(v) > MAX_ITEMS:
        raise bad(where, "more than " + str(MAX_ITEMS) + " items")
    return v


def number(v: Any, where: str, places: int = 2, positive: bool = False) -> Fraction:
    if isinstance(v, bool) or not isinstance(v, (int, Decimal, str)):
        raise bad(where, "must be a number")
    if isinstance(v, str) and (v == "" or not v.isascii() or "_" in v or v != v.strip()):
        raise bad(where, "must be a number")
    try:
        d = Decimal(v)
    except DecimalException:
        raise bad(where, "must be a number")
    if not d.is_finite():
        raise bad(where, "must be a number")
    if int(d.as_tuple().exponent) < -places:
        raise bad(where, "more than " + str(places) + " decimal places")
    if d.copy_abs() > BIG:
        raise bad(where, "above 10^10")
    if d < 0:
        raise bad(where, "must not be negative")
    if positive and d == 0:
        raise bad(where, "must be above 0")
    return Fraction(0) if d == 0 else Fraction(d)


def choice(v: Any, where: str, allowed: Sequence[str]) -> str:
    if not isinstance(v, str) or v not in allowed:
        raise bad(where, "must be one of " + ", ".join(allowed))
    return v


def whole(v: Any, where: str, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < low or v > high:
        raise bad(where, "must be a whole number from " + str(low) + " to " + str(high))
    return v


def flag(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise bad(where, "must be true or false")
    return v


def load_caps(text: str) -> Dict[str, Any]:
    top = obj(parse_json(text), "caps", ("effective", "source", "rows"))
    src = top["source"]
    if not isinstance(src, str) or src == "" or len(src) > 200 or not src.isascii() or not src.isprintable():
        raise bad("caps.source", "must be short printable ASCII text")
    rows = items(top["rows"], "caps.rows")
    if not rows:
        raise bad("caps.rows", "must not be empty")
    out: List[Dict[str, Any]] = []
    for i, raw in enumerate(rows):
        w = "caps.rows[" + str(i) + "]"
        r = obj(raw, w, ("occupancy", "purpose", "units_min", "units_max", "amortization", "max_pct"))
        choice(r["occupancy"], w + ".occupancy", OCCUPANCIES)
        choice(r["purpose"], w + ".purpose", PURPOSES)
        choice(r["amortization"], w + ".amortization", AMORTIZATIONS + ("any",))
        whole(r["units_min"], w + ".units_min", 1, 4)
        whole(r["units_max"], w + ".units_max", 1, 4)
        whole(r["max_pct"], w + ".max_pct", 1, 100)
        if r["units_min"] > r["units_max"]:
            raise bad(w, "units_min is above units_max")
        out.append(r)
    return {"effective": parse_date(top["effective"], "caps.effective"), "source": src, "rows": out}


def load_loan(text: str, caps: Dict[str, Any]) -> Dict[str, Any]:
    required = ("agency", "rounding", "occupancy", "units", "amortization", "purpose", "application_date", "appraised_value", "first_lien_amount", "title_since", "note_date", "disbursement_date", "stated")
    optional = ("sales_price", "financed_mi", "helocs", "closed_end_subs", "existing_first_lien", "exceptions", "delayed_financing", "cash_back")
    top = obj(parse_json(text), "file", required, optional)
    loan: Dict[str, Any] = {}
    loan["agency"] = choice(top["agency"], "agency", AGENCIES)
    loan["rounding"] = choice(top["rounding"], "rounding", ROUNDINGS)
    loan["occupancy"] = choice(top["occupancy"], "occupancy", OCCUPANCIES)
    loan["units"] = whole(top["units"], "units", 1, 4)
    loan["amortization"] = choice(top["amortization"], "amortization", AMORTIZATIONS)
    loan["purpose"] = choice(top["purpose"], "purpose", PURPOSES)
    for k in ("application_date", "title_since", "note_date", "disbursement_date"):
        loan[k] = parse_date(top[k], k)
    loan["appraised_value"] = number(top["appraised_value"], "appraised_value", positive=True)
    loan["first_lien_amount"] = number(top["first_lien_amount"], "first_lien_amount", positive=True)
    loan["financed_mi"] = number(top.get("financed_mi", 0), "financed_mi")
    price = top.get("sales_price")
    loan["sales_price"] = None if price is None else number(price, "sales_price", positive=True)
    if loan["purpose"] == "purchase" and loan["sales_price"] is None:
        raise bad("sales_price", "is required for a purchase")
    loan["helocs"] = []
    for i, raw in enumerate(items(top.get("helocs", []), "helocs")):
        w = "helocs[" + str(i) + "]"
        h = obj(raw, w, ("line", "drawn"), ("modified_line",))
        line = number(h["line"], w + ".line", positive=True)
        drawn = number(h["drawn"], w + ".drawn")
        if drawn > line:
            raise bad(w, "drawn is above the line")
        mod = h.get("modified_line")
        loan["helocs"].append({"line": line, "drawn": drawn, "modified_line": None if mod is None else number(mod, w + ".modified_line", positive=True)})
    loan["subs"] = []
    for i, raw in enumerate(items(top.get("closed_end_subs", []), "closed_end_subs")):
        w = "closed_end_subs[" + str(i) + "]"
        loan["subs"].append(number(obj(raw, w, ("upb",))["upb"], w + ".upb"))
    lien = top.get("existing_first_lien")
    loan["lien"] = None
    if lien is not None:
        lo = obj(lien, "existing_first_lien", ("note_date", "paid_off", "is_heloc"))
        loan["lien"] = {"note_date": parse_date(lo["note_date"], "existing_first_lien.note_date"), "paid_off": flag(lo["paid_off"], "existing_first_lien.paid_off"), "is_heloc": flag(lo["is_heloc"], "existing_first_lien.is_heloc")}
        if loan["lien"]["note_date"] > loan["note_date"]:
            raise bad("existing_first_lien", "note_date is after the new note_date")
    exc = items(top.get("exceptions", []), "exceptions")
    loan["exceptions"] = [choice(e, "exceptions", EXCEPTIONS) for e in exc]
    if len(set(loan["exceptions"])) != len(loan["exceptions"]):
        raise bad("exceptions", "duplicate entry")
    df = top.get("delayed_financing")
    loan["delayed"] = None
    if ("delayed_financing" in loan["exceptions"]) != (df is not None):
        raise bad("delayed_financing", "must be present exactly when the delayed_financing exception is listed")
    if df is not None:
        if loan["agency"] != "fannie" or loan["purpose"] != "cashout":
            raise bad("delayed_financing", "applies to fannie cashout loans only")
        do = obj(df, "delayed_financing", ("purchase_date", "documented_investment", "financed_costs"))
        loan["delayed"] = {"purchase_date": parse_date(do["purchase_date"], "delayed_financing.purchase_date"), "investment": number(do["documented_investment"], "delayed_financing.documented_investment"), "costs": number(do["financed_costs"], "delayed_financing.financed_costs")}
        if loan["delayed"]["purchase_date"] > loan["disbursement_date"]:
            raise bad("delayed_financing", "purchase_date is after disbursement_date")
    cb = top.get("cash_back")
    loan["cash_back"] = None if cb is None else number(cb, "cash_back")
    if loan["cash_back"] is not None and loan["purpose"] != "lcor":
        raise bad("cash_back", "applies to lcor only")
    if loan["application_date"] > loan["note_date"]:
        raise bad("note_date", "is before application_date")
    if loan["disbursement_date"] < loan["note_date"]:
        raise bad("disbursement_date", "is before note_date")
    if loan["purpose"] == "purchase":
        if loan["title_since"] > loan["disbursement_date"]:
            raise bad("title_since", "is after disbursement_date")
    elif loan["title_since"] > loan["note_date"]:
        raise bad("title_since", "is after note_date")
    st = obj(top["stated"], "stated", ("ltv", "cltv", "hcltv", "cap_pct", "eligible"))
    loan["stated"] = {k: number(st[k], "stated." + k, places=4) for k in ("ltv", "cltv", "hcltv", "cap_pct")}
    loan["stated"]["eligible"] = flag(st["eligible"], "stated.eligible")
    if caps["effective"] > loan["application_date"]:
        raise bad("caps", "effective date " + caps["effective"].isoformat() + " is after application_date")
    loan["cap"] = cap_row(loan, caps)
    return loan


def cap_row(loan: Dict[str, Any], caps: Dict[str, Any]) -> Dict[str, Any]:
    hits = [r for r in caps["rows"] if r["occupancy"] == loan["occupancy"] and r["purpose"] == loan["purpose"] and r["units_min"] <= loan["units"] <= r["units_max"] and r["amortization"] in (loan["amortization"], "any")]
    if not hits:
        raise bad("caps", "no cap row matches this loan")
    if len(hits) > 1:
        raise bad("caps", "more than one cap row matches this loan")
    return hits[0]
