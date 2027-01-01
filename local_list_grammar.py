"""Bounded grammar for LOCAL numbered Russian/English prose.

Only validated integers enter GBNF. No user/model text becomes grammar source.
A public synthetic canary checks actual chat-endpoint enforcement.
"""
import requests

_LOOPBACK = {"http://127.0.0.1:8085", "http://127.0.0.1:8088"}


def valid_spec(spec):
    return (type(spec) is tuple and len(spec) == 3
            and all(type(n) is int for n in spec)
            and 1 <= spec[0] <= spec[1] <= 100
            and spec[1] - spec[0] < 10 and 1 <= spec[2] <= 20)


def build(spec):
    if not valid_spec(spec):
        raise ValueError("INVALID_SEGMENT_GRAMMAR_SPEC")
    start, end, minimum = spec
    rows = ' "\\n" '.join(f'"{n}. " sentence' for n in range(start, end + 1))
    required = "word" + " sep word" * (minimum - 1)
    return "\n".join((
        f'root ::= {rows} "\\n"?',
        f'sentence ::= {required} (sep word)* [.!?]',
        "word ::= atom ([-’'] atom)*",
        "atom ::= [A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9]+",
        'sep ::= [,:;]? " " | " — "',
    ))



def valid_outline_spec(spec):
    return valid_spec(spec) and spec[0] == 1 and 2 <= spec[1] <= 10 and spec[2] == 2


def build_outline(spec):
    """Numbered short topic labels, bounded to 2–6 lexical words."""
    if not valid_outline_spec(spec):
        raise ValueError("INVALID_LOCAL_OUTLINE_SPEC")
    rows = ' "\\n" '.join(f'"{n}. " label' for n in range(1, spec[1] + 1))
    return "\n".join((
        f'root ::= {rows} "\\n"?',
        'label ::= word " " word (" " word)? (" " word)? (" " word)? (" " word)? "."',
        "word ::= atom ([-’'] atom)*",
        "atom ::= [A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9]+",
    ))


REVIEW_LABELS = frozenset({"OK", "DUPLICATE", "OFF_TOPIC", "CONTRADICTION", "UNCERTAIN", "LANGUAGE_ERROR", "OVERCLAIM"})


def valid_review_spec(spec):
    return valid_spec(spec) and spec == (1, 1, 1)


def build_review(spec):
    if not valid_review_spec(spec):
        raise ValueError("INVALID_LOCAL_REVIEW_SPEC")
    return 'root ::= "OK" | "DUPLICATE" | "OFF_TOPIC" | "CONTRADICTION" | "UNCERTAIN" | "LANGUAGE_ERROR" | "OVERCLAIM"'


def probe(service):
    """One synthetic, bounded loopback-only request; no private messages.

    A deliberately conflicting request distinguishes a silently ignored
    grammar from enforced output. An unknown/unavailable build fails closed.
    """
    if (not isinstance(service, dict) or service.get("url") not in _LOOPBACK
            or not isinstance(service.get("model"), str)):
        return False
    payload = {
        "model": service["model"],
        "messages": [{"role": "user", "content": "Reply with exactly NO."}],
        "grammar": 'root ::= "OK"',
        "stream": False, "max_tokens": 8, "temperature": 0,
    }
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(service["url"] + "/v1/chat/completions",
                                    json=payload, timeout=(3, 60), allow_redirects=False)
        if response.status_code != 200:
            return False
        data = response.json()
        choice = data["choices"][0]
        return (choice["message"]["content"] == "OK"
                and choice.get("finish_reason") == "stop"
                and not choice["message"].get("tool_calls"))
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return False
