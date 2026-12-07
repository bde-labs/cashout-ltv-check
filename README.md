# cashout-ltv-check

Recheck synthetic conventional cash-out LTV, CLTV, HCLTV, and seasoning clocks.

[![Checks](https://github.com/bde-labs/cashout-ltv-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/cashout-ltv-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing on your own files
uvx --from git+https://github.com/bde-labs/cashout-ltv-check cashout-ltv-check --caps path/to/caps.json path/to/loan.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/cashout-ltv-check
cashout-ltv-check --caps path/to/caps.json path/to/loan.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/cashout-ltv-check.git && cd cashout-ltv-check
python3 -B -m cashout_ltv_check --caps samples/caps.json samples/valid.json
```

The bundled sample exits 0:

```
files: 1, errors: 0, infos: 0
```

An engineering demo on made-up data. It is not lending, underwriting, legal or tax advice, and it does not decide whether a loan is approved. It only reads files: no real borrowers, loans, addresses or lender data.

`cashout-ltv-check` reads a made-up conventional mortgage file (JSON) with the numbers some loan software says are right, and rechecks them against the published rules it cites: Fannie Mae Selling Guide B2-1.2-01, B2-1.2-02, B2-1.2-03, B2-1.3-02, B2-1.3-03, the Eligibility Matrix idea of a dated cap table, and Freddie Mac cash-out seasoning from Bulletins 2022-25 and 2023-18. Rules are restated in original code; no Guide text or matrix PDF is copied.

## Use

```
python3 -B -m cashout_ltv_check --caps CAPS.json [--json] FILE...
```

`CAPS.json` has `effective`, `source` and `rows` (`occupancy`, `purpose`, `units_min`, `units_max`, `amortization`, `max_pct`). The committed `samples/caps.json` is synthetic. A loan file has the keys read in `load.py`, including a `stated` object (`ltv`, `cltv`, `hcltv`, `cap_pct`, `eligible`). Dates are `YYYY-MM-DD`; money has at most two decimal places and is never a float.

Exit 1 if any finding is an `error`, else 0, and 2 for invalid input (one `error:` line on stderr).

## Checks

- `ratio-calc`: value is the lower of price and appraisal for a purchase and the appraisal otherwise. LTV adds financed MI; CLTV adds drawn HELOC balances and closed-end subordinate UPB; HCLTV adds full HELOC lines (a modified line, unless the drawn balance is higher). `truncate2_ceil` truncates to two decimals and rounds up to a whole percent (80.001 is 80, 80.01 is 81); `ceil` only rounds up. The rounding mode is an input because the Freddie Mac Guide text was not read.
- `cap-lookup`: the highest rounded ratio must be at or under the one matching cap row; the stated cap and the stated eligibility are compared too.
- `cashout-clocks` (cash-out only): the paid-off first lien must be 12 calendar months old, note date to note date (waived for a Fannie co-owner buyout and a Freddie HELOC first lien); six months on title ends on the disbursement date at Fannie and on the note date at Freddie (waived for inheritance, legal award and delayed financing). A month-end anchor date gives an `info`.
- `delayed-financing-and-cashback`: delayed financing (Fannie cash-out) needs the disbursement within six months of the purchase and a loan at most the documented investment plus financed costs; limited cash-out cash back is at most the greater of 1% of the loan or 2,000.

## Limits

Not modeled: credit scores, reserves, DTI, LLPAs, high-LTV refinance, HomeReady, manufactured housing, Community Seconds, condo review, FHA, VA and USDA. Freddie Mac caps and rounding are inputs, not read from the Guide.

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/cashout-ltv-check/issues) or start a [discussion](https://github.com/bde-labs/cashout-ltv-check/discussions). Run `bash check` from the repository root to verify all tests offline.
