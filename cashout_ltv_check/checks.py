from typing import Any, Dict, List

from .calc import clocks, extras, highest, ratios
from .model import Finding, pct4, show


def audit(loan: Dict[str, Any]) -> List[Finding]:
    out: List[Finding] = []
    rounded = ratios(loan)
    stated = loan["stated"]
    for k in ("ltv", "cltv", "hcltv"):
        raw, want = rounded[k]
        if stated[k] != want:
            out.append(Finding("ratio-calc", "error", k + " stated " + show(stated[k]) + ", expected " + str(want) + " (" + pct4(raw) + " before rounding)"))
    if stated["cltv"] > stated["hcltv"]:
        out.append(Finding("ratio-calc", "error", "stated cltv " + show(stated["cltv"]) + " is above stated hcltv " + show(stated["hcltv"])))
    name, top = highest(rounded)
    cap = loan["cap"]["max_pct"]
    rule_errors: List[Finding] = []
    if top > cap:
        rule_errors.append(Finding("cap-lookup", "error", "highest ratio " + str(top) + " (" + name + ") is above the cap " + str(cap)))
    out.extend(rule_errors)
    if stated["cap_pct"] != cap:
        out.append(Finding("cap-lookup", "error", "cap_pct stated " + show(stated["cap_pct"]) + ", expected " + str(cap)))
    clock_errors, infos = clocks(loan)
    out.extend(clock_errors)
    out.extend(infos)
    extra_errors = extras(loan)
    out.extend(extra_errors)
    eligible = not (rule_errors or clock_errors or extra_errors)
    if stated["eligible"] != eligible:
        out.append(Finding("cap-lookup", "error", "eligible stated " + str(stated["eligible"]).lower() + ", expected " + str(eligible).lower()))
    return out
