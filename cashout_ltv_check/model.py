import calendar
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Optional

NL = chr(10)
MAX_BYTES = 1000000
MAX_ITEMS = 200
AGENCIES = ("fannie", "freddie")
ROUNDINGS = ("truncate2_ceil", "ceil")
OCCUPANCIES = ("principal", "second", "investment")
PURPOSES = ("purchase", "lcor", "cashout")
AMORTIZATIONS = ("fixed", "arm")
EXCEPTIONS = ("inheritance", "legal_award", "delayed_financing", "co_owner_buyout")
CASH_BACK_FLOOR = Fraction(2000)
CASH_BACK_RATE = Fraction(1, 100)


class InputError(Exception):
    pass


@dataclass
class Finding:
    check: str
    severity: str
    message: str


def parse_date(v: object, where: str) -> date:
    ok = isinstance(v, str) and len(v) == 10 and v.isascii() and v[4] == "-" and v[7] == "-" and (v[:4] + v[5:7] + v[8:]).isdigit()
    if not ok or not isinstance(v, str):
        raise InputError(where + ": must be a date as YYYY-MM-DD")
    try:
        d = date(int(v[:4]), int(v[5:7]), int(v[8:]))
    except ValueError:
        raise InputError(where + ": must be a real date")
    if d.year < 2000 or d.year > 2099:
        raise InputError(where + ": year must be 2000 to 2099")
    return d


def last_day(d: date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def add_months(d: date, months: int) -> date:
    index = d.year * 12 + (d.month - 1) + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def money(x: Fraction) -> str:
    cents = int((x * 100 + Fraction(1, 2)) // 1)
    return "{}.{:02d}".format(cents // 100, cents % 100)


def pct4(x: Fraction) -> str:
    scaled = int((x * 10000 + Fraction(1, 2)) // 1)
    return "{}.{:04d}".format(scaled // 10000, scaled % 10000)


def show(x: Optional[Fraction]) -> str:
    if x is None:
        return "none"
    return str(x.numerator) if x.denominator == 1 else pct4(x)
