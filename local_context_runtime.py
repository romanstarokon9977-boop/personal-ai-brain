"""LOCAL-only token preflight and numeric performance evidence.

No persistent prompt/cache files. No remote requests. The existing character
guard remains a fallback for unsupported or temporarily unavailable endpoints.
The mobile prompt limit is deliberately conservative and is not a latency SLA.
"""
import math
import re
import requests
import moral_core

MOBILE_PROMPT_LIMIT = 1024
TEMPLATE_MARGIN = 16
_DYNAMIC_NAMES = {"memory", "chat_recall", "skill_guidance", "history_summary"}


def managed_service(service, config):
    return (
        isinstance(service, dict) and isinstance(config, dict)
        and type(config.get("ctx_size")) is int and config["ctx_size"] > 0
        and config.get("port") in (8085, 8088)
        and service.get("url") == f"http://127.0.0.1:{config['port']}"
        and bool(config.get("model")) and service.get("model") == config["model"]
    )


def stable_prefix(messages):
    """Stable partition of system blocks; keep all text and dialogue order.

    Never change a tool exchange or reorder non-system dialogue. The controller
    has already projected its system blocks to the front of ordinary LOCAL.
    """
    if any(m.get("tool_calls") or m.get("role") == "tool" for m in messages):
        return list(messages)
    system = [m for m in messages if m.get("role") == "system"]
    dialogue = [m for m in messages if m.get("role") != "system"]
    stable = [m for m in system if m.get("name") not in _DYNAMIC_NAMES]
    dynamic = [m for m in system if m.get("name") in _DYNAMIC_NAMES]
    return stable + dynamic + dialogue


# Intentionally narrow: the text specifies a complete standalone utterance.
# Never apply to open-ended instructions, references or tool interactions.
_STANDALONE = re.compile(
    r"(?:привет|здравствуй|здравствуйте|доброе утро|добрый день|добрый вечер|"
    r"hello|hi)[.!? ]*|(?:ответь|ответьте) одним словом:\s*[а-яёa-z0-9-]{1,32}[.! ]*",
    re.IGNORECASE,
)


def compact_public_context(messages, profile_prefix):
    """Reduce only known framing on ordinary Qwen3 text requests.

    The first system message must exactly match the canonical compact base.
    Unknown/custom prompts, tool interactions and non-string content are left
    untouched. Preserve the full dynamic memory suffix and owner rule text.
    Drop prior dialogue/recall only for narrowly self-contained utterances.
    This projection never mutates stored or caller history.
    """
    original = list(messages)
    canonical = (moral_core.BASE_SYSTEM_INSTRUCTION + "\n\n"
                 + moral_core.LOCAL_MORAL_INSTRUCTIONS)
    if (not original or original[0].get("role") != "system"
            or original[0].get("name") is not None
            or original[0].get("content") != canonical
            or not isinstance(profile_prefix, str) or not profile_prefix
            or any(m.get("tool_calls") or m.get("role") not in {"system", "user", "assistant"}
                   or not isinstance(m.get("content"), str)
                   or "[РЕЗУЛЬТАТ ИНСТРУМЕНТА]" in m["content"]
                   for m in original)):
        return original, {"applied": False, "history_omitted": 0}

    # A separate private block retains the environment; do not cache it.
    profile_compact = (
        "Private profile (use silently): primary language Russian; "
        "environment Android, POCO F6, Termux."
    )
    projected = [{**original[0], "content": moral_core.local_public_prefix()}]
    for msg in original[1:]:
        name = msg.get("name")
        content = msg["content"]
        if msg["role"] == "system":
            if name == "memory" and (
                content == profile_prefix or content.startswith(profile_prefix + "\n")
            ):
                content = profile_compact + content[len(profile_prefix):]
            elif name == "owner_moral_memory" and content.startswith(moral_core.OWNER_MORAL_HEADER):
                content = "Private owner moral preferences:\n" + content[len(moral_core.OWNER_MORAL_HEADER):]
        projected.append({**msg, "content": content} if content != msg["content"] else msg)

    omitted = 0
    # Owner moral context can be attached after the current user message.
    # Inspect the last dialogue message, not the last list element.
    current = next((m for m in reversed(projected) if m["role"] != "system"), None)
    if (current is not None and current["role"] == "user"
            and len(current["content"]) <= 100
            and "\n" not in current["content"]
            and _STANDALONE.fullmatch(current["content"].strip())):
        # Preserve system blocks on both sides of the current request.
        reduced = [m for m in projected if m["role"] == "system"
                   and m.get("name") not in {"chat_recall", "history_summary"}]
        reduced.append(current)
        omitted = len(projected) - len(reduced)
        projected = reduced
    return projected, {"applied": True, "history_omitted": omitted}


def discard_failed_user_turn(messages, current_turn):
    """Remove only the unsuccessful in-memory turn, never matching older text.

    The UI may show a failed request, but a later model dispatch must not
    interpret it as an unanswered part of the next request.
    """
    if current_turn.get("role") != "user":
        return
    messages[:] = [m for m in messages if m is not current_turn]


def count_prompt_tokens(service, messages):
    """Count the server-rendered template, not each message independently.

    A build may use different BOS/template settings during generation, so
    report the measured template count and reserve a separate safety margin.
    """
    url = service.get("url")
    if url not in ("http://127.0.0.1:8085", "http://127.0.0.1:8088"):
        return None
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(url + "/apply-template", json={"messages": messages},
                                    timeout=(2, 3), allow_redirects=False)
            if response.status_code != 200:
                return None
            prompt = response.json().get("prompt")
            if not isinstance(prompt, str) or not prompt:
                return None
            response = session.post(url + "/tokenize",
                                    json={"content": prompt, "add_special": True, "parse_special": True},
                                    timeout=(2, 3), allow_redirects=False)
            if response.status_code != 200:
                return None
            tokens = response.json().get("tokens")
            if not isinstance(tokens, list) or not tokens or not all(type(x) is int and x >= 0 for x in tokens):
                return None
            return len(tokens)
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        return None


def check_budget(service, messages, budget):
    window = budget["window"]
    # Only explicit, measured continuation may use a larger prompt budget.
    prompt_limit = 2816 if budget.get("continuation") is True else MOBILE_PROMPT_LIMIT
    safe_tokens = min(prompt_limit, int(window * 0.8))
    count = count_prompt_tokens(service, messages)
    measured = type(count) is int and count > 0
    return {
        "source": "server_template" if measured else "character_fallback",
        "template_tokens": count if measured else None,
        "token_budget": safe_tokens,
        "template_margin": TEMPLATE_MARGIN,
        "context_chars": budget["context_chars"],
        "char_budget": budget["safe_budget"],
        "fits": (count + TEMPLATE_MARGIN <= safe_tokens if measured
                 else bool(budget["char_fits"]) and budget.get("continuation") is not True),
    }


def format_preflight(report):
    if report["source"] == "server_template":
        return (f"  [LOCAL_CONTEXT] template_tokens={report['template_tokens']} "
                f"margin={report['template_margin']} budget={report['token_budget']} "
                f"fits={report['fits']}")
    return (f"  [LOCAL_CONTEXT] tokenizer unavailable; char_fallback="
            f"{report['context_chars']}/{report['char_budget']} fits={report['fits']}")


def performance_metrics(data):
    """Allow-list only numeric usage/timing fields; never log content."""
    usage = data.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    details = usage.get("prompt_tokens_details")
    details = details if isinstance(details, dict) else {}
    timings = data.get("timings")
    timings = timings if isinstance(timings, dict) else {}
    result = {}
    for key in ("prompt_tokens", "completion_tokens"):
        value = usage.get(key)
        if type(value) is int and value >= 0:
            result[key] = value
    value = details.get("cached_tokens")
    if type(value) is int and value >= 0:
        result["cached_tokens"] = value
    for key in ("cache_n", "prompt_n", "predicted_n", "prompt_ms", "predicted_ms",
                "prompt_per_second", "predicted_per_second"):
        value = timings.get(key)
        if type(value) in (int, float) and math.isfinite(value) and value >= 0:
            result[key] = value
    return result


def format_performance(metrics):
    return "  [LOCAL_PERF] " + (" ".join(f"{k}={v}" for k, v in metrics.items()) or "unavailable")
