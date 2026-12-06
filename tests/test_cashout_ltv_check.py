import contextlib
import copy
import io
import json
import os
import unittest
from typing import Any, Dict, List, Optional, Tuple

from cashout_ltv_check import cli
from cashout_ltv_check.calc import highest, ratios
from cashout_ltv_check.checks import audit
from cashout_ltv_check.load import load_caps, load_loan
from cashout_ltv_check.model import Finding, InputError, add_months, parse_date

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")
NL = chr(10)


def read_sample(name: str) -> str:
    with open(os.path.join(SAMPLES, name), encoding="utf-8") as fh:
        return fh.read()


CAPS_TEXT = read_sample("caps.json")
CAPS = load_caps(CAPS_TEXT)
BASE: Dict[str, Any] = json.loads(read_sample("valid.json"))


def make(**over: Any) -> Dict[str, Any]:
    doc = copy.deepcopy(BASE)
    doc["stated"] = {"ltv": 0, "cltv": 0, "hcltv": 0, "cap_pct": 0, "eligible": False}
    doc.update(over)
    return doc


def load(doc: Dict[str, Any]) -> Dict[str, Any]:
    return load_loan(json.dumps(doc), CAPS)


def rounded(doc: Dict[str, Any]) -> Dict[str, int]:
    return {k: v[1] for k, v in ratios(load(doc)).items()}


def finds(doc: Dict[str, Any]) -> List[Finding]:
    return audit(load(doc))


def bad(doc: Dict[str, Any], caps: Optional[Dict[str, Any]] = None) -> str:
    try:
        load_loan(json.dumps(doc), CAPS if caps is None else load_caps(json.dumps(caps)))
    except InputError as exc:
        return str(exc)
    return "NO ERROR"


def run(argv: List[str], data: Optional[Dict[str, bytes]] = None) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()

    def reader(path: str) -> bytes:
        if data is None or path not in data:
            raise OSError(path)
        return data[path]

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv, reader if data is not None else None)
    return code, out.getvalue(), err.getvalue()


def run_doc(doc: Dict[str, Any], flags: Optional[List[str]] = None) -> Tuple[int, str, str]:
    return run(["--caps", "c.json"] + (flags or []) + ["t.json"], {"c.json": CAPS_TEXT.encode(), "t.json": json.dumps(doc).encode()})


def sample(name: str) -> Tuple[int, str, str]:
    return run(["--caps", os.path.join(SAMPLES, "caps.json"), os.path.join(SAMPLES, name)])


def purchase(**over: Any) -> Dict[str, Any]:
    doc = make(purpose="purchase", sales_price=450000, appraised_value=460000, first_lien_amount=360000, existing_first_lien=None)
    doc.update(over)
    return doc


class RatioTests(unittest.TestCase):
    def test_purchase_uses_lower_of_price_and_appraisal(self) -> None:
        self.assertEqual(rounded(purchase()), {"ltv": 80, "cltv": 80, "hcltv": 80})
        self.assertEqual(rounded(purchase(sales_price=470000)), {"ltv": 79, "cltv": 79, "hcltv": 79})

    def test_refinance_uses_appraisal(self) -> None:
        doc = make(first_lien_amount=360000, appraised_value=450000, sales_price=300000)
        self.assertEqual(rounded(doc)["ltv"], 80)

    def test_cltv_counts_drawn_heloc(self) -> None:
        doc = purchase(helocs=[{"line": 45000, "drawn": 20000}])
        self.assertEqual(rounded(doc), {"ltv": 80, "cltv": 85, "hcltv": 90})
        self.assertEqual(ratios(load(doc))["cltv"][0] * 10000 // 1, 844444)

    def test_hcltv_counts_full_line(self) -> None:
        self.assertEqual(rounded(purchase(helocs=[{"line": 45000, "drawn": 0}]))["hcltv"], 90)
        self.assertEqual(rounded(purchase(helocs=[{"line": 45000, "drawn": 0}]))["cltv"], 80)

    def test_modified_heloc_uses_higher_of_line_and_upb(self) -> None:
        low = purchase(helocs=[{"line": 45000, "drawn": 20000, "modified_line": 25000}])
        self.assertEqual(rounded(low)["hcltv"], 86)
        high = purchase(helocs=[{"line": 45000, "drawn": 30000, "modified_line": 25000}])
        self.assertEqual(rounded(high)["hcltv"], 87)
        self.assertEqual(rounded(high)["cltv"], 87)

    def test_closed_end_subordinate_counts_in_both(self) -> None:
        doc = purchase(closed_end_subs=[{"upb": 22500}])
        self.assertEqual(rounded(doc), {"ltv": 80, "cltv": 85, "hcltv": 85})

    def test_financed_mi_is_in_the_numerator(self) -> None:
        self.assertEqual(rounded(purchase(financed_mi=4500))["ltv"], 81)

    def test_truncate_then_ceil_boundary(self) -> None:
        doc = make(first_lien_amount=400001, appraised_value=500000)
        self.assertEqual(rounded(doc)["ltv"], 80)
        self.assertEqual(rounded(make(first_lien_amount=400050, appraised_value=500000))["ltv"], 81)
        self.assertEqual(rounded(make(first_lien_amount=400000, appraised_value=500000))["ltv"], 80)

    def test_ceil_only_mode_differs(self) -> None:
        doc = make(first_lien_amount=400001, appraised_value=500000, rounding="ceil")
        self.assertEqual(rounded(doc)["ltv"], 81)
        self.assertEqual(rounded(make(first_lien_amount=400000, appraised_value=500000, rounding="ceil"))["ltv"], 80)

    def test_stated_ratio_mismatch_names_both_values(self) -> None:
        doc = purchase()
        doc["stated"] = {"ltv": 79, "cltv": 80, "hcltv": 80, "cap_pct": 97, "eligible": True}
        found = finds(doc)
        self.assertEqual([(f.check, f.severity) for f in found], [("ratio-calc", "error")])
        self.assertEqual(found[0].message, "ltv stated 79, expected 80 (80.0000 before rounding)")

    def test_stated_cltv_above_hcltv(self) -> None:
        doc = purchase()
        doc["stated"] = {"ltv": 80, "cltv": 81, "hcltv": 80, "cap_pct": 97, "eligible": True}
        msgs = [f.message for f in finds(doc)]
        self.assertIn("stated cltv 81 is above stated hcltv 80", msgs)
        self.assertIn("cltv stated 81, expected 80 (80.0000 before rounding)", msgs)


class CapTests(unittest.TestCase):
    def test_highest_ratio_drives_cap(self) -> None:
        doc = make(first_lien_amount=390000, appraised_value=500000, helocs=[{"line": 15000, "drawn": 0}], existing_first_lien=None)
        self.assertEqual(rounded(doc), {"ltv": 78, "cltv": 78, "hcltv": 81})
        loan = load(doc)
        self.assertEqual(highest(ratios(loan)), ("hcltv", 81))
        found = [f for f in audit(loan) if f.check == "cap-lookup"]
        self.assertEqual(found[0].message, "highest ratio 81 (hcltv) is above the cap 80")

    def test_cap_row_by_units_and_occupancy(self) -> None:
        doc = make(occupancy="investment", units=3)
        self.assertEqual(load(doc)["cap"]["max_pct"], 70)
        self.assertEqual(load(make(occupancy="investment", units=1))["cap"]["max_pct"], 75)
        self.assertEqual(load(make(units=2))["cap"]["max_pct"], 75)
        self.assertEqual(load(make(purpose="lcor", amortization="arm", existing_first_lien=None))["cap"]["max_pct"], 90)

    def test_stated_cap_and_eligible_mismatch(self) -> None:
        doc = make(first_lien_amount=350000, appraised_value=500000)
        doc["stated"] = {"ltv": 70, "cltv": 70, "hcltv": 70, "cap_pct": 75, "eligible": False}
        msgs = [f.message for f in finds(doc)]
        self.assertEqual(msgs, ["cap_pct stated 75, expected 80", "eligible stated false, expected true"])

    def test_future_cap_table_exit_2(self) -> None:
        later = json.loads(CAPS_TEXT)
        later["effective"] = "2026-10-02"
        self.assertEqual(bad(make(), later), "caps: effective date 2026-10-02 is after application_date")
        code, out, err = run(["--caps", "c.json", "t.json"], {"c.json": json.dumps(later).encode(), "t.json": json.dumps(BASE).encode()})
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "error: t.json: caps: effective date 2026-10-02 is after application_date" + NL)

    def test_no_matching_or_double_cap_row(self) -> None:
        self.assertEqual(bad(make(occupancy="second", units=2)), "caps: no cap row matches this loan")
        twice = json.loads(CAPS_TEXT)
        twice["rows"].append(twice["rows"][4])
        self.assertEqual(bad(make(), twice), "caps: more than one cap row matches this loan")


class ClockTests(unittest.TestCase):
    def clock_msgs(self, doc: Dict[str, Any]) -> List[str]:
        return [f.message for f in finds(doc) if f.check == "cashout-clocks"]

    def test_first_lien_under_12_months_fails(self) -> None:
        lien = {"note_date": "2025-12-01", "paid_off": True, "is_heloc": False}
        doc = make(existing_first_lien=lien, note_date="2026-11-30", disbursement_date="2026-11-30")
        self.assertEqual(self.clock_msgs(doc), ["first lien note date 2025-12-01 is under 12 months before note_date 2026-11-30; earliest 2026-12-01"])
        ok = make(existing_first_lien=lien, note_date="2026-12-01", disbursement_date="2026-12-01")
        self.assertEqual(self.clock_msgs(ok), [])
        unpaid = make(existing_first_lien=dict(lien, paid_off=False), note_date="2026-11-30", disbursement_date="2026-11-30")
        self.assertEqual(self.clock_msgs(unpaid), [])

    def test_title_clock_fannie_disbursement_vs_freddie_note(self) -> None:
        base = dict(existing_first_lien=None, title_since="2026-05-28", note_date="2026-11-20", disbursement_date="2026-11-30")
        self.assertEqual(self.clock_msgs(make(agency="fannie", **base)), [])
        self.assertEqual(self.clock_msgs(make(agency="freddie", **base)), ["title held since 2026-05-28; six months end 2026-11-28, after note_date 2026-11-20 (freddie)"])
        short = dict(base, disbursement_date="2026-11-27")
        self.assertEqual(self.clock_msgs(make(agency="fannie", **short)), ["title held since 2026-05-28; six months end 2026-11-28, after disbursement_date 2026-11-27 (fannie)"])

    def test_freddie_heloc_first_lien_exempt(self) -> None:
        lien = {"note_date": "2026-03-01", "paid_off": True, "is_heloc": True}
        self.assertEqual(self.clock_msgs(make(agency="freddie", existing_first_lien=lien)), [])
        self.assertEqual(len(self.clock_msgs(make(agency="fannie", existing_first_lien=lien))), 1)

    def test_fannie_co_owner_buyout_exempt(self) -> None:
        lien = {"note_date": "2026-03-01", "paid_off": True, "is_heloc": False}
        self.assertEqual(self.clock_msgs(make(existing_first_lien=lien, exceptions=["co_owner_buyout"])), [])
        self.assertEqual(len(self.clock_msgs(make(agency="freddie", existing_first_lien=lien, exceptions=["co_owner_buyout"]))), 1)

    def test_exceptions_waive_the_title_clock(self) -> None:
        for exc in ("inheritance", "legal_award"):
            doc = make(existing_first_lien=None, title_since="2026-11-01", exceptions=[exc])
            self.assertEqual(self.clock_msgs(doc), [], exc)
        self.assertEqual(len(self.clock_msgs(make(existing_first_lien=None, title_since="2026-11-01"))), 1)

    def test_month_end_anchor_gives_info(self) -> None:
        lien = {"note_date": "2025-02-28", "paid_off": True, "is_heloc": False}
        found = [f for f in finds(make(existing_first_lien=lien)) if f.severity == "info"]
        self.assertEqual([f.message for f in found], ["first lien note date 2025-02-28 is a month-end date; the 12-month date 2026-02-28 uses calendar months"])
        self.assertEqual(add_months(parse_date("2024-02-29", "d"), 12).isoformat(), "2025-02-28")
        self.assertEqual(add_months(parse_date("2025-08-31", "d"), 6).isoformat(), "2026-02-28")

    def test_limited_cash_out_has_no_clocks(self) -> None:
        doc = make(purpose="lcor", title_since="2026-11-01", existing_first_lien={"note_date": "2026-10-01", "paid_off": True, "is_heloc": False})
        self.assertEqual(self.clock_msgs(doc), [])


class ExtraTests(unittest.TestCase):
    def delayed(self, **over: Any) -> Dict[str, Any]:
        df = {"purchase_date": "2026-06-01", "documented_investment": 300000, "financed_costs": 5000}
        doc = make(existing_first_lien=None, title_since="2026-06-01", exceptions=["delayed_financing"], delayed_financing=df, first_lien_amount=350000, appraised_value=500000)
        doc.update(over)
        return doc

    def extra_msgs(self, doc: Dict[str, Any]) -> List[str]:
        return [f.message for f in finds(doc) if f.check == "delayed-financing-and-cashback"]

    def test_delayed_financing_limit(self) -> None:
        self.assertEqual(self.extra_msgs(self.delayed(first_lien_amount=305000)), [])
        self.assertEqual(self.extra_msgs(self.delayed()), ["first_lien_amount 350000.00 is above documented investment plus financed costs 305000.00"])

    def test_delayed_financing_window(self) -> None:
        late = self.delayed(first_lien_amount=300000, note_date="2026-12-01", disbursement_date="2026-12-02")
        self.assertEqual(self.extra_msgs(late), ["purchase_date 2026-06-01 is more than six months before disbursement_date 2026-12-02; latest 2026-12-01"])
        on_time = self.delayed(first_lien_amount=300000, note_date="2026-12-01", disbursement_date="2026-12-01")
        self.assertEqual(self.extra_msgs(on_time), [])

    def test_lcor_cash_back_greater_of_1pct_or_2000(self) -> None:
        def lcor(loan: int, back: int) -> Dict[str, Any]:
            return make(purpose="lcor", existing_first_lien=None, first_lien_amount=loan, appraised_value=500000, cash_back=back)
        self.assertEqual(self.extra_msgs(lcor(150000, 2000)), [])
        self.assertEqual(self.extra_msgs(lcor(150000, 2001)), ["cash_back 2001.00 is above the limit 2000.00"])
        self.assertEqual(self.extra_msgs(lcor(350000, 3500)), [])
        self.assertEqual(self.extra_msgs(lcor(350000, "3500.01")), ["cash_back 3500.01 is above the limit 3500.00"])

    def test_rule_errors_make_eligible_false(self) -> None:
        doc = make(first_lien_amount=350000, appraised_value=500000, existing_first_lien=None, title_since="2026-11-01")
        doc["stated"] = {"ltv": 70, "cltv": 70, "hcltv": 70, "cap_pct": 80, "eligible": True}
        self.assertEqual([f.check for f in finds(doc)], ["cashout-clocks", "cap-lookup"])


class InputTests(unittest.TestCase):
    def test_bad_values(self) -> None:
        self.assertEqual(bad(make(units=5)), "units: must be a whole number from 1 to 4")
        self.assertEqual(bad(make(agency="other")), "agency: must be one of fannie, freddie")
        self.assertEqual(bad(make(appraised_value=-1)), "appraised_value: must not be negative")
        self.assertEqual(bad(make(appraised_value=0)), "appraised_value: must be above 0")
        self.assertEqual(bad(make(financed_mi="1.234")), "financed_mi: more than 2 decimal places")
        self.assertEqual(bad(make(financed_mi="1e1000000000")), "financed_mi: above 10^10")
        self.assertEqual(bad(make(financed_mi="-1e1000000000")), "financed_mi: above 10^10")
        self.assertEqual(load(make(financed_mi="0e1000000000"))["financed_mi"], 0)
        self.assertEqual(bad(make(financed_mi=True)), "financed_mi: must be a number")
        self.assertEqual(bad(make(note_date="2026-02-30")), "note_date: must be a real date")
        self.assertEqual(bad(make(note_date="2026-2-3")), "note_date: must be a date as YYYY-MM-DD")
        self.assertEqual(bad(make(unknown=1)), "file: unknown key unknown")
        self.assertEqual(bad(make(exceptions=["inheritance", "inheritance"])), "exceptions: duplicate entry")
        self.assertEqual(bad(make(exceptions=["other"])), "exceptions: must be one of inheritance, legal_award, delayed_financing, co_owner_buyout")

    def test_missing_keys_and_dates_order(self) -> None:
        doc = make()
        del doc["stated"]
        self.assertEqual(bad(doc), "file: missing key stated")
        self.assertEqual(bad(purchase(sales_price=None)), "sales_price: is required for a purchase")
        self.assertEqual(bad(make(title_since="2026-12-01")), "title_since: is after note_date")
        self.assertEqual(bad(make(disbursement_date="2026-11-19")), "disbursement_date: is before note_date")
        self.assertEqual(bad(make(application_date="2026-11-21")), "note_date: is before application_date")
        self.assertEqual(rounded(purchase(note_date="2026-11-20", title_since="2026-11-25", disbursement_date="2026-11-25")), {"ltv": 80, "cltv": 80, "hcltv": 80})
        self.assertEqual(bad(purchase(note_date="2026-11-20", title_since="2026-11-26", disbursement_date="2026-11-25")), "title_since: is after disbursement_date")
        self.assertEqual(bad(make(existing_first_lien={"note_date": "2026-12-01", "paid_off": True, "is_heloc": False})), "existing_first_lien: note_date is after the new note_date")

    def test_heloc_and_exception_rules(self) -> None:
        self.assertEqual(bad(make(helocs=[{"line": 100, "drawn": 101}])), "helocs[0]: drawn is above the line")
        self.assertEqual(bad(make(helocs=[{"line": 100, "drawn": -1}])), "helocs[0].drawn: must not be negative")
        self.assertEqual(bad(make(cash_back=1)), "cash_back: applies to lcor only")
        self.assertEqual(bad(make(exceptions=["delayed_financing"])), "delayed_financing: must be present exactly when the delayed_financing exception is listed")
        df = {"purchase_date": "2026-06-01", "documented_investment": 1, "financed_costs": 1}
        self.assertEqual(bad(make(delayed_financing=df)), "delayed_financing: must be present exactly when the delayed_financing exception is listed")
        self.assertEqual(bad(make(agency="freddie", exceptions=["delayed_financing"], delayed_financing=df)), "delayed_financing: applies to fannie cashout loans only")

    def test_bad_cap_tables(self) -> None:
        rows = json.loads(CAPS_TEXT)
        rows["rows"] = []
        with self.assertRaises(InputError):
            load_caps(json.dumps(rows))
        rows = json.loads(CAPS_TEXT)
        rows["rows"][0]["units_min"] = 3
        with self.assertRaises(InputError):
            load_caps(json.dumps(rows))
        rows = json.loads(CAPS_TEXT)
        rows["source"] = "caf" + chr(233)
        with self.assertRaises(InputError):
            load_caps(json.dumps(rows))

    def test_file_errors(self) -> None:
        caps = CAPS_TEXT.encode()
        self.assertEqual(run(["--caps", "c", "a"], {"c": caps, "a": bytes([255, 254])}), (2, "", "error: a: not valid UTF-8" + NL))
        self.assertEqual(run(["--caps", "c", "a"], {"c": caps, "a": b"x" * 1000001}), (2, "", "error: a: larger than 1000000 bytes" + NL))
        self.assertEqual(run(["--caps", "c", "b"], {"c": caps, "a": b"{}"}), (2, "", "error: b: cannot read file" + NL))
        self.assertEqual(run(["--caps", "c", "a"], {"c": caps, "a": b"{"}), (2, "", "error: a: invalid JSON" + NL))
        huge_unquoted = read_sample("valid.json").replace('"financed_mi": 0', '"financed_mi": 1e9999999999999999999').encode()
        self.assertEqual(run(["--caps", "c", "a"], {"c": caps, "a": huge_unquoted}), (2, "", "error: a: invalid JSON" + NL))
        over_cap_unquoted = read_sample("valid.json").replace('"financed_mi": 0', '"financed_mi": 1e1000000000').encode()
        self.assertEqual(run(["--caps", "c", "a"], {"c": caps, "a": over_cap_unquoted}), (2, "", "error: a: financed_mi: above 10^10" + NL))
        self.assertEqual(run(["--caps", "z", "a"], {"c": caps, "a": b"{}"}), (2, "", "error: z: cannot read file" + NL))
        self.assertEqual(run(["--caps", "c", "a"], {"c": b"[]", "a": b"{}"}), (2, "", "error: c: caps: must be an object" + NL))

    def test_usage_errors(self) -> None:
        usage = "error: expected --caps CAPS.json [--json] FILE..." + NL
        files = {"c": CAPS_TEXT.encode(), "a": b"{}"}
        for argv in ([], ["a"], ["--caps"], ["--caps", "c"], ["--caps", "--json", "a"], ["--bogus", "a"], ["--caps", "c", "--caps", "c", "a"], ["--caps", "c", "--json", "--json", "a"], ["--caps", "c", ""]):
            self.assertEqual(run(argv, files), (2, "", usage), argv)


class CliTests(unittest.TestCase):
    def test_cli_clean_sample_exit_0(self) -> None:
        self.assertEqual(sample("valid.json"), (0, "files: 1, errors: 0, infos: 0" + NL, ""))

    def test_cli_bad_sample_exit_1(self) -> None:
        code, out, err = sample("fail.json")
        self.assertEqual((code, err), (1, ""))
        self.assertIn("samples/fail.json: ratio-calc error: ltv stated 75, expected 76 (76.0000 before rounding)", out)
        self.assertTrue(out.endswith("files: 1, errors: 5, infos: 0" + NL))

    def test_json_output(self) -> None:
        code, out, err = run_doc(purchase(), ["--json"])
        self.assertEqual((code, err), (1, ""))
        data = json.loads(out)
        self.assertEqual((data["files"], data["errors"], data["infos"]), (1, 5, 0))
        self.assertEqual(data["findings"][0], {"check": "ratio-calc", "file": "t.json", "message": "ltv stated 0, expected 80 (80.0000 before rounding)", "severity": "error"})

    def test_output_is_ascii_and_files_are_counted(self) -> None:
        odd = chr(233) + ".json"
        code, out, err = run(["--caps", "c", odd, odd], {"c": CAPS_TEXT.encode(), odd: json.dumps(BASE).encode()})
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "files: 2, errors: 0, infos: 0" + NL)
        code, out, err = run(["--caps", "c", odd], {"c": CAPS_TEXT.encode()})
        self.assertEqual(err, "error: ?.json: cannot read file" + NL)

    def test_sample_files_pass_and_fail_as_documented(self) -> None:
        self.assertEqual(run_doc(BASE)[0], 0)
        self.assertEqual(run_doc(json.loads(read_sample("fail.json")))[0], 1)


if __name__ == "__main__":
    unittest.main()
