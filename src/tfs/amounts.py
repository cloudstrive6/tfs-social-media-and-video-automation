"""Money and big-figure checks on narration. A scale word (million, billion, trillion) is a fact: the debt Short of
2026-11-26 said "₱42.3 hanggang ₱118.5 billion", which is voiced as "forty-two point three pesos hanggang...", and the
figure was ₱42.3 billion. Two checks, and neither ever adds or copies a scale:
- `range_problems` finds ranges for the fact checker, the only step that has the dossier, to settle;
- `amount_changes` compares what the amounts are worth before and after a step that has no dossier."""
from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal

from .media.tts import clean

_SCALES = {"thousand": 10 ** 3, "libo": 10 ** 3, "k": 10 ** 3, "million": 10 ** 6, "milyon": 10 ** 6, "m": 10 ** 6, "billion": 10 ** 9,
           "bilyon": 10 ** 9, "b": 10 ** 9, "trillion": 10 ** 12, "trilyon": 10 ** 12, "t": 10 ** 12}
_CUR = r"(?:US\$|\$|₱|(?<!\w)(?:Php|PHP|P)(?=\s?\d))"
_NUM = r"(\d[\d,]*(?:\.\d+)?)"
_FULL = r"[\s-]*(?i:(thousand|libo|million|billion|trillion|milyon|bilyon|trilyon)(?:n?g)?)\b"
# "₱42.3B", "₱42.3 B", "₱42.3bn": only after a currency sign ("Section 3-B" and "10 m" are not amounts)
_SHORT = r"[\s-]?(?:([KkMBT])|(?i:([mbt])n))\b"

_DIGITS = re.compile(rf"(?:({_CUR})\s?{_NUM}(?:{_FULL}|{_SHORT})?|(?<![\w.,]){_NUM}(?:{_FULL})?)"
                     rf"(\s+(?i:pesos?|piso|dollars?)\b)?")
_ONES = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())} | {"oh": 0}
_TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_WORD = "(?:" + "|".join([*_ONES, *_TENS, "hundred", "thousand", "million", "billion", "trillion", "point"]) + r")\b"
_WORDS = re.compile(rf"\b({_WORD}(?:(?:[\s-]+|(?<=hundred)\s+and\s+|(?<=thousand)\s+and\s+){_WORD})*)"
                    rf"(\s+(?:pesos?|piso|dollars?)\b)?", re.I)


def _plain(text: str) -> str:
    """The words as voiced: no source tags, pauses or emphasis marks."""
    return re.sub(r"\s+", " ", re.sub(r"\.{2,}|…", " ", clean(text))).strip()


def _dec(num: str) -> Decimal:
    return Decimal(num.replace(",", ""))


def _from_words(run: str) -> Decimal:
    """'forty-two point three billion' is 42300000000; 'three point twenty-five million' is 3250000."""
    total = thousands = cur = Decimal(0)
    frac, point, tens = "", False, False
    for w in re.split(r"[\s-]+", run.lower()):
        if w == "and":
            continue
        if w == "point":
            point = True
        elif point and w in _TENS:
            frac, tens = frac + str(_TENS[w] // 10), True
            continue
        elif point and w in _ONES:
            frac += str(_ONES[w])
        elif w in _ONES or w in _TENS:
            cur += _ONES.get(w, _TENS.get(w, 0))
        elif w == "hundred":
            cur *= 100
        else:
            part = cur + (Decimal(f"0.{frac}") if frac else 0)
            if w == "thousand":
                thousands += part * 1000
            else:
                total += (thousands + part) * _SCALES[w]
                thousands = Decimal(0)
            cur, frac, point = Decimal(0), "", False
        tens = False
    return total + thousands + cur + (Decimal(f"0.{frac}") if frac else 0)


def _small_count(v: Decimal) -> bool:
    """1 to 10: the Taglish rules turn "5 pesos" into "limang pesos", so a unit alone does not pin these down."""
    return 1 <= v <= 10 and v == v.to_integral_value()


def values(text: str) -> list[tuple[Decimal, str, bool]]:
    """Every number in digits or English words as (value, the words, is it an amount). An amount has a currency or a
    scale word, so it must survive an edit at any size; years, counts and section numbers may be respelled."""
    t, out = _plain(text), []

    def take(m: re.Match) -> str:
        cur, n1, full1, short, short_n, n2, full2, unit = m.groups()
        scale = (full1 or short or short_n or full2 or "").lower()
        v = _dec(n1 or n2) * _SCALES.get(scale, 1)
        out.append((v, m.group(0).strip(), bool(cur or scale or (unit and not _small_count(v)))))
        return " | "
    rest = _DIGITS.sub(take, t)
    for m in _WORDS.finditer(rest):
        v = _from_words(m.group(1))
        if v:
            out.append((v, m.group(0).strip(), bool(m.group(2)) and not _small_count(v) or v >= 10 ** 6))
    return out


def amount_changes(checked: list[str], edited: list[str]) -> list[str]:
    """Amounts the edited lines lost or changed, and scale words they added to a checked number. Values are compared
    over all the lines together, so an amount may move between scenes or be spelled another way ("₱19.66 trilyon"
    and "₱19.66 trillion", "₱1,000,000" and "₱1 million", digits and English words)."""
    before, after = values(" ".join(checked)), values(" ".join(edited))
    a, b = Counter(v for v, _, _ in before), Counter(v for v, _, _ in after)
    must = Counter(v for v, _, amount in before if amount)
    said = {v: words for v, words, _ in after}
    was = {v: words for v, words, amount in before if amount}
    out = [f'"{was[v]}" was lost or changed' for v, n in must.items() if b[v] < n]
    # "added" only when the smaller number was used up for it: "Article 1" stays when "isang milyon" becomes "1 million"
    out += [f'"{said[v]}" has a scale word the checked script did not give it' for v, n in b.items()
            if n > a[v] and any(a[v / s] > b[v / s] for s in (10 ** 3, 10 ** 6, 10 ** 9, 10 ** 12))]
    return out


_PER = r"(?:\s+(?i:kada|bawat|per)\s+\w+)?(?:\s+(?i:noong|nitong|in)\s+(?:[A-Za-z]+\s+)?\d{4})?"
_UP_TO = (r"(?:\s*(?i:hanggang|patungong|patungo|umabot\s+sa|up\s+to|to)\b"
          r"(?:\s+(?i:sa|halos|mahigit|nasa|aabot|umabot)\b)*|\s*[-\u2010-\u2015\u2212])")
_RANGE = re.compile(
    rf"(?:\b(?i:between|pagitan\s+ng)\s+{_CUR}\s?{_NUM}{_PER}\s+(?i:at|and)\b"
    rf"|{_CUR}\s?{_NUM}{_PER}\s*,?{_UP_TO})"
    rf"\s*(?:({_CUR})\s?{_NUM}(?:{_FULL}|{_SHORT})|{_NUM}(?:{_FULL}|[MBT]\b))")
# "₱500 to 3 million families" counts families, it is not a money range. Anything else is listed: the fact checker
# knows a listed range may be a false alarm, and a missed one is voiced wrong.
_COUNTED = set(
    "families family pamilya pamilyang households household beneficiaries beneficiary benepisyaryo benepisyaryong "
    "voters botante botanteng seniors senior workers manggagawa manggagawang people persons tao taong katao filipinos "
    "pilipino pilipinong ofws ofw students estudyante learners teachers guro residents residente children bata batang "
    "members miyembro jobs trabaho homes houses bahay classrooms units projects proyekto passengers pasahero "
    "commuters vehicles sasakyan votes boto tons kilos hectares ektarya doses tourists visitors views farmers "
    "magsasaka fishers mangingisda drivers patients pasyente".split())


def range_problems(text: str) -> list[str]:
    """Money ranges in one line whose first amount has no scale word while the second has one."""
    t, out = _plain(text), []
    for m in _RANGE.finditer(t):
        second_money = m.group(3)
        first, second = _dec(m.group(1) or m.group(2)), _dec(m.group(4) or m.group(8))
        if first >= 1000 and first >= second:         # written in full: "₱500,000 hanggang ₱1 million"
            continue
        after = re.match(r"\s+(?:(?:na|ng|mga)\s+)*([A-Za-z]+)", t[m.end():])
        if not second_money and after and after.group(1).lower() in _COUNTED:
            continue
        out.append(f'"{m.group(0).strip()}": the first amount has no scale word, so the narrator reads it as plain '
                   f'pesos or dollars')
    return out
