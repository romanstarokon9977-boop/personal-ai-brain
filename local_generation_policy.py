"""Conservative generation policy for measured, managed LOCAL text requests.

Pure policy: no model calls, persistent data, prompt logging or cloud routing.
The timeout is an HTTP read timeout, not a hard end-to-end deadline.
"""
import math
import re

_GREETING = re.compile(
    r"(?:привет|здравствуй|здравствуйте|доброе утро|добрый день|добрый вечер|hello|hi)[.!? ]*",
    re.IGNORECASE,
)
_ONE_WORD = re.compile(
    r"(?:ответь|ответьте) одним словом:\s*[а-яёa-z0-9-]{1,32}[.! ]*",
    re.IGNORECASE,
)
_EXTENDED = re.compile(
    r"\b(?:подробно|детально|пошагово|развернуто|развёрнуто|объясни|проанализируй|"
    r"напиши|составь|реализуй|код|скрипт|план|json|explain|detailed|step.by.step|"
    r"write|implement|code|script|plan)\b",
    re.IGNORECASE,
)
_STRUCTURED = re.compile(r"\b(?:json|код|скрипт|план|code|script|plan)\b", re.IGNORECASE)


def choose_policy(messages, preflight, window, *, tools=None, continuation=False, segmented=False):
    """Return a numeric output budget only when actual prompt size is known.

    Unknown/custom tool exchanges retain legacy behavior. Explicitly short
    utterances use small ceilings; all other text gets generous ceilings.
    Bounds are initial mobile defaults, to be calibrated on real evidence.
    """
    if tools or not isinstance(preflight, dict) or not preflight.get("fits"):
        return None
    if preflight.get("source") != "server_template":
        return None
    prompt = preflight.get("template_tokens")
    margin = preflight.get("template_margin")
    if (type(prompt) is not int or prompt <= 0 or type(margin) is not int
            or margin < 0 or type(window) is not int or window <= 0):
        return None
    if any(m.get("tool_calls") or m.get("role") not in {"system", "assistant", "user"}
           or not isinstance(m.get("content"), str)
           or "[РЕЗУЛЬТАТ ИНСТРУМЕНТА]" in m["content"] for m in messages):
        return None
    current = next((m for m in reversed(messages) if m.get("role") != "system"), None)
    if current is None or current.get("role") != "user":
        return None
    text = current["content"].strip()
    system = "\n".join(m["content"] for m in messages if m.get("role") == "system")
    # Structured internal prompts can require more output than a short user turn.
    structured = bool(re.search(r"\bjson\b", system, re.IGNORECASE)) or bool(_STRUCTURED.search(text))
    if segmented:
        tier, desired = "segment", 1024
    elif continuation:
        tier, desired = "continuation", 1024
    elif structured:
        tier, desired = "structured", 1536
    elif _ONE_WORD.fullmatch(text):
        tier, desired = "one_word", 32
    elif _GREETING.fullmatch(text):
        tier, desired = "greeting", 64
    elif len(text) > 180 or "\n" in text or _EXTENDED.search(text):
        tier, desired = "extended", 1024
    else:
        tier, desired = "standard", 512
    # Leave additional headroom for server template variation and EOS.
    available = window - prompt - margin - 64
    if available < 32:
        return {"fits": False, "tier": tier, "prompt_tokens": prompt,
                "available_tokens": max(0, available)}
    limit = min(desired, available)
    # Deliberately assume a cold prompt at 6 t/s and decode at 2 t/s,
    # slower than observed on POCO F6. Keep the previous 120 s floor.
    timeout = min(1020, max(120, math.ceil(30 + prompt / 6 + limit / 2)))
    return {"fits": True, "tier": tier, "prompt_tokens": prompt,
            "max_tokens": limit, "read_timeout_s": timeout,
            "available_tokens": available}


def steering_hint(policy):
    """Guide longer answers without overriding explicit user format or owner rules."""
    if not policy or not policy.get("fits") or policy["tier"] not in {
            "standard", "extended", "structured", "continuation"}:
        return None
    target = max(16, int(policy["max_tokens"] * 0.7))
    return {"role": "system", "name": "local_generation_guidance",
            "content": (f"Aim for a complete answer within about {target} output tokens. "
                        "Prioritize required content and requested format. "
                        "Avoid repetition and unnecessary examples; finish before the limit.")}


def format_policy(policy):
    return "  [LOCAL_GENERATION] " + " ".join(f"{k}={v}" for k, v in policy.items())
