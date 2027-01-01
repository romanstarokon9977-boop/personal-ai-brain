"""Small offline language and epistemic-risk screen for numbered prose.

This is not a dictionary, grammar parser, fact checker or belief classifier.
Only embedded mixed-script words with strong typo-like shape are rejected.
Explicit user topic tokens are preserved; ambiguous names and categorical
phrases produce advisories. No external I/O or additional model calls.
"""
import re

_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_CYR = r"[а-яёіїєґ]"
_LAT = r"[a-z]"
_CYR_RE = re.compile(_CYR, re.IGNORECASE)
_LAT_RE = re.compile(_LAT, re.IGNORECASE)
_INNER_MIX = re.compile(
    rf"(?:{_CYR}+{_LAT}+{_CYR}+|{_LAT}+{_CYR}+{_LAT}+)"
)
_ABSOLUTE = re.compile(
    r"\b(?:всегда|никогда|гарантиру(?:ет|ют|ется|ются)|"
    r"абсолютно\s+(?:все|всё|всегда|точно)|"
    r"безусловно\s+(?:доказано|верно)|"
    r"научно\s+доказано|неопровержимо\s+доказано|"
    r"без\s+[\w -]{1,80}\s+не\s+мож(?:ет|ут)|"
    r"always|never|guarantees?|scientifically proven)\b",
    re.IGNORECASE,
)
_GUARANTEE = re.compile(r"^(?:гарантиру|guarantee)", re.IGNORECASE)
_NEGATED_GUARANTEE = re.compile(r"\b(?:не|not|no|never)\s+$", re.IGNORECASE)


def _has_absolute(text):
    # "Не гарантируют" is a limitation, not a claim of certainty. Suppress
    # only the locally negated guarantee match, not other markers in the row.
    return any(not (_GUARANTEE.match(match.group()) and
                    _NEGATED_GUARANTEE.search(text[:match.start()]))
               for match in _ABSOLUTE.finditer(text))


_EPISTEMIC = re.compile(
    r"\b(?:по\s+мнению|согласно|в\s+рамках|с\s+точки\s+зрения|"
    r"в\s+(?:традиции|философии|учении)|гипотеза|предположительно|"
    r"according to|hypothesis|in the tradition)\b",
    re.IGNORECASE,
)


def scan(rows, *, topic):
    """Return row IDs and fixed codes only; never include token text in logs.

    Topic allowlist is exact (case-insensitive) and user-supplied, not a
    generated section name. Hyphen-separated script changes are normal,
    e.g. AI-системы. Mixed proper names are advisory unless the token has a
    conservative embedded-letter typo shape. Absolute wording is not proof
    of factual error, even when it has no nearby attribution.
    """
    allowed = {word.casefold() for word in _WORD.findall(topic)}
    rejected, warnings = {}, []
    for number, row in sorted(rows.items()):
        text = row["line"]
        mixed = False
        for token in _WORD.findall(text):
            if (token.casefold() in allowed or not _CYR_RE.search(token)
                    or not _LAT_RE.search(token)):
                continue
            if (token.isalpha() and token[1:].islower()
                    and _INNER_MIX.fullmatch(token.casefold())):
                rejected[number] = "SEGMENT_MIXED_SCRIPT"
                break
            mixed = True
        if number in rejected:
            continue
        if mixed:
            warnings.append({"number": number, "related": 0, "code": "MIXED_SCRIPT_REVIEW"})
        if _has_absolute(text):
            warnings.append({"number": number, "related": 0,
                             "code": "ATTRIBUTED_ABSOLUTE_REVIEW" if _EPISTEMIC.search(text)
                             else "ABSOLUTE_CLAIM_REVIEW"})
    return {"rejected": rejected, "warnings": warnings, "checked": len(rows)}
