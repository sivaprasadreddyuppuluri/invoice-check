"""Numbers, dates and units the way invoices and contracts print them, in German and English.

The values used in calculations always come from the document. What the AI model returned
is only used to find the right place in it.
"""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

THOUSANDS_ONLY = "'’\u00a0\u202f\u2009"
MINUS = "-−"
# An ordinary space separates thousands only in an amount like "1 340.00". Elsewhere it stands
# between two numbers.
NUMBER = re.compile(
    rf"[{MINUS}]?(?:(?<![\d.,])\d{{1,3}}(?:[ {THOUSANDS_ONLY}]\d{{3}})+[.,]\d{{1,2}}(?!\d)"
    rf"|\d+(?:[.,{THOUSANDS_ONLY}]\d+)*)(?:[{MINUS}](?![\w]))?"
)


@dataclass(frozen=True)
class PrintedNumber:
    printed: str
    value: Decimal

    @property
    def decimals(self) -> int:
        return _decimals(self.value)


def parse_number(printed: str, decimal_mark: str | None = None) -> Decimal | None:
    """The value of the first number in the text, or None if it is not clearly a number.

    "1.340" is 1340 in German and 1.34 in English. `decimal_mark` settles that; without it,
    three digits after a single mark are taken as thousands.
    """
    match = NUMBER.search(printed)
    if match is None:
        return None
    token = match.group()
    negative = token[0] in MINUS or token[-1] in MINUS
    token = token.strip(MINUS)
    for mark in THOUSANDS_ONLY + " ":
        token = token.replace(mark, "'")

    marks = [character for character in token if character in ".,"]
    decimals = ""
    if marks:
        last = marks[-1]
        whole, _, after = token.rpartition(last)
        single = len(set(marks)) == 1
        if single and len(marks) > 1:
            is_decimal = False
        elif single and len(after) == 3 and whole.strip("0"):
            is_decimal = last == decimal_mark
        else:
            is_decimal = True
        if is_decimal:
            token, decimals = whole, after
    groups = re.split(r"[.,']", token)
    if len(groups) > 1 and (len(groups[0]) > 3 or any(len(group) != 3 for group in groups[1:])):
        return None  # a date, a section number, something else
    if sum(map(len, groups)) > 12:
        return None  # an account or phone number
    value = Decimal("".join(groups) + (f".{decimals}" if decimals else ""))
    return -value if negative else value


def decimal_mark(text: str) -> str | None:
    """Whether this document writes 0,79 or 0.79, judged by its unambiguous numbers."""
    votes: Counter[str] = Counter()
    for match in NUMBER.finditer(text):
        marks = [character for character in match.group() if character in ".,"]
        if not marks or parse_number(match.group()) is None:
            continue
        after = match.group().strip(MINUS).rpartition(marks[-1])[2]
        if len(set(marks)) == 2 or (len(marks) == 1 and len(after) != 3):
            votes[marks[-1]] += 1
    return votes.most_common(1)[0][0] if votes else None


def printed_numbers(text: str, mark: str | None = None) -> list[PrintedNumber]:
    """Every number in the text, read the way this document writes numbers."""
    mark = mark or decimal_mark(text)
    numbers = []
    for match in NUMBER.finditer(text):
        value = parse_number(match.group(), mark)
        if value is not None:
            numbers.append(PrintedNumber(match.group(), value))
    return numbers


def find_number(wanted: str, numbers: Iterable[PrintedNumber]) -> PrintedNumber | None:
    """The printed number the AI model meant, or None if the document does not contain it."""
    match = NUMBER.search(wanted or "")
    if match is None or re.search(r"\d", wanted[match.end() :]):
        return None  # more digits: this is only a part of what the model meant
    numbers = list(numbers)
    for number in numbers:
        if number.printed == match.group():
            return number
    readings = [value for mark in ".," if (value := parse_number(match.group(), mark)) is not None]
    # "1,00" is an amount. The "1" that counts the lines of an invoice is not the same thing.
    return next(
        (
            number
            for number in numbers
            for value in readings
            if number.value == value and number.decimals >= _decimals(value)
        ),
        None,
    )


def _decimals(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def find_percent(wanted: str, text: str) -> Decimal | None:
    """A percentage, only if the text states it as one."""
    stated = re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:%|per\s?cent|prozent)", text, re.IGNORECASE)
    value = parse_number(wanted or "")
    return value if value is not None and value in {parse_number(p) for p in stated} else None


MONTHS = {
    name: number
    for number, names in enumerate(
        [
            "january januar jan", "february februar feb", "march märz mar mrz", "april apr",
            "may mai", "june juni jun", "july juli jul", "august aug",
            "september sep sept", "october oktober oct okt", "november nov",
            "december dezember dec dez",
        ],
        start=1,
    )
    for name in names.split()
}  # fmt: skip
_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
DATE = re.compile(
    rf"(?P<iso>\d{{4}}-\d{{2}}-\d{{2}})"
    rf"|(?P<dots>\d{{1,2}}[./]\d{{1,2}}[./]\d{{4}})"
    rf"|(?P<short>(?<![\d.])\d{{1,2}}\.\d{{1,2}}\.\d{{2}}(?![\d.]))"
    rf"|(?P<words>\d{{1,2}}\.?\s+(?:{_MONTH})\.?,?\s+\d{{4}})"
    rf"|(?P<american>(?:{_MONTH})\.?\s+\d{{1,2}},\s*\d{{4}})",
    re.IGNORECASE,
)


def parse_date(printed: str) -> date | None:
    """Reads a date. With slashes the day comes first, as everywhere in Europe."""
    match = DATE.search(printed or "")
    if match is None:
        return None
    parts = re.findall(r"\d+|[^\W\d]+", match.group())
    if match["iso"]:
        year, month, day = parts
    elif match["american"]:
        month, day, year = parts
    else:
        day, month, year = parts
    if match["short"]:
        year = f"20{year}"
    try:
        return date(int(year), MONTHS.get(month.lower()) or int(month), int(day))
    except ValueError:
        return None


def find_date(wanted: str, text: str) -> tuple[str, date] | None:
    """The date the AI model meant, as printed in the text, or None if it is not there."""
    value = parse_date(wanted)
    if value is None:
        return None
    for match in DATE.finditer(text):
        if parse_date(match.group()) == value:
            return match.group(), value
    return None


def other_currency(text: str) -> str | None:
    """The currency of a document that is not in euros."""
    if re.search(r"€|\b(?:EUR|Euros?)\b", text, re.IGNORECASE):
        return None
    found = re.search(r"\b(?:CHF|USD|GBP|PLN|CZK|SEK|DKK|NOK|HUF|JPY|CNY|TRY)\b|[$£¥]", text)
    return found.group() if found else None


# Name used here, then what invoices print, including the UN codes e-invoices use.
UNITS = {
    "hour": "h hr hrs hour hours std stunde stunden hur",
    "day": "d day days tag tage tagen day",
    "night": "night nights nacht nächte übernachtung übernachtungen",
    "month": "month months monat monate mon",
    "piece": "pc pcs piece pieces each ea unit units stk stück stücke st h87 c62",
    "litre": "l ltr litre litres liter liters",
    "kilometre": "km kilometre kilometres kilometer kilometers kmt",
    "tonne": "t tonne tonnes tonnen to tne",
    "metre": "m metre metres meter meters mtr",
    "person": "person persons people teilnehmer participant participants",
    "flat": "flat lump pauschal pauschale ls",
}
_UNIT_BY_WORD = {word: name for name, words in UNITS.items() for word in words.split()}


def unit_name(printed: str) -> str:
    """One name for the same unit, whatever the language. Unknown units keep their own name."""
    words = re.findall(r"[^\W_]+", (printed or "").lower())
    for word in words:
        if word in _UNIT_BY_WORD:
            return _UNIT_BY_WORD[word]
    return " ".join(words)


def units_in(text: str) -> set[str]:
    """The units a clause talks about. Short forms like "t" or "to" mean other things in a sentence."""
    words = set(re.findall(r"[^\W\d_]{3,}|\bkm\b", text.lower()))
    return {_UNIT_BY_WORD[word] for word in words if word in _UNIT_BY_WORD}
