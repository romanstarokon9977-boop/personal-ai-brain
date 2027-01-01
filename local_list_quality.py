"""Cheap, conservative text-quality screen for LOCAL numbered answers.

No model calls, embeddings, storage or external dependencies. Similarity is
lexical, not proof of semantic equivalence, relevance or contradiction.
Only very close repetitions with identical numeric and polarity signatures
are rejected. Weak topic matches and polarity changes are advisory.
"""
import re
from difflib import SequenceMatcher

_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_NUMBERED = re.compile(r"^[1-9][0-9]*\.\s+")
_NEGATIVE = frozenset("не нет без нельзя никогда всегда только лишь except never not no without always only".split())
_STOP = frozenset((
    "и в во на за по из к ко от до при для с со о об обо у а но или либо что чтобы "
    "как это этот эта эти оно он она они его их её ее ихний который которая которые "
    "может могут способен способна способны способно позволяет позволяют "
    "также very the a an of to in on and or is are it he she they can could may "
    "will would be with that this these those"
).split())
_TOPIC_STOP = frozenset("принцип принципах принципов принципам работа работе работы аспектах основах основы тема аспекты".split())
_MAX_COMPARE_WORDS = 96


def _words(text):
    return _WORD.findall(text.casefold().replace("ё", "е"))


def _stem(word):
    # Weak Russian inflection approximation, not a linguistic stemmer.
    if len(word) >= 7 and re.fullmatch("[а-я]+", word):
        return word[:6]
    return word


def _profile(text):
    words = _words(_NUMBERED.sub("", text, count=1))
    content = tuple(_stem(w) for w in words if w not in _STOP and w not in _NEGATIVE)
    return (content, tuple(w for w in words if w.isdecimal()),
            tuple(w for w in words if w in _NEGATIVE))


def _compare(left, right):
    a, an, ap = left
    b, bn, bp = right
    # A repeated generic AI subject versus a pronoun is not new information.
    a = tuple(w for w in a if w != "ии")
    b = tuple(w for w in b if w != "ии")
    if (len(a) > _MAX_COMPARE_WORDS or len(b) > _MAX_COMPARE_WORDS
            or min(len(a), len(b)) < 7 or an != bn):
        return None
    sa, sb = set(a), set(b)
    shared = len(sa & sb)
    if shared < 7 or shared / max(len(sa), len(sb)) < 0.78:
        return None
    ratio = SequenceMatcher(None, a, b, autojunk=False).ratio()
    if ratio < 0.82:
        return None
    if ap != bp:
        return "POLARITY_REVIEW"
    # Reworded repetitions are a conservative quality failure, not a
    # claim that the two propositions are logically equivalent.
    # Different residual content on both sides may be an important contrast
    # (e.g. increasing versus decreasing). Do not automatically reject it.
    if sa - sb and sb - sa:
        return "SIMILARITY_REVIEW"
    return "NEAR_DUPLICATE"


def _topic_terms(topic, section):
    words = _words(topic + " " + section)
    if "ии" in words or (any(w.startswith("искусствен") for w in words)
                         and any(w.startswith("интеллект") for w in words)):
        words += ["ии", "искусственный", "интеллект"]
    return {_stem(w) for w in words
            if len(w) >= 2 and w not in _STOP and w not in _TOPIC_STOP and w not in _NEGATIVE}


def screen(accepted, previous, *, topic, section=""):
    """Screen structural rows against committed/staged rows and each other.

    Input rows use validated integer numbers and complete text. Returns
    only integer references and fixed codes, never private source text.
    Zero topic anchors is a warning, not grounds for rejecting a sentence:
    pronouns, synonyms and legitimate subtopics can lack literal overlap.
    Earlier accepted rows are never removed during selective repair.
    """
    known = [(n, _profile(line)) for n, line in sorted(previous.items())]
    rejected, warnings = {}, []
    anchors = _topic_terms(topic, section)
    hits = 0
    for number, row in sorted(accepted.items()):
        current = _profile(row["line"])
        if anchors.intersection(current[0]):
            hits += 1
        advisory = None
        for old_number, old in known:
            kind = _compare(current, old)
            if kind == "NEAR_DUPLICATE":
                rejected[number] = old_number
                break
            if kind in {"POLARITY_REVIEW", "SIMILARITY_REVIEW"} and (
                    advisory is None or kind == "POLARITY_REVIEW"):
                advisory = (old_number, kind)
        if number not in rejected:
            if advisory is not None:
                warnings.append({"number": number, "related": advisory[0], "code": advisory[1]})
            known.append((number, current))
    if accepted and anchors and not hits and len(accepted) >= 3:
        warnings.append({"number": min(accepted), "related": max(accepted), "code": "TOPIC_ANCHOR_MISSING"})
    return {"rejected": rejected, "warnings": warnings, "topic_hits": hits,
            "checked": len(accepted)}
