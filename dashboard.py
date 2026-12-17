"""Compact, read-only mobile dashboard view model and renderer."""
from __future__ import annotations

import re

import privacy_policy


_ALLOWED_MEMORY_CATEGORIES = frozenset({
    "preferences", "brain_info", "arch_rules", "dev_rules", "facts",
})
_TASK_STATUSES = ("pending", "active", "interrupted", "completed")
_TASK_PRIORITIES = ("critical", "high", "normal", "low")
_MAX_COUNT = 999_999_999


def _safe_count(value, default=0):
    if type(value) is not int:
        return default
    return min(max(value, 0), _MAX_COUNT)


def _optional_count(value):
    if type(value) is not int or value < 0:
        return None
    return min(value, _MAX_COUNT)


def _safe_label(value, fallback):
    if not isinstance(value, str):
        return fallback
    candidate = value.strip()
    if not candidate:
        return fallback
    if candidate in {fallback, "скрыта", "не выбрана", "неизвестен", "н/д"}:
        return candidate
    if (
        privacy_policy.contains_secret_data(candidate)
        or privacy_policy.contains_personal_data(candidate)
    ):
        return "скрыта"
    candidate = candidate.split("/", 1)[-1].split("?", 1)[0].split("#", 1)[0]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,47}", candidate):
        return fallback
    return candidate


def _safe_process_name(value):
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if (
        not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", candidate)
        or privacy_policy.contains_secret_data(candidate)
        or privacy_policy.contains_personal_data(candidate)
    ):
        return None
    return candidate


def _sanitize_snapshot(snapshot):
    """Validate even caller-supplied snapshots before rendering any value."""
    if not isinstance(snapshot, dict):
        return None

    categories = snapshot.get("memory_categories", {})
    if not isinstance(categories, dict):
        categories = {}
    safe_categories = {
        name: _safe_count(categories[name])
        for name in sorted(_ALLOWED_MEMORY_CATEGORIES)
        if name in categories and type(categories[name]) is int and categories[name] >= 0
    }

    statuses = snapshot.get("task_statuses", {})
    if not isinstance(statuses, dict):
        statuses = {}
    priorities = snapshot.get("task_priorities", {})
    if not isinstance(priorities, dict):
        priorities = {}

    processes = snapshot.get("local_processes", [])
    if not isinstance(processes, (list, tuple, set)):
        processes = []
    safe_processes = []
    for item in processes:
        safe_name = _safe_process_name(item)
        if safe_name and safe_name not in safe_processes:
            safe_processes.append(safe_name)

    candidate_count = snapshot.get("candidate_count")
    if type(candidate_count) is not int or candidate_count < 0:
        candidate_count = None
    else:
        candidate_count = _safe_count(candidate_count)

    tools_total = _safe_count(snapshot.get("tools_total"))
    return {
        "brain": "RUNNING" if snapshot.get("brain") == "RUNNING" else "UNKNOWN",
        "model": _safe_label(snapshot.get("model"), "не выбрана"),
        "selected_model": _safe_label(snapshot.get("selected_model"), "не выбрана"),
        "selection_mode": "MANUAL" if snapshot.get("selection_mode") == "MANUAL" else "AUTO" if snapshot.get("selection_mode") == "AUTO" else "UNKNOWN",
        "selected_layer": _safe_label(snapshot.get("selected_layer"), "неизвестен"),
        "provider": _safe_label(snapshot.get("provider"), "неизвестен"),
        "requests": _safe_count(snapshot.get("requests")),
        "successes": _safe_count(snapshot.get("successes")),
        "failures": _safe_count(snapshot.get("failures")),
        "free_models": _safe_count(snapshot.get("free_models")),
        "memory_total": _optional_count(snapshot.get("memory_total")),
        "memory_categories": safe_categories,
        "task_total": _safe_count(snapshot.get("task_total")),
        "task_statuses": {key: _safe_count(statuses.get(key)) for key in _TASK_STATUSES},
        "task_priorities": {key: _safe_count(priorities.get(key)) for key in _TASK_PRIORITIES},
        "tools_total": tools_total,
        "tools_enabled": min(_safe_count(snapshot.get("tools_enabled")), tools_total),
        "local_processes": safe_processes,
        "mcp_alive": snapshot.get("mcp_alive") is True,
        "candidate_count": candidate_count,
    }


def build_dashboard_snapshot(
    *,
    router_state,
    memory_status,
    tasks,
    tools,
    enabled_tool_names,
    local_processes,
    mcp_alive,
    candidate_count=None,
) -> dict:
    """Build bounded aggregate counts; omit task titles and private content."""
    router_state = router_state if isinstance(router_state, dict) else {}
    memory_status = memory_status if isinstance(memory_status, dict) else {}
    tasks = tasks if isinstance(tasks, list) else []
    tools = tools if isinstance(tools, (list, tuple, set)) else []
    enabled_source = (
        enabled_tool_names
        if isinstance(enabled_tool_names, (list, tuple, set))
        else []
    )
    enabled = {name for name in enabled_source if isinstance(name, str)}

    task_statuses = {key: 0 for key in _TASK_STATUSES}
    task_priorities = {key: 0 for key in _TASK_PRIORITIES}
    valid_task_count = 0
    for task in tasks:
        if not isinstance(task, dict):
            continue
        valid_task_count += 1
        status = task.get("status")
        priority = task.get("priority", "normal")
        if isinstance(status, str) and status in task_statuses:
            task_statuses[status] += 1
        if isinstance(priority, str) and priority in task_priorities:
            task_priorities[priority] += 1

    categories = memory_status.get("categories", {})
    if not isinstance(categories, dict):
        categories = {}
    safe_categories = {
        name: _safe_count(categories[name])
        for name in sorted(_ALLOWED_MEMORY_CATEGORIES)
        if name in categories and type(categories[name]) is int and categories[name] >= 0
    }

    tool_names = []
    for tool in tools:
        try:
            name = tool if isinstance(tool, str) else getattr(tool, "name", None)
        except Exception:
            name = None
        if isinstance(name, str):
            tool_names.append(name)

    process_source = (
        local_processes
        if isinstance(local_processes, (list, tuple, set))
        else []
    )
    safe_processes = []
    for item in process_source:
        safe_name = _safe_process_name(item)
        if safe_name and safe_name not in safe_processes:
            safe_processes.append(safe_name)

    models = router_state.get("models", [])
    free_model_count = len(models) if isinstance(models, (list, tuple, set)) else 0

    snapshot = {
        "brain": "RUNNING",
        "model": _safe_label(router_state.get("active_model"), "не выбрана"),
        "selected_model": router_state.get("model_lock"),
        "selection_mode": router_state.get("controller_mode", "AUTO"),
        "selected_layer": router_state.get("model_lock_layer"),
        "provider": _safe_label(router_state.get("active_provider"), "неизвестен"),
        "requests": _safe_count(router_state.get("total_requests")),
        "successes": _safe_count(router_state.get("successful_requests")),
        "failures": _safe_count(router_state.get("failed_requests")),
        "free_models": _safe_count(free_model_count),
        "memory_total": _optional_count(memory_status.get("total")),
        "memory_categories": safe_categories,
        "task_total": valid_task_count,
        "task_statuses": task_statuses,
        "task_priorities": task_priorities,
        "tools_total": len(tool_names),
        "tools_enabled": sum(1 for name in tool_names if name in enabled),
        "local_processes": safe_processes,
        "mcp_alive": mcp_alive is True,
        "candidate_count": (
            candidate_count
            if type(candidate_count) is int and candidate_count >= 0
            else None
        ),
    }
    return _sanitize_snapshot(snapshot)


def sanitize_dashboard_snapshot(snapshot: dict):
    """Public boundary for consumers that expose dashboard snapshots."""
    return _sanitize_snapshot(snapshot)


def render_dashboard(snapshot: dict) -> str:
    """Render a compact panel after re-validating every displayed value."""
    safe = sanitize_dashboard_snapshot(snapshot)
    if safe is None:
        return "ПАНЕЛЬ BRAIN\nНет данных."

    statuses = safe["task_statuses"]
    priorities = safe["task_priorities"]
    categories = safe["memory_categories"]
    category_text = ", ".join(
        f"{name}:{count}" for name, count in sorted(categories.items())
    ) or "нет данных"
    processes = ", ".join(safe["local_processes"]) or "нет"
    candidates = (
        str(safe["candidate_count"])
        if safe["candidate_count"] is not None
        else "н/д"
    )
    return "\n".join([
        "╔════ PERSONAL AI BRAIN ════╗",
        f"Система: {safe['brain']}",
        f"Выбор: {safe['selection_mode']}",
        f"Выбранная модель: {safe['selected_model']} · {safe['selected_layer']}",
        f"Последняя модель: {safe['model']}",
        f"Последний провайдер: {safe['provider']}",
        (
            f"Запросы: {safe['successes']}/{safe['requests']} OK"
            f" · ошибок {safe['failures']}"
        ),
        f"Free-моделей: {safe['free_models']}",
        (
            f"Память: {safe['memory_total'] if safe['memory_total'] is not None else 'н/д'} записей"
            f" · {category_text}"
        ),
        (
            f"Задачи: {safe['task_total']}"
            f" · ожид. {statuses['pending']}"
            f" · актив. {statuses['active']}"
            f" · пауза {statuses['interrupted']}"
            f" · готово {statuses['completed']}"
        ),
        (
            "Приоритеты: "
            f"critical {priorities['critical']}"
            f" · high {priorities['high']}"
        ),
        f"Инструменты: {safe['tools_enabled']}/{safe['tools_total']} включено",
        f"Кандидаты памяти: {candidates}",
        f"Локальные процессы: {processes}",
        f"MCP filesystem: {'работает' if safe['mcp_alive'] else 'остановлен'}",
        "╚════════════════════════════╝",
    ])
