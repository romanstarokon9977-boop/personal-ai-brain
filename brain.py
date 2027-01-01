#!/usr/bin/env python3
# -*- coding: utf-8 -*-

# ============================================================
# [01] ЗАГОЛОВОК И ОПИСАНИЕ
# ============================================================

"""
PERSONAL AI BRAIN

Model selection:
    configured OpenRouter / Gemini providers and optional local llama.cpp models

Core capabilities:
    - task-aware model routing and bounded fallback
    - persistent local memory and chat-context management
    - native tools and local MCP filesystem bridge
    - planning, task progress and postcondition verification
    - controlled feedback and self-improvement proposals
    - Russian and English command handling

Privacy boundary:
    persisted memory, cross-chat recall and user-authored skill context are
    restricted to explicitly local model routes. The final model-dispatch layer
    strips those blocks from external routes, including fallback transitions.

HTTP:
    requests is used for model-provider HTTP calls.
"""


# ============================================================
# [02] ИМПОРТЫ
# ============================================================

import logging
import os
import sys
import importlib.util
import time
from contextvars import ContextVar
import json
import offline_mode
import terminal_ui

if __name__ == "__main__":
    terminal_ui.configure(diagnostics="--debug" in sys.argv[1:])

# Install the offline guard before other Brain modules are imported.
if __name__ == "__main__" and "--offline" in sys.argv[1:]:
    offline_mode.enable()

# Establish the private Termux data boundary before importing modules that
# bind persistent-store paths. Migration is idempotent and fails closed.
if os.environ.get("PREFIX", "").endswith("/com.termux/files/usr"):
    from runtime_storage import ensure_private_runtime_storage, RuntimeStorageError
    try:
        _storage_result = ensure_private_runtime_storage(
            project_root=os.path.dirname(os.path.abspath(__file__))
        )
        _migrated_count = int(_storage_result.get("migrated_files", 0))
        if _migrated_count:
            print(f"🔐 Private storage migration verified: {_migrated_count} file(s)")
        else:
            terminal_ui.diagnostic("🔐 Private runtime storage ready")
    except RuntimeStorageError as storage_error:
        print("⛔ Private runtime storage migration failed: " + str(storage_error))
        raise SystemExit(2)

import requests

import verifier
import goal_verifier
import planner
import task_manager
import execution_engine
import chat_system
from input_collector import _collect_multiline_input, _collect_burst_input

from collections import defaultdict
from memory.memory_core import load_memory, add_memory, show_memory, show_all_memory, find_memory, status_memory, clear_memory, get_relevant_memory, LOCAL_PROFILE_PREFIX, update_memory_entry, _load_raw, delete_memory, _normalize_words, _score_entry, load_entries_for_fact_extraction, MEMORY_FILE
from memory.fact_extractor import (process_extraction_flow, load_candidates, save_candidate, approve_candidate, clear_candidates, detect_fact_candidate, is_explicit_memory_request, CandidateQueueError, resolve_candidate_id)
from memory.read_only_audit import audit_memory, inspect_memory_entry
import mcp_bridge
import tool_registry
import context_manager
import local_context_runtime
import local_generation_policy
import local_continuation
import local_segmented_list
import local_live_control
import local_list_grammar
import architecture_recall
from memory.memory_core import read_architecture_records, MemoryReadError
import local_kv_cache
import privacy_policy
from providers import CallableProviderAdapter, ProviderCapabilities, ProviderRegistry, normalize_error_code
import project_context
import context_personalization
import dashboard as brain_dashboard
from mobile_dashboard import start_mobile_dashboard
import self_inspection
import integrity_audit
import module_manager
import execution_intent
import autonomy_controller
import moral_core
import owner_authority_controller
import mode_manager
import action_audit
import git_readonly
import skills_manager
from command_menu import render_command_menu
from intent_resolver import read_only_command, model_command, mode_command, cloud_model_id, inspection_command, chat_task_command, memory_command, memory_edit_request, categorized_memory_request, moral_principles_read_request
import tool_catalog as phase4_tool_catalog
import tool_proposals as phase4_tool_proposals
import tool_proposal_manager as phase4_proposal_manager
import tool_proposal_commands as phase4_proposal_commands

# Глобальный реестр инструментов — источник истины для схемы и безопасности
REGISTRY = tool_registry.create_default_registry()
TOOL_PROPOSAL_MANAGER = None
ACTIVE_MODE = "conversation"
_CLOUD_PERSONAL_CONSENT_ACTIVE = ContextVar(
    "cloud_personal_consent_active", default=False
)


# ============================================================
# [03] ОСНОВНЫЕ НАСТРОЙКИ
# ============================================================

BASE_URL = "https://openrouter.ai/api/v1"

# ============================================================
# [03b] GEMINI API (прямой доступ, бесплатный tier)
# ============================================================
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODELS = {
    "gemini-3.7-flash": "gemini-3.7-flash",
    "gemini-3.6-flash": "gemini-3.6-flash",
    "gemini-3.5-flash": "gemini-3.5-flash",
    "gemini-3.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite": "gemini-3.1-flash-lite",
    "gemini-3.8-flash": "gemini-3.8-flash",
    # Удобные короткие алиасы для ручного переключения
    "3.7-flash": "gemini-3.7-flash",
    "3.7": "gemini-3.7-flash",
    "3.6-flash": "gemini-3.6-flash",
    "3.6": "gemini-3.6-flash",
    "3.5-flash": "gemini-3.5-flash",
    "3.5": "gemini-3.5-flash",
    "3.5-lite": "gemini-3.5-flash-lite",
    "lite": "gemini-3.5-flash-lite",
    "3.1-lite": "gemini-3.1-flash-lite",
    "3.8-flash": "gemini-3.8-flash",
    "3.8": "gemini-3.8-flash",
}
GEMINI_DEFAULT_MODEL = "gemini-3.7-flash"
GEMINI_FALLBACK_CHAIN = [
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]
GEMINI_DEFAULT_MODEL = "gemini-3.7-flash"


PRIMARY_MODEL = "nvidia/nemotron-3-super-120b-a12b:free"

FREE_ROUTER = "openrouter/free"

# Таймаут полного запроса к модели.
# Оставляем достаточно большим для медленных Free-провайдеров.
REQUEST_TIMEOUT = 90

# Таймаут получения списка моделей.
MODELS_TIMEOUT = 30

# Сколько секунд ждать модель при обычном запросе
# до перехода к следующему кандидату.
MODEL_RESPONSE_TIMEOUT = 35

# Прогрев должен быть коротким и не резервировать полный лимит модели.
WARMUP_MAX_TOKENS = 64

# Отдельный таймаут для локальных llama-server.
# Локальные модели на смартфоне могут генерировать ответ дольше API.
LOCAL_MODEL_RESPONSE_TIMEOUT = 120

# После 429 модель временно исключается из маршрутизации.
MODEL_429_COOLDOWN = 45

# Модели, структурно неподходящие для обычного API (НЕ временный бан)
BLOCKED_MODELS = {
    "thinkingmachines/inkling:free",
    "thinkingmachines/inkling-small:free",
    "nvidia/nemotron-3.5-content-safety:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
}

MAX_HISTORY_API = 150
MAX_HISTORY_LOCAL = 24

MAX_CANDIDATES = 10

GLM_COOLDOWN = 60


# ============================================================
# [04] API KEY
# ============================================================

API_KEY = os.environ.get(
    "OPENROUTER_API_KEY",
    ""
).strip()

if not API_KEY and not offline_mode.is_enabled():

    print()
    print("=" * 64)
    print("ОШИБКА: OPENROUTER_API_KEY не найден.")
    print("=" * 64)
    print()
    print("Проверь переменную:")
    print()
    print("echo $OPENROUTER_API_KEY")
    print()

    sys.exit(1)


# ============================================================
# [05] СОСТОЯНИЕ РОУТЕРА
# ============================================================

state = {

    "models": [],

    "active_model": None,

    "active_provider": None,

    "last_glm_failure": 0,

    "total_requests": 0,

    "successful_requests": 0,

    "failed_requests": 0,

    "model_stats": {},

    "controller_mode": "AUTO",

    "model_lock": None,

    "model_lock_type": None,

    "model_lock_layer": None
}


def load_stats():
    """
    Загружает статистику моделей с диска.
    """
    stats_file = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "router_stats.json"
    )

    if not os.path.exists(stats_file):
        return

    try:
        with open(
            stats_file,
            "r",
            encoding="utf-8"
        ) as file:
            saved = json.load(file)

        if isinstance(saved, dict):
            state["model_stats"] = saved.get(
                "model_stats",
                {}
            )

            # Миграция: добавить error_types в старые записи
            for mid, mdata in state["model_stats"].items():
                if isinstance(mdata, dict):
                    if "error_types" not in mdata:
                        mdata["error_types"] = {}
                    if "last_status_code" not in mdata:
                        mdata["last_status_code"] = None

            state["total_requests"] = saved.get(
                "total_requests",
                0
            )

            state["successful_requests"] = saved.get(
                "successful_requests",
                0
            )

            state["failed_requests"] = saved.get(
                "failed_requests",
                0
            )

    except Exception as error:
        print(
            f"⚠ Не удалось загрузить статистику: {error}"
        )


_last_stats_save_time = 0
_stats_save_interval = 30  # секунд между записями на диск
_pending_stats_write = False

BRAIN_LOG_FILE = "brain.log"


def classify_error(error_text):
    """Классифицирует ошибку в одну из категорий для Self-Diagnostic."""
    if not error_text:
        return "UNKNOWN"
    
    error_str = str(error_text)

    # Stable provider-adapter categories.
    if error_str in {
        "RATE_LIMIT", "TIMEOUT", "TRANSIENT", "AUTH",
        "INVALID_REQUEST", "EMPTY_RESPONSE", "PROVIDER_ERROR",
        "PROVIDER_NOT_REGISTERED",
    }:
        return error_str

    # RATE_LIMIT
    if "429" in error_str or "RATE_LIMIT" in error_str:
        return "RATE_LIMIT"
    
    # TIMEOUT
    if "TIMEOUT" in error_str:
        return "TIMEOUT"

    # SSL_ERROR
    if any(x in error_str for x in ["SSLError", "SSL_ERROR", "SSLEOFError", "[SSL:"]):
        return "SSL_ERROR"

    # NETWORK_ERROR
    if any(x in error_str for x in ["ConnectionError", "Max retries exceeded", "Connection refused", "Connection reset", "Network is unreachable", "Name or service not known"]):
        return "NETWORK_ERROR"

    # VERIFIER_ERROR
    if "VERIFIER" in error_str:
        return "VERIFIER_ERROR"
    
    # LOCAL_ERROR
    if "LOCAL_SERVER" in error_str or "LOCAL_HTTP" in error_str:
        return "LOCAL_ERROR"
    
    # SHELL_ERROR
    if "COMMAND_NOT_ALLOWED" in error_str:
        return "SHELL_ERROR"
    
    # FILE_ERROR
    if any(x in error_str for x in ["PATH_NOT_ALLOWED", "NOT_A_FILE", "READ_ERROR", "WRITE_ERROR", "FILE_ALREADY_EXISTS"]):
        return "FILE_ERROR"
    
    # PARSE_ERROR
    if "INVALID_TOOL_ARGUMENTS" in error_str or "TOOL_CALL_MISSING_NAME" in error_str:
        return "PARSE_ERROR"
    
    # TOOL_ERROR
    if "TOOL" in error_str or "TOOL_BRIDGE" in error_str:
        return "TOOL_ERROR"
    
    # API_ERROR
    if "HTTP_" in error_str:
        return "API_ERROR"
    
    # MODEL_ERROR
    if "Пустой ответ" in error_str or "empty" in error_str.lower():
        return "MODEL_ERROR"
    
    return "UNKNOWN"


def log_decision(task, layer, model_id, actual_model, ok, elapsed, error=None):
    """
    Пишет одну строку в brain.log о решении роутера.
    Не должен ронять основной поток при ошибке записи.
    """
    try:
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")

        if ok:
            line = (
                f"{timestamp} | OK    | task={task} | layer={layer} | "
                f"requested={model_id} | actual={actual_model} | "
                f"time={elapsed:.2f}s\n"
            )
        else:
            error_type = classify_error(error)
            line = (
                f"{timestamp} | ERROR | task={task} | layer={layer} | "
                f"requested={model_id} | error_type={error_type} | error={error}\n"
            )
            # Learning Core: подсчёт типов ошибок для маршрутизации
            try:
                if model_id:
                    m_stats = get_model_stats(model_id)
                    et = m_stats.get("error_types", {})
                    et[error_type] = et.get(error_type, 0) + 1
                    m_stats["error_types"] = et
            except Exception:
                pass

        with open(BRAIN_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)

    except Exception:
        pass


def save_stats_debounced():
    """
    Сохраняет статистику не чаще раза в _stats_save_interval секунд,
    чтобы не писать на flash-память при каждом успешном ответе.
    Финальная гарантированная запись происходит при выходе и при сбросе.
    """
    global _last_stats_save_time, _pending_stats_write

    now = time.time()

    if now - _last_stats_save_time >= _stats_save_interval:
        save_stats()
        _last_stats_save_time = now
        _pending_stats_write = False
    else:
        _pending_stats_write = True


def save_stats():
    """
    Сохраняет статистику моделей на диск.
    """
    stats_file = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "router_stats.json"
    )

    try:
        data = {
            "version": 1,
            "total_requests":
                state["total_requests"],
            "successful_requests":
                state["successful_requests"],
            "failed_requests":
                state["failed_requests"],
            "model_stats":
                state["model_stats"]
        }

        temp_file = stats_file + ".tmp"

        with open(
            temp_file,
            "w",
            encoding="utf-8"
        ) as file:
            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=2
            )

        os.replace(
            temp_file,
            stats_file
        )

    except Exception as error:
        print(
            f"⚠ Не удалось сохранить статистику: {error}"
        )


def get_model_stats(model_id):
    """
    Безопасно получить статистику конкретной модели.
    """

    if model_id not in state["model_stats"]:

        state["model_stats"][model_id] = {
            "success": 0,
            "fail": 0,
            "total_time": 0.0,
            "rate_429": 0,
            "cooldown_until": 0,
            "last_error": None,
            "error_types": {},
            "empty_streak": 0,
            "empty_cooldown_until": 0,
            "last_status_code": None
        }

    return state["model_stats"][model_id]


# ============================================================


# [06] HTTP GET — СПИСОК МОДЕЛЕЙ
# ============================================================

def get_models_api():

    """
    Получение списка моделей.

    Авторизация здесь НЕ нужна.
    Используем requests.
    """

    if offline_mode.is_enabled():
        return None
    url = BASE_URL + "/models"

    try:

        response = requests.get(
            url,
            timeout=MODELS_TIMEOUT,
            headers={
                "Accept": "application/json"
            }
        )

        return response

    except requests.RequestException as error:

        print()
        print(
            "Ошибка соединения с OpenRouter:"
        )

        print(
            str(error)
        )

        return None


# ============================================================
# [07] ПОЛУЧЕНИЕ FREE-МОДЕЛЕЙ
# ============================================================

FREE_MODELS_CACHE = []


def get_free_models(force_refresh=False):

    global FREE_MODELS_CACHE

    if offline_mode.is_enabled():
        return []
    if FREE_MODELS_CACHE and not force_refresh:

        return FREE_MODELS_CACHE

    print()
    print(
        "Получаю актуальные бесплатные модели..."
    )

    response = get_models_api()

    if response is None:

        return []

    if response.status_code != 200:

        print(
            f"OpenRouter HTTP {response.status_code}"
        )

        return []

    try:

        data = response.json()

    except Exception as error:

        print(
            "Ошибка JSON:",
            error
        )

        return []

    models = data.get(
        "data",
        []
    )

    free_models = []

    for model in models:

        model_id = str(
            model.get(
                "id",
                ""
            )
        )

        if not model_id.endswith(
            ":free"
        ):

            continue

        pricing = model.get(
            "pricing",
            {}
        )

        prompt = str(
            pricing.get(
                "prompt",
                ""
            )
        )

        completion = str(
            pricing.get(
                "completion",
                ""
            )
        )

        try:

            prompt_zero = (
                float(prompt) == 0
            )

            completion_zero = (
                float(completion) == 0
            )

        except Exception:

            prompt_zero = False
            completion_zero = False

        if (
            prompt_zero
            and completion_zero
        ):

            free_models.append(
                model
            )

    state["models"] = free_models

    
    # Добавляем Gemini (прямой API, бесплатный tier) если ключ есть
    if GEMINI_API_KEY:
        for gemini_id in GEMINI_MODELS:
            # Проверяем, что ещё не добавлена
            if not any(m.get("id") == gemini_id for m in free_models):
                free_models.append({
                    "id": gemini_id,
                    "name": f"Gemini ({gemini_id})",
                    "provider": "google",
                    "layer": "GEMINI",
                    "context_length": 1000000,
                    "pricing": {"prompt": "0", "completion": "0"},
                })

    FREE_MODELS_CACHE = free_models

    return FREE_MODELS_CACHE


# ============================================================
# [08] ОПРЕДЕЛЕНИЕ ТИПА ЗАДАЧИ
# ============================================================

def detect_task(text):

    text = text.lower()

    def has_keyword(word):
        if word == "бот":
            import re
            return bool(
                re.search(
                    r"(?<![а-яёa-z0-9])бот(?![а-яёa-z0-9])",
                    text,
                    re.IGNORECASE
                )
            )

        if word.isascii() and word.isalpha():
            import re
            return bool(
                re.search(
                    rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])",
                    text,
                    re.IGNORECASE
                )
            )

        return word in text

    code_words = [
        "python",
        "javascript",
        "typescript",
        "java",
        "c++",
        "c#",
        "html",
        "css",
        "sql",
        "bash",
        "shell",
        "termux",
        "telegram bot",
        "telegram-бот",
        "телеграм бот",
        "бот",
        "api",
        "json",
        "github",
        "git",
        "код",
        "скрипт",
        "программа",
        "программирование",
        "отлад",
        "debug"
    ]

    reasoning_words = [
        "проанализируй",
        "анализ",
        "сравни",
        "сравнение",
        "почему",
        "причина",
        "стратегия",
        "рассуждение",
        "логика",
        "реши",
        "решение",
        "разбери",
        "исследуй",
        "пошагово"
    ]

    data_words = [
        "data",
        "данные",
        "dataset",
        "датасет",
        "pandas",
        "numpy",
        "excel",
        "csv",
        "таблиц",
        "database",
        "база данных",
        "machine learning",
        "машинное обучение",
        "ml"
    ]

    writing_words = [
        "напиши письмо",
        "сообщение",
        "отклик",
        "резюме",
        "пост",
        "статья",
        "описание",
        "перепиши",
        "исправь текст",
        "сделай текст",
        "переведи",
        "перевод"
    ]

    creative_words = [
        "стих",
        "стихотворение",
        "рассказ",
        "история",
        "сценарий",
        "песня",
        "придумай",
        "креатив",
        "сюжет"
    ]

    if any(
        has_keyword(word)
        for word in code_words
    ):

        return "code"

    if any(
        has_keyword(word)
        for word in data_words
    ):

        return "data"

    if any(
        has_keyword(word)
        for word in reasoning_words
    ):

        return "reasoning"

    if any(
        has_keyword(word)
        for word in writing_words
    ):

        return "writing"

    if any(
        has_keyword(word)
        for word in creative_words
    ):

        return "creative"

    return "general"


# ============================================================
# [09] РЕЙТИНГ МОДЕЛИ
# ============================================================

def score_model(model, task):

    model_id = str(
        model.get(
            "id",
            ""
        )
    ).lower()

    description = str(
        model.get(
            "description",
            ""
        )
    ).lower()

    context = model.get(
        "context_length",
        0
    ) or 0

    score = 0

    # Приоритет текущей главной модели (PRIMARY_MODEL)
    if (
        model.get("id")
        == PRIMARY_MODEL
    ):

        score += 1_000_000

    # Сильные модели
    strong_words = [
        "gpt-oss",
        "qwen3",
        "deepseek",
        "minimax",
        "nemotron",
        "kimi",
        "mistral"
    ]

    for word in strong_words:

        if word in model_id:

            score += 10_000

    # Код — сильный приоритет специализированных моделей.
    if task == "code":

        for word in [
            "coder",
            "coding",
            "code",
            "programming",
            "agent"
        ]:

            if word in model_id:
                score += 20_000

            if word in description:
                score += 5_000

    # Reasoning — сильный приоритет специализированных моделей.
    if task == "reasoning":

        for word in [
            "reasoning",
            "think",
            "math",
            "agent"
        ]:

            if word in model_id:
                score += 20_000

            if word in description:
                score += 5_000

    # Data — сильный приоритет моделей для данных и исследований.
    if task == "data":

        for word in [
            "reasoning",
            "data",
            "research",
            "agent",
            "math"
        ]:

            if word in model_id:
                score += 20_000

            if word in description:
                score += 5_000

    # Большой контекст
    if context >= 1_000_000:

        score += 1_000

    elif context >= 500_000:

        score += 700

    elif context >= 200_000:

        score += 400

    elif context >= 100_000:

        score += 200

    # История успеха
    stats = state[
        "model_stats"
    ].get(
        model.get("id"),
        {}
    )

    success = stats.get(
        "success",
        0
    )

    fail = stats.get(
        "fail",
        0
    )

    total_time = stats.get(
        "total_time",
        0.0
    )

    # История влияет на рейтинг постепенно.
    # Успех повышает доверие, но не делает модель фаворитом после одного ответа.
    score += success * 50

    # Ошибка сильнее успеха снижает доверие.
    score -= fail * 75

    # Learning Core: разные типы ошибок имеют разный вес
    error_types = stats.get("error_types", {})
    # Ошибки модели — сильно снижают рейтинг
    score -= error_types.get("MODEL_ERROR", 0) * 50
    score -= error_types.get("TIMEOUT", 0) * 40
    score -= error_types.get("API_ERROR", 0) * 30
    # Ошибки парсинга — частично вина модели
    score -= error_types.get("PARSE_ERROR", 0) * 25
    # Ошибки инструментов/верификатора — не вина модели, минимальный штраф
    score -= error_types.get("VERIFIER_ERROR", 0) * 5
    score -= error_types.get("TOOL_ERROR", 0) * 5
    score -= error_types.get("SHELL_ERROR", 0) * 5
    score -= error_types.get("FILE_ERROR", 0) * 5

    # 429 дополнительно снижает доверие к модели.
    rate_429 = stats.get(
        "rate_429",
        0
    )

    score -= rate_429 * 150

    # --------------------------------------------------------
    # АДАПТИВНАЯ СКОРОСТЬ
    # --------------------------------------------------------
    # Используем среднее время только после успешных запросов.
    # Чем быстрее модель, тем больше бонус.
    if success > 0 and total_time > 0:

        avg_time = total_time / success

        if avg_time <= 5:
            score += 500

        elif avg_time <= 10:
            score += 400

        elif avg_time <= 20:
            score += 300

        elif avg_time <= 30:
            score += 200

        elif avg_time <= 45:
            score += 100

    return score


# ============================================================
# [10] ФОРМИРОВАНИЕ СПИСКА КАНДИДАТОВ
# ============================================================

def rank_models(task):

    models = get_free_models()

    if not models:

        return []

    ranked = []

    for model in models:

        model_id = model.get(
            "id",
            ""
        )

        # Любая модель временно исключается после 429
        stats = state[
            "model_stats"
        ].get(
            model_id,
            {}
        )

        # Исключаем структурно неподходящие модели
        if model_id in BLOCKED_MODELS:
            continue

        # Модели с неработающим tools-роутингом (TTL 1ч после ошибки) — вне выбора
        if stats.get("tools_unsupported_until", 0) > time.time():
            continue

        # Модели с активным empty-cooldown — вне выбора
        if stats.get("empty_cooldown_until", 0) > time.time():
            continue

        cooldown_until = stats.get(
            "cooldown_until",
            0
        )

        if cooldown_until > time.time():

            remaining = max(
                0,
                int(
                    cooldown_until
                    - time.time()
                )
            )

            continue

        score = score_model(
            model,
            task
        )

        ranked.append(
            (
                score,
                model
            )
        )

    ranked.sort(
        key=lambda item: item[0],
        reverse=True
    )

    return [
        model
        for score, model
        in ranked
    ][:MAX_CANDIDATES]


# ============================================================
# [11] ЗАПРОС К AI-МОДЕЛИ
# ============================================================


def _http_error_diagnostics(response, gateway):
    """Return bounded, non-secret HTTP error details for model routing diagnostics."""
    details = {"provider": gateway}
    body = None
    try:
        body = response.json()
    except Exception:
        pass

    error_data = body.get("error", body) if isinstance(body, dict) else None
    if isinstance(error_data, dict):
        message = error_data.get("message")
        status = error_data.get("status")
        code = error_data.get("code")
        if message:
            details["detail"] = str(message)[:500]
        if status:
            details["provider_status"] = str(status)[:120]
        if code is not None:
            details["provider_code"] = str(code)[:80]

        metadata = error_data.get("metadata")
        if isinstance(metadata, dict):
            for source_key, target_key, limit in (
                ("provider_name", "upstream_provider", 120),
                ("limit_source", "limit_source", 120),
                ("retry_after_seconds", "retry_after_seconds", 40),
            ):
                value = metadata.get(source_key)
                if value is not None and isinstance(value, (str, int, float)):
                    details[target_key] = str(value)[:limit]

            # OpenRouter may put the upstream provider's raw rejection here,
            # while error.message only contains a generic gateway summary.
            upstream_detail = metadata.get("raw") or metadata.get("provider_message")
            if upstream_detail is not None:
                details["upstream_detail"] = str(upstream_detail)[:500]

    headers = getattr(response, "headers", {})
    try:
        retry_after = headers.get("Retry-After")
    except Exception:
        retry_after = None
    if isinstance(retry_after, (str, int, float)) and "retry_after_seconds" not in details:
        details["retry_after_seconds"] = str(retry_after)[:40]

    if "detail" not in details:
        response_text = getattr(response, "text", "")
        if isinstance(response_text, str) and response_text:
            details["detail"] = response_text[:500]

    return details


def _controller_attempt_record(layer, requested_model, result):
    """Normalize one failed model attempt without discarding provider diagnostics."""
    record = {
        "layer": layer,
        "model": result.get("model") or requested_model,
        "error": result.get("error", "MODEL_REQUEST_FAILED"),
        "provider": result.get("provider") or (
            "Google Gemini" if layer == "GEMINI" else
            "OpenRouter" if layer == "API" else layer
        ),
    }
    for key in (
        "upstream_provider",
        "detail",
        "upstream_detail",
        "provider_status",
        "provider_code",
        "limit_source",
        "retry_after_seconds",
    ):
        if result.get(key) is not None:
            record[key] = result[key]
    return record


def _format_execution_model_error(result):
    """Format a concise user-facing summary of a failed analysis/plan request."""
    parts = [str(result.get("error", "MODEL_REQUEST_FAILED"))]
    for key, label in (
        ("model", "модель"),
        ("provider", "канал"),
        ("upstream_provider", "провайдер"),
        ("detail", "причина"),
        ("upstream_detail", "ответ провайдера"),
    ):
        value = result.get(key)
        if value:
            parts.append(f"{label}={str(value)[:300]}")

    attempts = result.get("attempts") or []
    if attempts:
        summaries = []
        for attempt in attempts[:6]:
            item = f'{attempt.get("model", "?")} [{attempt.get("provider", attempt.get("layer", "?"))}]'
            item += f' → {attempt.get("error", "ошибка")}'
            if attempt.get("upstream_provider"):
                item += f' ({attempt["upstream_provider"]})'
            if attempt.get("detail"):
                item += f': {str(attempt["detail"])[:160]}'
            if attempt.get("upstream_detail"):
                item += f' [upstream: {str(attempt["upstream_detail"])[:160]}]'
            summaries.append(item)
        if len(attempts) > 6:
            summaries.append(f"+ ещё {len(attempts) - 6}")
        parts.append("попытки: " + "; ".join(summaries))
    return " | ".join(parts)


def ask_gemini_model(model_id, messages, tools=None, max_tokens=None):
    """Запрос к Gemini API напрямую через OpenAI-совместимый эндпоинт."""
    if offline_mode.is_enabled():
        return False, {"error": "OFFLINE_REMOTE_BLOCKED"}
    if not GEMINI_API_KEY:
        return False, {"error": "GEMINI_API_KEY не установлен"}

    # Преобразуем model_id в реальное имя модели Gemini
    actual_model = GEMINI_MODELS.get(model_id, model_id)

    url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"

    headers = {
        "Authorization": f"Bearer {GEMINI_API_KEY}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": actual_model,
        "messages": messages,
        "stream": False,
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if tools:
        payload["tools"] = tools

    started = time.time()
    try:
        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=MODEL_RESPONSE_TIMEOUT,
        )
        elapsed = time.time() - started

        stats = get_model_stats(model_id)

        # ----------------------------------------------------
        # ЛИМИТ ЗАПРОСОВ (429) И ПЕРЕГРУЗКА (503) - cooldown и сброс lock
        # ----------------------------------------------------
        if response.status_code in (429, 503):
            stats["fail"] += 1
            err_code = f"HTTP_{response.status_code}"
            if response.status_code == 429:
                stats["rate_429"] = stats.get("rate_429", 0) + 1
            else:
                stats["fail_503"] = stats.get("fail_503", 0) + 1

            stats["last_error"] = err_code
            stats["cooldown_until"] = time.time() + MODEL_429_COOLDOWN

            if state.get("model_lock") == model_id:
                state["model_lock"] = None
                state["model_lock_type"] = None
                state["model_lock_layer"] = None
                terminal_ui.diagnostic(f"  🔓 Сброшен model_lock с {model_id} из-за {err_code}")

            return False, {
                "error": err_code,
                "time": elapsed,
                "model": model_id,
                **_http_error_diagnostics(response, "Google Gemini"),
            }

        # ----------------------------------------------------
        # СЕРВЕРНЫЕ ОШИБКИ (5xx, кроме 503)
        # ----------------------------------------------------
        if response.status_code >= 500:
            stats["fail"] += 1
            stats["last_error"] = f"HTTP_{response.status_code}"
            return False, {
                "error": f"HTTP_{response.status_code}",
                "time": elapsed,
                "model": model_id,
                **_http_error_diagnostics(response, "Google Gemini"),
            }

        # Tools-несовместимость роутинга: провайдер не принимает tools для модели
        # (перманентное свойство роутинга на момент запроса) — мягкий флаг TTL 1ч
        if response.status_code == 400 and "tool use" in (response.text or "").lower():
            stats["fail"] += 1
            stats["tools_unsupported_until"] = time.time() + 3600
            stats["last_error"] = "TOOLS_NOT_SUPPORTED"
            if state.get("model_lock") == model_id:
                state["model_lock"] = None
                terminal_ui.diagnostic(f"  🔓 Сброшен model_lock с {model_id} (no tools support)")
            return False, {
                "error": "TOOLS_NOT_SUPPORTED",
                "time": elapsed,
                "model": model_id,
            }

        if response.status_code != 200:
            stats["fail"] += 1
            stats["last_error"] = f"HTTP_{response.status_code}"
            return False, {
                "error": f"HTTP_{response.status_code}",
                "time": elapsed,
                "model": model_id,
            }

        try:
            data = response.json()
        except Exception:
            return False, {
                "error": "Gemini вернул некорректный JSON",
                "time": elapsed,
                "model": model_id,
            }

        # ----------------------------------------------------
        # УСПЕХ: плоский контракт Brain
        # ----------------------------------------------------
        choices = data.get("choices", [])
        if not choices:
            stats["fail"] += 1
            stats["empty_streak"] = stats.get("empty_streak", 0) + 1
            if stats["empty_streak"] >= 2:
                stats["empty_cooldown_until"] = time.time() + 1800
                stats["last_error"] = "EMPTY_STREAK_COOLDOWN"
            return False, {
                "error": "Пустой ответ модели",
                "time": elapsed,
                "model": model_id,
            }

        message = choices[0].get("message", {})
        answer = message.get("content", "") or ""
        tool_calls = message.get("tool_calls", None)

        if not answer and not tool_calls:
            stats["fail"] += 1
            stats["empty_streak"] = stats.get("empty_streak", 0) + 1
            if stats["empty_streak"] >= 2:
                stats["empty_cooldown_until"] = time.time() + 1800
                stats["last_error"] = "EMPTY_STREAK_COOLDOWN"
            return False, {
                "error": "Пустой ответ модели",
                "time": elapsed,
                "model": model_id,
            }

        stats["success"] += 1
        stats["total_time"] += elapsed
        stats["empty_streak"] = 0
        stats["empty_cooldown_until"] = 0
        return True, {
            "answer": answer,
            "model": data.get("model", model_id),
            "provider": "Google Gemini",
            "time": elapsed,
            "tool_calls": tool_calls,
        }

    except requests.exceptions.Timeout:
        return False, {"error": "TIMEOUT", "time": time.time() - started, "model": model_id}
    except Exception as e:
        return False, {"error": str(e)[:200], "time": time.time() - started, "model": model_id}

def ask_model(
    model_id,
    messages,
    tools=None,
    max_tokens=None
):

    if offline_mode.is_enabled():
        return False, {"error": "OFFLINE_REMOTE_BLOCKED"}
    url = (
        BASE_URL
        + "/chat/completions"
    )

    payload = {

        "model": model_id,

        "messages": messages,

        "stream": False
    }

    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    if tools:
        payload["tools"] = tools

    headers = {

        "Authorization":
            "Bearer " + API_KEY,

        "Content-Type":
            "application/json",

        "Accept":
            "application/json"
    }

    started = time.time()

    response = None
    last_error = None

    for attempt in range(2):

        try:

            response = requests.post(

                url,

                headers=headers,

                json=payload,

                timeout=MODEL_RESPONSE_TIMEOUT
            )

            break

        except requests.Timeout:

            last_error = "TIMEOUT"

        except requests.RequestException as error:

            last_error = str(error)

    if response is None:

        elapsed = (
            time.time()
            - started
        )

        return False, {

            "error":
                last_error,

            "time":
                elapsed
        }

    elapsed = (
        time.time()
        - started
    )

    # --------------------------------------------------------
    # УСПЕХ
    # --------------------------------------------------------
    # RATE LIMIT (429) - cooldown
    # --------------------------------------------------------

    if response.status_code == 429:

        stats = get_model_stats(model_id)

        stats["rate_429"] += 1
        stats["cooldown_until"] = time.time() + MODEL_429_COOLDOWN
        stats["last_error"] = "429_RATE_LIMIT"
        stats["last_status_code"] = 429

        # Сбрасываем lock при 429, чтобы controller_route выбрал другую модель
        if state.get("model_lock") == model_id:
            state["model_lock"] = None
            state["model_lock_type"] = None
            state["model_lock_layer"] = None

        return False, {
            "error": "429",
            "time": elapsed,
            "model": model_id,
            **_http_error_diagnostics(response, "OpenRouter"),
        }

    # --------------------------------------------------------
    # СЕРВЕРНЫЕ ОШИБКИ (5xx)
    # --------------------------------------------------------

    if response.status_code >= 500:

        stats = get_model_stats(model_id)

        stats["fail"] += 1
        stats["last_error"] = f"HTTP_{response.status_code}"
        stats["last_status_code"] = response.status_code

        return False, {
            "error": f"HTTP_{response.status_code}",
            "time": elapsed,
            "model": model_id,
            **_http_error_diagnostics(response, "OpenRouter"),
        }

    # --------------------------------------------------------
    # УСПЕХ
    # --------------------------------------------------------

    if response.status_code == 200:

        try:

            data = response.json()

        except Exception:

            return False, {

                "error":
                    "OpenRouter вернул некорректный JSON",

                "time":
                    elapsed
            }

        choices = data.get("choices", [])
        empty_error = "Пустой ответ модели"

        if choices:
            message = choices[0].get("message", {})
            answer = message.get("content", "") or ""
            tool_calls = message.get("tool_calls", None)

            if not answer and not tool_calls:
                # Retry only empty-content responses; empty choices fail directly.
                empty_error = "Модель вернула пустой ответ"
                for retry_attempt in range(1):
                    try:
                        time.sleep(2 + retry_attempt)
                        retry_response = requests.post(
                            url,
                            headers=headers,
                            json=payload,
                            timeout=MODEL_RESPONSE_TIMEOUT,
                        )
                        if retry_response.status_code == 200:
                            retry_data = retry_response.json()
                            retry_choices = retry_data.get("choices", [])
                            if retry_choices:
                                retry_message = retry_choices[0].get("message", {})
                                retry_answer = retry_message.get("content", "") or ""
                                retry_tool_calls = retry_message.get("tool_calls", None)
                                if retry_answer or retry_tool_calls:
                                    answer = retry_answer
                                    tool_calls = retry_tool_calls
                                    data = retry_data
                                    break
                    except Exception:
                        pass

                    if answer or tool_calls:
                        break

        else:
            answer = ""
            tool_calls = None

        # Both empty-choice and empty-content responses share one counter update.
        if not answer and not tool_calls:
            stats = get_model_stats(model_id)
            stats["empty_streak"] = stats.get("empty_streak", 0) + 1
            if stats["empty_streak"] >= 2:
                stats["empty_cooldown_until"] = time.time() + 1800
                stats["last_error"] = "EMPTY_STREAK_COOLDOWN"
            return False, {
                "error": empty_error,
                "time": elapsed,
            }

        # ФАКТИЧЕСКАЯ модель
        actual_model = data.get(
            "model",
            model_id
        )

        # ФАКТИЧЕСКИЙ провайдер
        provider = data.get(
            "provider",
            "OpenRouter"
        )

        # Сброс серии пустых ответов при успехе
        stats = get_model_stats(model_id)
        stats["empty_streak"] = 0
        stats["empty_cooldown_until"] = 0
        stats["last_status_code"] = 200

        return True, {

            "answer":
                answer,

            "model":
                actual_model,

            "provider":
                provider,

            "time":
                elapsed,

            "tool_calls":
                tool_calls
        }

    # --------------------------------------------------------
    # 429
    # --------------------------------------------------------

    if response.status_code == 429:
        # ----------------------------------------------------
        # OPENROUTER 429 DIAGNOSTICS
        # ----------------------------------------------------
        # Передаём наверх реальную причину лимита:
        # retry_after, limit_source и provider.
        try:
            data = response.json()
            error_data = data.get("error", {})
            metadata = error_data.get("metadata", {})

            retry_after = metadata.get(
                "retry_after_seconds",
                metadata.get("retry_after_seconds_raw", 5)
            )

            try:
                retry_after = int(retry_after)
            except (TypeError, ValueError):
                retry_after = 5

            limit_source = metadata.get(
                "limit_source"
            )

            provider = metadata.get(
                "provider_name"
            )

        except Exception:
            retry_after = 5
            limit_source = None
            provider = None

        return False, {
            "error": "429",
            "retry_after": retry_after,
            "limit_source": limit_source,
            "provider": provider,
            "time": elapsed
        }

    # --------------------------------------------------------
    # ДРУГАЯ ОШИБКА
    # --------------------------------------------------------

    try:

        data = response.json()

        error = data.get(
            "error",
            {}
        )

        message = error.get(
            "message",
            f"HTTP {response.status_code}"
        )

    except Exception:

        message = (
            f"HTTP {response.status_code}"
        )

    stats = get_model_stats(model_id)
    stats["last_status_code"] = response.status_code

    return False, {

        "error":
            message,

        "time":
            elapsed
    }


def ask_warmup_model(route, messages):
    """Send a bounded warmup request through its declared provider layer."""
    if not isinstance(route, dict):
        return False, {"error": "WARMUP_INVALID_ROUTE"}

    model_id = str(route.get("model") or "").strip()
    layer = str(route.get("layer") or "API").strip().upper()

    if not model_id:
        return False, {"error": "WARMUP_NO_MODEL"}

    if layer == "API":
        # Never let startup warmup accidentally spend credits on a paid model.
        if model_id != FREE_ROUTER and not model_id.endswith(":free"):
            return False, {
                "error": "WARMUP_SKIPPED_NON_FREE_MODEL",
                "model": model_id,
                "layer": layer,
            }
        return ask_model(
            model_id,
            messages,
            max_tokens=WARMUP_MAX_TOKENS,
        )

    if layer == "GEMINI":
        return ask_gemini_model(
            model_id,
            messages,
            max_tokens=WARMUP_MAX_TOKENS,
        )

    # LOCAL and unknown layers are not sent to the OpenRouter endpoint.
    return False, {
        "error": f"WARMUP_UNSUPPORTED_LAYER:{layer}",
        "model": model_id,
        "layer": layer,
    }


# ============================================================
# [12] ИСТОРИЯ ДИАЛОГА
# ============================================================

HISTORY_SUM_MIN_MSGS = 4
HISTORY_SUM_INPUT_CHARS = 1000  # RU-плотность ~2-2.5 симв/токен: <=500 токенов + инструкция + генерация < n_ctx 1024; измерение 2026-09-14
HISTORY_SUM_MAX_CHARS = 600
HISTORY_SUM_TIMEOUT = 90
HISTORY_SUMMARY_ENABLED = False  # STOP 2026-09-14: RU-ввод 1000 симв не уложился в 90с (факт, не оценка); включить после решения о подходе: фон/другая модель/железо   # измерено на этом железе: 33-51s (probe 2026-09-14), запас x2

def _summarize_discarded(discarded):
    """Сжимает вытесненный фрагмент истории через локальную модель.
    Возвращает строку-сводку или None. Никогда не бросает исключений,
    диалог блокируется не дольше HISTORY_SUM_TIMEOUT секунд."""
    try:
        if len(discarded) < HISTORY_SUM_MIN_MSGS:
            return None
        svc = get_local_model_for_task("general")
        if not svc:
            return None
        print("  🧠 Суммаризация вытесненного контекста (локальная модель, до ~90с)…")
        parts = []
        total = 0
        for m in reversed(discarded):
            c = m.get("content") or ""
            if not isinstance(c, str):
                continue
            parts.append(m.get("role") + ": " + c)
            total += len(c) + 16
            if total >= HISTORY_SUM_INPUT_CHARS:
                break
        text = "\n".join(reversed(parts))[-HISTORY_SUM_INPUT_CHARS:]
        prompt = (
            "Сожми следующий фрагмент диалога в краткую сводку (до 500 символов). "
            "Сохрани только факты, решения и договорённости. "
            "Выведи только сводку, без комментариев:\n\n" + text
        )
        r = requests.post(
            svc["url"] + "/v1/chat/completions",
            json={
                "model": svc["model"],
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
            },
            timeout=HISTORY_SUM_TIMEOUT,
        )
        if r.status_code != 200:
            return None
        content = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
        content = (content or "").strip()
        return content[:HISTORY_SUM_MAX_CHARS] or None
    except Exception as e:
        print(f"  ⚠️ Суммаризация не выполнена: {type(e).__name__}: {str(e)[:120]}")
        return None

def trim_history(messages, allow_summary=False):
    """Обрезает историю, сохраняя system prompt и не разрывая tool пары.
    Суммаризация вытесненного — ТОЛЬКО для LOCAL-путей при allow_summary=True;
    при False (default) поведение байт-в-байт прежнее: суммаризатор не вызывается,
    API/OpenRouter/Gemini-сессии гарантированно не затрагиваются."""
    if len(messages) <= MAX_HISTORY_API:
        return

    # system-сообщения; прошлые сводки (name=history_summary) в system не держим —
    # их заменит новая (каскадное сжатие). Без сводок поведение идентично старому.
    system_msgs = [m for m in messages if m.get("role") == "system" and m.get("name") != "history_summary"]
    non_system = [m for m in messages if not (m.get("role") == "system" and m.get("name") != "history_summary")]

    if len(non_system) <= MAX_HISTORY_API - len(system_msgs):
        return

    # Обрезаем non-system сообщения
    limit = MAX_HISTORY_API - len(system_msgs)
    cut_point = len(non_system) - limit

    # Не разрываем tool пары: если обрезаем в середину, сдвигаем назад
    # Tool пара: assistant с tool_calls → последующие tool сообщения
    while cut_point > 0 and cut_point < len(non_system):
        msg = non_system[cut_point]
        # Если текущее сообщение — tool response, а предыдущее — assistant с tool_calls
        if msg.get("role") == "tool":
            cut_point -= 1
            continue
        # Если предыдущее сообщение — assistant с tool_calls, а мы режем перед tool
        if cut_point > 0 and non_system[cut_point - 1].get("tool_calls"):
            cut_point -= 1
            continue
        break

    # Суммаризация вытесненного: ТОЛЬКО при allow_summary=True (LOCAL-путь).
    # Default False: суммаризатор не вызывается, поведение байт-в-байт прежнее.
    discarded = non_system[:cut_point]
    summary_text = _summarize_discarded(discarded) if (allow_summary and HISTORY_SUMMARY_ENABLED) else None

    kept = non_system[cut_point:]
    if summary_text:
        kept.insert(0, {
            "role": "system",
            "name": "history_summary",
            "content": "Сводка вытесненного диалога: " + summary_text,
        })

    trimmed = system_msgs + kept
    messages.clear()
    messages.extend(trimmed)


# ============================================================
# [13] КОМАНДА «МОДЕЛИ»
# ============================================================

import io as _io
import contextlib as _contextlib

def show_models():
    _buf = _io.StringIO()
    with _contextlib.redirect_stdout(_buf):
        _show_models_impl()
    _text = _buf.getvalue()
    print(_text, end="")
    return _text


def _show_models_impl():

    if offline_mode.is_enabled():
        print("OFFLINE: список облачных моделей недоступен.")
        return
    models = get_free_models(force_refresh=True)

    print()

    if not models:

        print(
            "Не удалось получить список Free-моделей."
        )

        print(
            "OpenRouter Free Router остаётся резервом."
        )

        return

    print("=" * 64)

    print(
        f"АКТУАЛЬНЫЕ БЕСПЛАТНЫЕ МОДЕЛИ: {len(models)}"
    )

    print("=" * 64)

    models.sort(
        key=lambda model:
            0
            if model.get("id")
            == PRIMARY_MODEL
            else 1
    )

    for number, model in enumerate(
        models,
        1
    ):

        model_id = model.get(
            "id",
            "unknown"
        )

        context = model.get(
            "context_length",
            0
        ) or 0

        if context >= 1_000_000:

            context_text = (
                f"{context / 1_000_000:.1f}M"
            )

        elif context >= 1_000:

            context_text = (
                f"{context / 1_000:.0f}K"
            )

        else:

            context_text = str(
                context
            )

        if model_id == PRIMARY_MODEL:

            marker = " ★ ГЛАВНЫЙ"

        else:

            marker = ""

        stats = get_model_stats(model_id)

        success = stats.get(
            "success",
            0
        )

        fail = stats.get(
            "fail",
            0
        )

        rate_429 = stats.get(
            "rate_429",
            0
        )

        total_time = stats.get(
            "total_time",
            0.0
        )

        total_done = success + fail

        if success > 0:
            avg_time = total_time / success
            avg_text = f"{avg_time:.1f}s"
        else:
            avg_text = "-"

        # --- Статус модели ---
        now = time.time()

        cooldown_until = stats.get("cooldown_until", 0)
        tools_unsupported_until = stats.get("tools_unsupported_until", 0)
        empty_cooldown_until = stats.get("empty_cooldown_until", 0)

        cooldown_ttl = max(0, int(cooldown_until - now)) if cooldown_until > now else 0
        tools_ttl = max(0, int(tools_unsupported_until - now)) if tools_unsupported_until > now else 0
        empty_ttl = max(0, int(empty_cooldown_until - now)) if empty_cooldown_until > now else 0

        if tools_ttl > 0:
            availability = f"🔴 UNAVAILABLE (TOOLS_NOT_SUPPORTED, {tools_ttl}s)"
        elif empty_ttl > 0:
            availability = f"🔴 UNAVAILABLE (EMPTY_STREAK_COOLDOWN, {empty_ttl}s)"
        elif cooldown_ttl > 0:
            _reason = stats.get("last_error") or "429"
            availability = f"🔴 UNAVAILABLE ({_reason}, {cooldown_ttl}s)"
        elif success == 0 and fail == 0:
            availability = "⚪ NOT_CHECKED"
        elif success > 0:
            availability = "🟢 READY"
        else:
            availability = "⚪ NOT_CHECKED"

        print(
            f"{number:2}. "
            f"{model_id} "
            f"[{context_text}]"
            f"{marker}"
        )

        print(
            f"    {availability} "
            f"OK:{success} "
            f"ERR:{fail} "
            f"429:{rate_429} "
            f"AVG:{avg_text}"
        )

    print("=" * 64)


# ============================================================
# [14] СТАТУС И РЕЙТИНГ
# ============================================================

def show_status():

    print()

    print("=" * 64)

    print(
        "                    СОСТОЯНИЕ РОУТЕРА"
    )

    print("=" * 64)

    print(
        f"Главная модель : {PRIMARY_MODEL}"
    )

    _status_model_names = {
        "nvidia/nemotron-3-super-120b-a12b:free": "Nemotron 3 Super",
        "nvidia/nemotron-3-super-120b-a12b": "Nemotron 3 Super",
        "/storage/emulated/0/модели/Qwen3-4B-Instruct-2507-Q4_K_M.gguf": "Qwen 3 4B",
        "/storage/emulated/0/модели/Qwen2.5-3B-Instruct.Q4_K_M.gguf": "Qwen 2.5 3B",
    }
    _active_model_raw = state["active_model"] or "нет"
    _active_model_display = (
        _status_model_names.get(_active_model_raw)
        or _active_model_raw.split("/")[-1].replace(":free", "")
    )
    _selected = state.get("model_lock")
    print(f"Сетевой режим  : {'OFFLINE' if offline_mode.is_enabled() else 'ONLINE'}")
    print(f"Режим выбора   : {state.get('controller_mode', 'AUTO')}")
    print(f"Выбранная модель: {_status_model_names.get(_selected, _selected) or 'автовыбор'}")
    print(f"Слой выбора    : {state.get('model_lock_layer') or 'не выбран'}")
    print(f"Последняя модель: {_active_model_display}")

    print(
        "Провайдер      : "
        + str(
            state["active_provider"]
            or "неизвестен"
        )
    )

    print(
        f"Запросов       : "
        f"{state['total_requests']}"
    )

    print(
        f"Успешных       : "
        f"{state['successful_requests']}"
    )

    print(
        f"Ошибок         : "
        f"{state['failed_requests']}"
    )

    print(
        f"Free-моделей   : "
        f"{len(state['models'])}"
    )

    print("=" * 64)


def handle_cloud_consent_command(command):
    """Grant or revoke one short-lived consent for current user personal data."""
    if command == "облако разрешить личные данные один раз":
        if offline_mode.is_enabled():
            print("OFFLINE: согласие на облачный запрос недоступно.")
            return {"ok": False, "error": "OFFLINE_REMOTE_BLOCKED"}
        state["cloud_sensitive_consent_until"] = time.monotonic() + 120
        print("\nОдноразовое согласие выдано на 120 секунд до первого внешнего личного запроса.")
        print("Согласие не распространяется на память, историю чатов, навыки и секреты.")
        return {"ok": True, "expires_in": 120}
    if command == "облако запретить":
        state.pop("cloud_sensitive_consent_until", None)
        print("\nОжидающее одноразовое согласие отменено.")
        return {"ok": True, "revoked": True}
    return {"ok": False, "error": "UNKNOWN_CLOUD_CONSENT_COMMAND"}


def handle_mode_command(command, messages):
    """Set a session-scoped operating mode and its enforced tool policy."""
    global ACTIVE_MODE
    argument = command[len("режим"):].strip()
    if not argument:
        print(
            "\nРежим: " + mode_manager.mode_label(ACTIVE_MODE)
            + "\nДоступно: общение | исследование | программирование | обучение | автономное исполнение"
        )
        return {"ok": True, "mode": ACTIVE_MODE}
    selected = mode_manager.normalize_mode(argument)
    if selected is None:
        print("\n⚠ Неизвестный режим. Доступно: общение, исследование, программирование, обучение, автономное исполнение.")
        return {"ok": False, "error": "UNKNOWN_MODE"}
    ACTIVE_MODE = selected
    messages[:] = [
        item for item in messages
        if not (isinstance(item, dict) and item.get("name") == "operating_mode")
    ]
    messages.append({
        "role": "system",
        "name": "operating_mode",
        "content": mode_manager.mode_instruction(ACTIVE_MODE),
    })
    print("\nРежим установлен: " + mode_manager.mode_label(ACTIVE_MODE))
    if ACTIVE_MODE in {"research", "learning"}:
        print("Изменяющие инструменты скрыты; доступно только чтение.")
    elif ACTIVE_MODE in {"programming", "autonomous"}:
        print("Изменения по-прежнему требуют подтверждения; shell и публикация недоступны.")
    return {"ok": True, "mode": ACTIVE_MODE}


def _build_dashboard_snapshot():
    """Collect only read-only aggregate data shared by CLI and browser panels."""
    memory_state = status_memory()
    tasks = task_manager.list_tasks()
    tools = REGISTRY.all_tools()
    enabled_names = set()
    for tool in tools:
        try:
            name = getattr(tool, "name", None)
            if isinstance(name, str) and module_manager.is_enabled(name):
                enabled_names.add(name)
        except Exception:
            continue
    local_names = []
    for name, process in LOCAL_SERVER_PROCESSES.items():
        try:
            if isinstance(name, str) and process is not None and process.poll() is None:
                local_names.append(name)
        except Exception:
            continue
    try:
        candidates = load_candidates()
        candidate_count = len(candidates) if isinstance(candidates, (list, tuple)) else None
    except CandidateQueueError:
        candidate_count = None
    return brain_dashboard.build_dashboard_snapshot(
        router_state=state,
        memory_status=memory_state,
        tasks=tasks,
        tools=tools,
        enabled_tool_names=enabled_names,
        local_processes=local_names,
        mcp_alive=mcp_bridge.mcp_is_alive(),
        candidate_count=candidate_count,
    )


def handle_dashboard_command():
    """Compact, read-only dashboard for mobile CLI."""
    try:
        snapshot = _build_dashboard_snapshot()
        print()
        print(brain_dashboard.render_dashboard(snapshot))
        return {"ok": True, "snapshot": snapshot}
    except Exception as error:
        print("\n⚠ Панель недоступна: " + type(error).__name__)
        return {"ok": False, "error": type(error).__name__}


def handle_mobile_dashboard_command():
    """Start the token-protected browser dashboard on this device only."""
    global MOBILE_DASHBOARD_HANDLE
    if MOBILE_DASHBOARD_HANDLE is not None:
        if MOBILE_DASHBOARD_HANDLE.thread.is_alive():
            print("Мобильная панель уже работает:")
            print(MOBILE_DASHBOARD_HANDLE.url)
            return {"ok": True, "running": True}
        try:
            MOBILE_DASHBOARD_HANDLE.stop()
        except Exception:
            pass
        MOBILE_DASHBOARD_HANDLE = None

    try:
        MOBILE_DASHBOARD_HANDLE = start_mobile_dashboard(_build_dashboard_snapshot)
        print("\nОткрой ссылку в браузере этого телефона:")
        print(MOBILE_DASHBOARD_HANDLE.url)
        print("Ссылка содержит временный токен сессии. Не пересылай её другим.")
        print("Для остановки: панель остановить")
        return {"ok": True, "running": True}
    except Exception as error:
        MOBILE_DASHBOARD_HANDLE = None
        print("Мобильная панель недоступна: " + type(error).__name__)
        return {"ok": False, "error": type(error).__name__}


def handle_mobile_dashboard_stop_command():
    """Stop the optional loopback browser dashboard."""
    global MOBILE_DASHBOARD_HANDLE
    if MOBILE_DASHBOARD_HANDLE is None:
        print("Мобильная панель не запущена.")
        return {"ok": True, "running": False}
    try:
        MOBILE_DASHBOARD_HANDLE.stop()
        print("Мобильная панель остановлена.")
        return {"ok": True, "running": False}
    except Exception as error:
        print("Не удалось остановить панель: " + type(error).__name__)
        return {"ok": False, "error": type(error).__name__}
    finally:
        MOBILE_DASHBOARD_HANDLE = None


def handle_status_command():
    """Обработчик команды «статус»/«status». Выводит состояние Brain."""
    show_status()


def handle_show_memory_command():
    """Обработчик команды «память». Краткий список записей."""
    print()
    print(show_memory())


def handle_show_all_memory_command():
    """Обработчик команды «память показать». Полный список записей."""
    print()
    print(show_all_memory())


def handle_owner_memory_edit(entry_id, new_text):
    """Direct terminal owner edit, with confirmation and canonical read-back."""
    result = inspect_memory_entry(entry_id)
    if not result.get("ok"):
        print("⚠ Запись не определена однозначно. Изменение отменено.")
        return
    entry = result["result"]
    full_id = entry["id"]
    old_text = entry["text"]
    if old_text == new_text:
        print("Запись уже содержит указанный текст.")
        return
    print(f"Категория: {entry.get('category')} | ID: {full_id}")
    print(f"Было: {old_text}\nБудет: {new_text}")
    try:
        if input("Подтвердить изменение? (да/нет): ").strip().lower() != "да":
            print("Отменено.")
            return
    except (EOFError, KeyboardInterrupt):
        print("Отменено.")
        return
    outcome = update_memory_entry(
        full_id, {"text": new_text, "source": "user_explicit"},
        expected_text=old_text,
    )
    if not isinstance(outcome, str) or not outcome.startswith("Обновлена запись"):
        print("⚠ Изменение не подтверждено.")
        return
    check = inspect_memory_entry(full_id)
    if check.get("ok"):
        saved = check["result"]
        if (saved.get("text") == new_text
                and saved.get("category") == entry.get("category")
                and saved.get("id") == full_id
                and saved.get("change_history_total", 0) > entry.get("change_history_total", 0)):
            print(f"🧠 Запись изменена: id={full_id[:8]} · read-back OK")
            return
    print("⚠ Изменение записано, но read-back не подтверждён.")


def handle_memory_entry_inspection_command(entry_id):
    """Display one local memory record with provenance and change metadata."""
    result = inspect_memory_entry(entry_id)
    if not result.get("ok"):
        error = result.get("error", "MEMORY_ENTRY_INSPECTION_FAILED")
        if error == "MEMORY_ENTRY_ID_AMBIGUOUS":
            print(f"\n⚠ Короткий ID неоднозначен: совпадений {result.get('match_count')}. Укажи более длинный ID.")
        elif error == "MEMORY_ENTRY_NOT_FOUND":
            print("\nЗапись памяти не найдена.")
        else:
            print("\n⚠ Просмотр памяти недоступен: " + error)
        return result

    entry = result["result"]
    print("\nЗАПИСЬ ПАМЯТИ")
    print(f"ID: {entry.get('id')}")
    print(f"Категория: {entry.get('category')} | Важность: {entry.get('importance')}")
    print(f"Тип: {entry.get('memory_type') or 'legacy'} | Статус: {entry.get('status')}")
    print("\nСодержание:")
    print(entry.get("text") or "(пусто)")
    print("\nПроисхождение:")
    print(f"Источник: {entry.get('source') or 'не указан'}")
    print(f"Дата источника: {entry.get('source_date') or 'не указана'}")
    print(f"Уверенность: {entry.get('confidence') if entry.get('confidence') is not None else 'не указана'}")
    print(f"Создана: {entry.get('created_at') or 'не указано'}")
    print(f"Обновлена: {entry.get('updated_at') or 'не указано'}")
    if entry.get("expires_at"):
        print(f"Истекает: {entry['expires_at']}")
    if entry.get("review_at"):
        print(f"Пересмотр: {entry['review_at']}")
    print(f"Изменений зафиксировано: {entry.get('change_history_total', 0)}")
    for change in entry.get("change_history", []):
        fields = ", ".join(change.get("changed_fields", [])) or "метаданные"
        print(
            f"  • {change.get('changed_at') or '?'} | "
            f"{change.get('action') or 'update'} | "
            f"{change.get('actor') or 'unknown'} | {fields}"
        )
    return result


def handle_memory_status_command():
    """Обработчик команды «память статус». Статистика памяти по категориям."""
    st = status_memory()

    print()
    print(f"Всего записей: {st['total']}")
    print("По категориям:")

    for cat, cnt in st["categories"].items():
        print(f"  {cat}: {cnt}")


def run_guarded_semantic_memory_preview(embedder=None):
    """Run a read-only semantic memory preview using a local loopback embedder."""
    from memory.fact_frame_extractor import extract_fact_frames
    from memory.local_embedding_provider import LocalEmbeddingProvider
    from memory.memory_core import preview_guarded_semantic_memory_consolidation

    provider = embedder if embedder is not None else LocalEmbeddingProvider()
    return preview_guarded_semantic_memory_consolidation(
        provider,
        extract_fact_frames,
        min_similarity=0.82,
    )


def handle_semantic_memory_preview_command():
    """Deprecated legacy preview; never applies a merge."""
    print("\n⚠ УСТАРЕЛО: команда использует retired multilingual-e5-small на порту 8090.")
    print("Сервис не входит в рабочую конфигурацию Brain; используйте только для изолированных тестов.")
    try:
        candidates = run_guarded_semantic_memory_preview()
    except Exception as error:
        print(
            "\n⚠ Семантический предпросмотр недоступен: "
            + type(error).__name__
        )
        return {"ok": False, "error": type(error).__name__, "candidate_count": 0}

    print()
    print(f"Кандидатов для ручной проверки: {len(candidates)}")
    for index, candidate in enumerate(candidates, 1):
        print(
            f"\n[{index}] similarity={candidate.get('similarity', 0):.3f} "
            f"| policy={candidate.get('candidate_policy', 'unknown')}"
        )
        for entry in candidate.get("entries", []):
            identifier = str(entry.get("id", ""))
            print(f"  [{identifier[:8]}] {entry.get('text', '')}")
        for decision in candidate.get("guard_decisions", []):
            reasons = ", ".join(decision.get("reason_codes", []))
            print(
                "  guard: "
                f"{decision.get('decision')} / {decision.get('relation')} "
                f"({reasons})"
            )

    print("\nПамять не изменена. Объединение требует отдельного ручного решения.")
    return {"ok": True, "candidate_count": len(candidates)}


def handle_find_memory_command(command):
    """Обработчик команды «память найти <query>». Поиск по памяти."""
    query = command[len("память найти "):].strip()
    print()
    print(find_memory(query))


def _explicit_memory_recall_query(question):
    """Return a local Memory Core query only for an explicit memory-recall request.

    Persisted memory must never be attached to a remote model prompt. Explicit
    recall is therefore handled locally before model routing.
    """
    import re

    query = str(question or "").strip()
    if not query:
        return None

    lowered = query.lower().replace("ё", "е")
    has_recall_intent = re.search(
        r"\b(что|какая|какой|какие|покажи|найди|вспомни|восстанови)\b",
        lowered,
    )
    has_memory_reference = re.search(
        r"(памят|запомн|сохран|запис)",
        lowered,
    )
    if not (has_recall_intent and has_memory_reference):
        return None

    # An explicit record ID is resolved locally by Memory Core; do not send
    # either the ID or the surrounding request to an external provider.
    id_match = re.search(
        r"\b(?:id|идентификатор)\s*[:=]?\s*([0-9a-f]{8,36})\b",
        lowered,
    )
    return id_match.group(1) if id_match else query


def handle_explicit_memory_recall_request(question):
    """Answer an explicit saved-memory lookup locally, without calling an LLM."""
    query = _explicit_memory_recall_query(question)
    if query is None:
        return False
    print()
    # Natural-language recall should answer with the single best match;
    # the interactive "память найти" command keeps its normal multi-result list.
    print(find_memory(query, limit=1))
    return True


def handle_clear_memory_command(command):
    """Обработчик команды «память очистить» / «память очистить подтвердить»."""
    confirm = "подтвердить" in command
    print()
    print(clear_memory(confirm=confirm))

def handle_delete_memory_command(question, last_memory_entry_id=None):
    """
    Обработчик пользовательской команды удаления одной записи памяти.
    Безопасный: удаляет только при ровно одном однозначном совпадении
    и только после явного подтверждения «да».
    """
    import re
    q = question.strip()
    lowered = q.lower()
    prefixes = (
        "очисти из памяти ",
        "удали из памяти ",
        "забудь из памяти ",
        "забудь ",
        "удали ",
    )
    query = None
    for p in prefixes:
        if lowered.startswith(p):
            query = q[len(p):].strip()
            break
    if query is None:
        print("\n⚠ Не понял команду удаления. Скажи: «удали из памяти ...».")
        return
    if len(query) < 3:
        print("\n⚠ Слишком расплывчатый запрос. Уточни, какую запись удалить.")
        return

    data = _load_raw()
    entries = data.get("entries", [])
    if not entries:
        print("\n📭 Память пуста.")
        return

    # --- Ссылочные фразы («эту запись», «это», «его», «её» и т.п.) ---
    lowered_q = q.lower()
    ref_phrases = (
        "эту запись", "эта запись", "это число", "это слово",
        "это", "его", "её", "ее",
    )
    is_ref = False
    for _rp in ref_phrases:
        if lowered_q == _rp or lowered_q.endswith(" " + _rp) or lowered_q.endswith(_rp + " запись"):
            is_ref = True
            break
    if is_ref:
        if not last_memory_entry_id:
            print("\n⚠ Не удалось однозначно связать «эту запись». Уточни, какую именно запись удалить.")
            return
        ref_matches = [e for e in entries if e.get("id") == last_memory_entry_id]
        if not ref_matches:
            print("\n⚠ Запись по сохранённому id уже отсутствует. Ничего не удалено.")
            return
        _tgt = ref_matches[0]
        _tid = _tgt.get("id")
        _ttxt = _tgt.get("text", "")
        if not _tid or not isinstance(_tid, str) or len(_tid) < 32:
            print("\n⚠ Внутренняя ошибка: некорректный id. Ничего не удалено.")
            return
        print(f"\nНайдена запись: «{_ttxt}» (id={_tid[:8]})")
        try:
            ans = input("Удалить? (да/нет): ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\nОтменено.")
            return
        if ans not in ("да", "yes", "y", "д"):
            print("Отменено.")
            return
        result = delete_memory(_tid)
        print(f"🗑 {result}")
        return

    uuid_re = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

    # Явный полный id
    if uuid_re.match(query):
        matches = [e for e in entries if e.get("id") == query]
    else:
        words = [w for w in re.findall(r"[а-яa-z0-9]+", query.lower()) if len(w) >= 3]
        if not words:
            print("\n⚠ Слишком расплывчатый запрос. Уточни, какую запись удалить.")
            return
        matches = []
        for e in entries:
            text = str(e.get("text", "")).lower()
            if all(w in text for w in words):
                matches.append(e)

    if not matches:
        print(f"\n⚠ Запись по запросу «{query}» не найдена. Ничего не удалено.")
        return

    if len(matches) > 1:
        print(f"\n⚠ Найдено несколько записей ({len(matches)}). Уточни запрос или укажи полный id:")
        for e in matches[:10]:
            print(f"  [{e.get('id', '')[:8]}] {e.get('text', '')}")
        if len(matches) > 10:
            print(f"  ... и ещё {len(matches) - 10}")
        print("Ничего не удалено.")
        return

    target = matches[0]
    full_id = target.get("id")
    text = target.get("text", "")
    if not full_id or not isinstance(full_id, str) or len(full_id) < 32:
        print("\n⚠ Внутренняя ошибка: некорректный id записи. Ничего не удалено.")
        return

    print(f"\nНайдена запись: «{text}» (id={full_id[:8]})")
    try:
        ans = input("Удалить? (да/нет): ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print("\nОтменено.")
        return
    if ans not in ("да", "yes", "y", "д"):
        print("Отменено.")
        return

    result = delete_memory(full_id)
    print(f"🗑 {result}")


def handle_clear_candidates_command():
    """Очищает очередь кандидатов, не скрывая ошибку записи."""
    if clear_candidates():
        print("\n🧹 Очередь кандидатов очищена.")
    else:
        print("\n⚠ Не удалось очистить очередь. Файл не считается очищенным.")


def handle_memory_candidates_command():
    """Показывает очередь; повреждённая очередь не маскируется под пустую."""
    try:
        candidates = load_candidates()
    except CandidateQueueError as exc:
        print(f"\n⚠ Ошибка чтения очереди кандидатов: {exc}")
        return

    if not candidates:
        print("\n🧠 Очередь кандидатов пуста.")
    else:
        print(f"\n🧠 Кандидатов в очереди: {len(candidates)}")
        for c in candidates:
            print(f"  [{c['id']}] {c['text']}")


def handle_confirm_candidate_command(question):
    """Сохраняет факт в основную память до удаления кандидата из очереди."""
    arg = question[len("память подтвердить"):].strip()
    if not arg:
        print("\n⚠ Укажи id кандидата или 'все'.")
        return

    try:
        candidates = load_candidates()
    except CandidateQueueError as exc:
        print(f"\n⚠ Очередь кандидатов повреждена; подтверждение отменено: {exc}")
        return

    if not candidates:
        print("\n🧠 Очередь кандидатов пуста.")
        return

    if arg != "все":
        resolved_id, resolve_error = resolve_candidate_id(arg, candidates)
        if resolve_error == "CANDIDATE_ID_AMBIGUOUS":
            print("\n⚠ Короткий ID неоднозначен. Укажи полный ID кандидата.")
            return
        if resolve_error:
            print("\n⚠ Кандидат с таким ID не найден.")
            return
        arg = resolved_id

    def persist_candidate(candidate):
        try:
            if candidate.get("target_entry_id"):
                result = update_memory_entry(
                    candidate["target_entry_id"],
                    candidate,
                    expected_text=candidate.get("expected_old_text"),
                )
                if not isinstance(result, str) or not result.startswith("Обновлена запись"):
                    print(f"\n⚠ Уточнение не применено; кандидат оставлен в очереди. Результат: {result}")
                    return False
            else:
                result = add_memory(
                    text=candidate["text"],
                    category=candidate.get("category"),
                    source=candidate.get("source", "brain"),
                    confidence=candidate.get("confidence", 1.0),
                )
        except Exception as exc:
            print(f"\n⚠ Не удалось сохранить факт в основную память: {exc}")
            return False

        if not isinstance(result, str) or result.startswith("MEMORY_") or result.startswith("Пустой текст"):
            print(f"\n⚠ Факт не сохранён; кандидат оставлен в очереди. Результат: {result}")
            return False

        print(f"🧠 Память: {result}")
        return True

    if arg == "все":
        confirmed = 0
        failed = 0
        for candidate in candidates:
            try:
                result = approve_candidate(candidate["id"], persist_candidate)
            except CandidateQueueError as exc:
                failed += 1
                print(f"\n⚠ Ошибка очереди; дальнейшее подтверждение остановлено: {exc}")
                break
            if result:
                confirmed += 1
            else:
                failed += 1
        print(f"\n✅ Подтверждено: {confirmed}; не подтверждено: {failed}.")
        return

    try:
        result = approve_candidate(arg, persist_candidate)
    except CandidateQueueError as exc:
        print(f"\n⚠ Ошибка очереди; кандидат не удалён: {exc}")
        return

    if result:
        print(f"\n✅ Подтверждено: «{result['text']}»")
    else:
        print(f"\n⚠ Кандидат '{arg}' не найден или не сохранён. Если сохранение не удалось, кандидат оставлен в очереди.")


def show_statistics():

    print()

    print("=" * 64)

    print(
        "                    РЕЙТИНГ МОДЕЛЕЙ"
    )

    print("=" * 64)

    if not state["model_stats"]:

        print(
            "Статистика пока отсутствует."
        )

        print("=" * 64)

        return

    ranked = []

    for model_id, stats in (
        state["model_stats"].items()
    ):

        success = stats["success"]

        fail = stats["fail"]

        total = success + fail

        if total:

            reliability = (
                success
                / total
                * 100
            )

        else:

            reliability = 0

        if success:

            avg_time = (
                stats["total_time"]
                / success
            )

        else:

            avg_time = 0

        ranked.append(
            (
                reliability,
                success,
                model_id,
                avg_time
            )
        )

    ranked.sort(
        reverse=True
    )

    for (
        reliability,
        success,
        model_id,
        avg_time
    ) in ranked:

        stats = state["model_stats"].get(
            model_id,
            {}
        )

        print(
            f"{model_id}"
        )

        print(
            f"  Успешных: {success}"
        )

        print(
            f"  Надёжность: "
            f"{reliability:.1f}%"
        )

        rate_429 = stats.get(
            "rate_429",
            0
        )

        cooldown_until = stats.get(
            "cooldown_until",
            0
        )

        if cooldown_until > time.time():

            remaining = max(
                0,
                int(
                    cooldown_until
                    - time.time()
                )
            )

            status_text = (
                f"🟡 cooldown {remaining} сек."
            )

        else:

            status_text = "🟢 доступна"

        print(
            f"  429: {rate_429}"
        )

        print(
            f"  Статус: {status_text}"
        )

        print(
            f"  Среднее время: "
            f"{avg_time:.2f} сек."
        )

        print()


# ============================================================
# [15] ГЛАВНЫЙ ЦИКЛ
# ============================================================

# --------------------------------------------------------
# УПРАВЛЕНИЕ ЛОКАЛЬНЫМИ СЕРВЕРАМИ (запуск/остановка)
# --------------------------------------------------------

LOCAL_SERVER_PROCESSES = {}
_LOCAL_RECOVERY_AT = {}
MOBILE_DASHBOARD_HANDLE = None

LOCAL_SERVER_CONFIGS = {
    "qwen25_3b": {
        "port": 8088,
        "model": "/storage/emulated/0/модели/Qwen2.5-3B-Instruct.Q4_K_M.gguf",
        "ctx_size": 8192,
        "threads": 8,
    },
    "qwen3": {
        "port": 8085,
        "model": "/storage/emulated/0/модели/Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        "ctx_size": 4096,
        "threads": 8,
    },
}


def cleanup_llama_servers(keep_port=None):
    """Убивает зависшие/лишние llama-server. Чистый Python, без bash."""
    import signal
    killed = 0
    try:
        result = subprocess.run(
            ["ps", "aux"], capture_output=True, text=True, timeout=5
        )
        lines = [l for l in result.stdout.splitlines() if "llama-server" in l and "grep" not in l]
    except Exception:
        return 0

    port_pids = {}
    for line in lines:
        parts = line.split()
        if len(parts) < 8:
            continue
        pid_str, stat, rss_str = parts[1], parts[7], parts[5]
        # Извлекаем порт из аргументов
        port = None
        for i, p in enumerate(parts):
            if p == "--port" and i + 1 < len(parts):
                port = parts[i + 1]
                break

        try:
            pid = int(pid_str)
            rss = int(rss_str)
        except ValueError:
            continue

        # Убиваем zombie и мёртвые (RSS=0)
        if "Z" in stat or rss == 0:
            try:
                os.kill(pid, signal.SIGKILL)
                killed += 1
            except ProcessLookupError:
                pass
            continue

        # Если указан keep_port — убиваем все остальные
        if keep_port is not None and port != str(keep_port):
            try:
                os.kill(pid, signal.SIGKILL)
                killed += 1
            except ProcessLookupError:
                pass
            continue

        # Дубликаты на одном порту — оставляем последний
        if port:
            if port in port_pids:
                old_pid = port_pids[port]
                try:
                    os.kill(old_pid, signal.SIGKILL)
                    killed += 1
                except ProcessLookupError:
                    pass
            port_pids[port] = pid

    if killed > 0:
        time.sleep(1)
    return killed


def _stop_local_llama_by_config(name):
    """
    Находит и убивает llama-server, соответствующий LOCAL_SERVER_CONFIGS[name].
    Критерий: бинарь + --model + --port (через /proc/<pid>/cmdline).
    Возвращает число убитых.
    """
    import signal as _signal
    config = LOCAL_SERVER_CONFIGS.get(name)
    if not config:
        return 0
    llama_bin = os.path.expanduser("~/llama.cpp/build/bin/llama-server")
    want_model = config.get("model")
    want_port = str(config.get("port"))
    killed = 0
    try:
        result = subprocess.run(["ps", "-ef"], capture_output=True, text=True, timeout=5)
        lines = result.stdout.splitlines()
    except Exception:
        return 0
    for line in lines:
        if "llama-server" not in line or "grep" in line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            pid = int(parts[1])
        except ValueError:
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                raw = f.read().split(b"\x00")
            args = [a.decode("utf-8", errors="replace") for a in raw if a]
        except Exception:
            continue
        if not args or args[0] != llama_bin:
            continue
        model_ok = False
        port_ok = False
        for i, a in enumerate(args):
            if a == "--model" and i + 1 < len(args):
                if args[i + 1] == want_model:
                    model_ok = True
            if a == "--port" and i + 1 < len(args):
                if args[i + 1] == want_port:
                    port_ok = True
        if model_ok and port_ok:
            try:
                os.kill(pid, _signal.SIGKILL)
                killed += 1
            except ProcessLookupError:
                pass
    return killed


def start_local_server(name):
    """Запускает llama-server для указанной локальной модели."""
    import subprocess

    # Автокоррекция опечаток
    corrected_name, was_corrected = autocorrect_local_model(name)
    if was_corrected:
        print(f"  ✏️  Автокоррекция: '{name}' → '{corrected_name}'")
        name = corrected_name

    # Очистка зависших серверов перед запуском
    config = LOCAL_SERVER_CONFIGS.get(name, {})
    keep_port = config.get("port")
    cleaned = cleanup_llama_servers(keep_port=keep_port)
    if cleaned > 0:
        terminal_ui.diagnostic(f"  🧹 Очищено зависших серверов: {cleaned}")

    if name in LOCAL_SERVER_PROCESSES:
        proc = LOCAL_SERVER_PROCESSES[name]
        if proc.poll() is None:
            return True

    config = LOCAL_SERVER_CONFIGS.get(name)
    if not config:
        return False

    service = LOCAL_MODEL_SERVICES.get(name)
    if not service:
        return False

    # P0.5: не переиспользуем неконтролируемый существующий сервер.
    # Останавливаем фантом LOCAL (по бинарю + модели + порту),
    # затем всегда поднимаем свой через subprocess.Popen.
    _phantoms = _stop_local_llama_by_config(name)
    if _phantoms > 0:
        terminal_ui.diagnostic(f"  🧹 Остановлено фантомов LOCAL: {_phantoms}")
        time.sleep(1)

    llama_bin = os.path.expanduser("~/llama.cpp/build/bin/llama-server")
    if not os.path.exists(llama_bin):
        print(f"  ❌ llama-server не найден: {llama_bin}")
        return False

    cmd = [
        llama_bin,
        "--model", config["model"],
        "--host", "127.0.0.1",
        "--port", str(config["port"]),
        "--ctx-size", str(config["ctx_size"]),
        "--threads", str(config["threads"]),
        "--parallel", "1",
        "--flash-attn", "on",
        # CPU-only: Vulkan 0.4.1 на Adreno 735 ломается на квант. matmul
        # (ErrorUnknown/segfault, эксперимент 2026-09-15); без флага — hang/500
        "--n-gpu-layers", "0",
    ]

    # Only the managed Qwen3 process may restore a sealed public seed.
    # Creation runs in a separate authenticated, synthetic-only process.
    _kv_cache = None
    if name == "qwen3":
        _kv_cache = local_kv_cache.prepare_public_cache(cmd)
        if _kv_cache is not None:
            cmd += ["--slot-save-path", str(_kv_cache["directory"]) + "/"]

    try:
        # Audit #12a' LLAMA_STABILITY: log vmesto /dev/null - predsmertnye
        # zapisi servera vidny; povedenie (privyazka k sessii, avtoklin,
        # stop) NE izmeneno - reshenie vladeltsa.
        log_file = open(os.path.expanduser("~/llama.cpp/server.log"), "a", encoding="utf-8")
        proc = subprocess.Popen(
            cmd,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            close_fds=True,
        )
        LOCAL_SERVER_PROCESSES[name] = proc
        terminal_ui.diagnostic(f"  🚀 {name}: запущен (PID {proc.pid})")

        for _ in range(90):
            time.sleep(1)
            if check_local_health(service, timeout=1):
                if _kv_cache is not None:
                    # No save operation is ever called against the live server.
                    local_kv_cache.restore_public_cache(service, _kv_cache)
                return True
            if proc.poll() is not None:
                break

        print(f"  ⚠ {name}: не ответил за 90 сек")
        return False

    except Exception as e:
        print(f"  ❌ {name}: ошибка запуска: {e}")
        return False


def recover_dead_local_server(name, service):
    """One bounded recovery of a previously owned, confirmed exited process.

    Never kill a live/busy server or start an unknown service. Called before a
    new dispatch, not as a replay of an interrupted inference.
    """
    if not local_context_runtime.managed_service(service, LOCAL_SERVER_CONFIGS.get(name)):
        return False
    proc = LOCAL_SERVER_PROCESSES.get(name)
    if proc is None or proc.poll() is None:
        return False
    now = time.monotonic()
    previous = _LOCAL_RECOVERY_AT.get(name)
    if previous is not None and now - previous < 120:
        return False
    _LOCAL_RECOVERY_AT[name] = now
    terminal_ui.diagnostic("  [LOCAL_RECOVERY] owned_process_exited; restart_attempt=1")
    try:
        ready = start_local_server(name)
    except Exception:
        ready = False
    terminal_ui.diagnostic(f"  [LOCAL_RECOVERY] ready={bool(ready)}")
    return bool(ready)


def stop_local_server(name=None):
    """Останавливает llama-server. Если name=None — останавливает все."""
    names = [name] if name else list(LOCAL_SERVER_PROCESSES.keys())

    for n in names:
        proc = LOCAL_SERVER_PROCESSES.get(n)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
            terminal_ui.diagnostic(f"  🛑 {n}: остановлен")
            del LOCAL_SERVER_PROCESSES[n]



def handle_write_command(question):
    raw = question[6:]
    if "|" not in raw:
        print("\n⚠ Формат: write <путь> | <текст>")
        return
    file_path, file_content = raw.split("|", 1)
    file_path = file_path.strip()
    file_content = file_content.strip()
    tool_result = tool_execute("write_file", {"path": file_path, "content": file_content})
    if tool_result["ok"]:
        print(f"\n✅ {tool_result['result']}")
    else:
        print(f"\n⚠ Ошибка: {tool_result['error']}")


def handle_read_command(question):
    file_path = question[5:].strip()
    if file_path.lower().endswith(".pdf"):
        tool_result = tool_execute("read_pdf", {"path": file_path})
    elif file_path.lower().endswith(".docx"):
        tool_result = tool_execute("read_docx", {"path": file_path})
    else:
        tool_result = tool_execute("read_file", {"path": file_path})
    if tool_result["ok"]:
        print(f"\n✅ Содержимое:\n{tool_result['result']}")
    else:
        print(f"\n⚠ Ошибка: {tool_result['error']}")


def handle_statistics_command():
    show_statistics()


def handle_run_command(question):
    shell_cmd = question[4:].strip()
    tool_result = tool_execute("shell", {"command": shell_cmd})
    if tool_result["ok"]:
        print(f"\n✅ Результат:\n{tool_result['result']}")
    else:
        print(f"\n⚠ Ошибка: {tool_result['error']}")
        if "COMMAND_NOT_ALLOWED" in (tool_result["error"] or ""):
            print("\n🤖 Уточняю у модели...")
            hint = get_command_hint(shell_cmd, TOOL_ALLOWED_COMMANDS)
            if hint:
                print(f"\n💡 Подсказка: {hint}")


def handle_remember_command(question, explicit_category=None, explicit_text=None):
    candidate = ({"text": explicit_text, "category": explicit_category, "source": "user_explicit", "confidence": 1.0}
                 if explicit_category is not None else detect_fact_candidate(question))
    if not candidate:
        print("⚠️ Не удалось выделить содержимое для сохранения. Память не изменена.")
        return

    result = add_memory(
        text=candidate["text"],
        category=candidate.get("category"),
        source=candidate.get("source", "user_explicit"),
        confidence=candidate.get("confidence", 1.0),
    )
    if not isinstance(result, str) or result.startswith(("MEMORY_READ_FAILED", "MEMORY_WRITE_FAILED", "Пустой текст")):
        print(f"⚠️ Сохранение не подтверждено: {result}")
        return

    # Deterministic read-after-write: a success-shaped return string is not
    # sufficient evidence. Re-open the canonical Memory Core store and compare
    # the complete normalized payload.
    try:
        snapshot = _load_raw()
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("entries"), list):
            raise ValueError("MEMORY_READ_FAILED")
        normalize = lambda value: " ".join(str(value).casefold().replace("ё", "е").split())
        expected = normalize(candidate["text"])
        matches = [
            entry for entry in snapshot["entries"]
            if isinstance(entry, dict) and normalize(entry.get("text", "")) == expected
        ]
        if len(matches) != 1:
            print(f"⚠️ Сохранение не подтверждено: read-back нашёл {len(matches)} точных записей.")
            return
        saved = matches[0]
        if explicit_category is not None and saved.get("category") != explicit_category:
            print("⚠ Запись существует в другой категории. Изменение категории требуется отдельно.")
            return
        if saved.get("source") != candidate.get("source", "user_explicit"):
            print("⚠️ Запись найдена, но источник не совпал. Результат не подтверждён.")
            return
    except Exception as error:
        print(f"⚠️ Не удалось перечитать память после записи: {type(error).__name__}: {error}")
        return

    print(
        f"🧠 Память подтверждена: [{saved.get('category', 'unknown')}] "
        f"id={str(saved.get('id', ''))[:8]} · read-back OK"
    )


def handle_models_command(messages):
    models_text = show_models()
    if models_text:
        messages.append({
            "role": "assistant",
            "content": models_text
        })
        # UI-ветка: слой модели не определён -> без суммаризации (LOCAL-фича)
        trim_history(messages, allow_summary=False)


def handle_clear_command(messages):
    messages.clear()
    print(
        "\nИстория очищена."
    )


def handle_reset_command(state):
    state[
        "model_stats"
    ].clear()

    state[
        "last_glm_failure"
    ] = 0

    save_stats()

    print(
        "\nСтатистика сброшена."
    )


def handle_exit_command():
    save_stats()

    stop_local_server()
    print(
        "\nДо встречи."
    )



def run_brain_multistep_execution(goal=None, task_id=None):
    """Run one persisted Planner task through bounded Tool Bridge execution."""
    print("\n" + "=" * 64)
    print("BRAIN 1.4 — МНОГОШАГОВОЕ ИСПОЛНЕНИЕ")
    print("=" * 64)

    route = None
    if state.get("model_lock_type") == "MANUAL":
        if state.get("model_lock_layer") in ("API", "GEMINI"):
            route = {
                "model": state.get("model_lock"),
                "layer": state.get("model_lock_layer"),
                "lock_type": "MANUAL",
            }
        else:
            print("⚠ Выбрана LOCAL-модель без поддержки Tool Bridge. Переключи модель на API или Gemini.")
            return None
    else:
        candidates = rank_models("reasoning")
        if candidates:
            _model_id = candidates[0].get("id")
            if _model_id:
                route = {
                    "model": _model_id,
                    "layer": "GEMINI" if _model_id in GEMINI_MODELS else "API",
                    "lock_type": "EXECUTION",
                }
    if not route:
        print("⚠ Нет доступной API-модели для исполнения инструментальных шагов.")
        return None

    if task_id:
        try:
            task_record = task_manager.get_task(task_id)
        except task_manager.TaskManagerError as error:
            print(f"⚠ Задача не найдена: {error}")
            return None
        if task_record.get("details") == "LOCAL_GIT_BOUNDED_V1":
            print("⚠ Локальный Git-план нельзя возобновить через общий исполнитель.")
            return None
        goal = task_record.get("title", "")
        plan = task_record.get("plan")
        if not isinstance(plan, dict):
            print("⚠ У задачи нет сохранённого плана. Исполнение остановлено.")
            return None
        if task_record.get("status") == "completed":
            print("ℹ Задача уже завершена.")
            return None
        if task_record.get("status") != "active":
            try:
                task_record = task_manager.start_task(task_id)
            except task_manager.TaskManagerError as error:
                print(f"⚠ Не удалось возобновить задачу: {error}")
                return None
    else:
        if not isinstance(goal, str) or not goal.strip():
            print("⚠ Укажи цель: исполнить <описание задачи>")
            return None
        plan_only = execution_intent.is_plan_only_request(goal)
        analysis_messages = [
            {
                "role": "system",
                "content": (
                    "Ты — аналитик Personal AI Brain. Проанализируй цель, ограничения, "
                    "неизвестные условия, риски и какие наблюдаемые результаты нужно получить. "
                    "Не выполняй действия, не вызывай инструменты и не утверждай, что задача выполнена. "
                    "Ответь кратко и структурированно на русском."
                ),
            },
            {"role": "user", "content": f"Проанализируй цель перед планированием:\n{goal.strip()}"},
        ]
        analysis_ok, analysis_result = _controller_execute_with_moral_review(route, analysis_messages, tools=None)
        if not analysis_ok:
            print(f"⚠ Анализ не выполнен: {_format_execution_model_error(analysis_result)}")
            return None
        analysis_text = str(analysis_result.get("answer", "")).strip()
        if not analysis_text:
            print("⚠ Анализ вернул пустой результат. Исполнение остановлено.")
            return None
        print("\nАНАЛИЗ ЦЕЛИ")
        print(analysis_text[:3000])

        plan_messages = [
            {"role": "system", "content": planner.PLAN_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Построй проверяемый DAG-план для исполнения цели. "
                    f"Не заявляй, что шаги уже выполнены.\n"
                    f"Цель: {goal.strip()}\n\nАнализ:\n{analysis_text[:6000]}"
                ),
            },
        ]
        plan_ok, plan_result = _controller_execute_with_moral_review(route, plan_messages, tools=None)
        if not plan_ok:
            print(f"⚠ Не удалось построить план: {_format_execution_model_error(plan_result)}")
            return None
        try:
            plan = planner.parse_plan_response(plan_result.get("answer", ""), goal)
            task_record = task_manager.create_task(
                goal.strip(),
                details="Анализ Brain 1.4:\n" + analysis_text[:6000],
                plan=plan,
            )
            task_id = task_record["id"]
            if plan_only:
                print("\nРЕЖИМ: ТОЛЬКО ПЛАН — исполнение шагов не запускалось.")
                print("\n" + planner.format_plan(plan))
                print(
                    f"\n💾 План сохранён как ожидающая задача {task_id}. "
                    f"Для явного запуска: исполнить задача {task_id}"
                )
                return {
                    "status": "planned",
                    "task_id": task_id,
                    "plan": plan,
                }
            task_record = task_manager.start_task(task_id)
        except (planner.PlanValidationError, task_manager.TaskManagerError) as error:
            print(f"⚠ План не сохранён или не прошёл проверку: {error}")
            return None


    # После аварийного прерывания in_progress нельзя повторять автоматически:
    # пользователь должен определить, был ли внешний эффект уже применён.
    for interrupted_step in [
        item for item in plan.get("steps", [])
        if item.get("status") == "in_progress"
    ]:
        print(
            f"\n⚠ Шаг {interrupted_step.get('id')} был начат, но его итог не зафиксирован."
            "\nПовтор может дублировать внешний эффект."
        )
        try:
            decision = input("Введи 'готово' с доказательством, 'повторить' если шаг точно не выполнен, или Enter для остановки: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            decision = ""
        if decision == "готово":
            evidence = {}
            for criterion in interrupted_step.get("acceptance_criteria", []):
                try:
                    proof = input(
                        f"Доказательство {criterion.get('id')} ({criterion.get('description')}): "
                    ).strip()
                except (KeyboardInterrupt, EOFError):
                    proof = ""
                if not proof:
                    print("⚠ Без доказательства шаг не будет отмечен завершённым.")
                    interrupt_current_task()
                    return None
                evidence[criterion["id"]] = {
                    "passed": True,
                    "evidence": "Ручная сверка после прерывания: " + proof,
                }
            try:
                planner.complete_step(plan, interrupted_step["id"], evidence)
            except planner.PlanValidationError as error:
                print(f"⚠ Не удалось подтвердить шаг: {error}")
                interrupt_current_task()
                return None
        elif decision == "повторить":
            try:
                confirm_repeat = input(
                    "Подтверди, что действие не было выполнено или безопасно повторяемо [да/нет]: "
                ).strip().lower()
            except (KeyboardInterrupt, EOFError):
                confirm_repeat = ""
            if confirm_repeat != "да":
                print("Исполнение остановлено; шаг не повторялся.")
                interrupt_current_task()
                return None
            interrupted_step["status"] = "pending"
            interrupted_step["evidence"] = {}
            plan["status"] = (
                "in_progress"
                if any(item.get("status") == "completed" for item in plan.get("steps", []))
                else "pending"
            )
        else:
            print("Исполнение остановлено без повторного запуска шага.")
            interrupt_current_task()
            return None
        try:
            task_manager.update_progress(
                task_id,
                note=f"Ручная сверка шага {interrupted_step.get('id')}",
                plan=plan,
                checkpoint={
                    "phase": "manual_reconciliation",
                    "step_id": interrupted_step.get("id"),
                    "decision": decision,
                },
            )
        except task_manager.TaskManagerError as error:
            print(f"⚠ Не удалось сохранить ручную сверку: {error}")
            interrupt_current_task()
            return None

    def interrupt_current_task():
        try:
            current = task_manager.get_task(task_id)
            if current.get("status") == "active":
                task_manager.interrupt_task(task_id)
        except task_manager.TaskManagerError:
            pass

    allowed_tool_names = {
        item.get("function", {}).get("name")
        for item in get_tool_definitions()
        if item.get("function", {}).get("name")
    }

    def approve_tool(tool_name, params):
        return _authorize_model_tool_call(tool_name, params)

    def execute_step(step):
        step_results = {}
        step_messages = [
            {
                "role": "system",
                "content": (
                    "Ты — исполнитель одного шага Personal AI Brain. "
                    "Выполни только указанный шаг с помощью доступных инструментов. "
                    "Не выполняй соседние шаги и не выдумывай результаты. "
                    "Для каждого действия используй инструмент; после результата "
                    "кратко сообщи, что реально сделано и что осталось. "
                    "Если инструмент не нужен, объясни почему. "
                    "Любой инструмент, кроме безопасного чтения, потребует подтверждения пользователя."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Общая цель: {goal}\n"
                    f"Шаг: {step.get('id')} — {step.get('title')}\n"
                    f"Описание: {step.get('description')}\n"
                    f"Критерии:\n" + "\n".join(
                        f"- {item.get('id')}: {item.get('description')}"
                        for item in step.get("acceptance_criteria", [])
                    )
                ),
            },
        ]
        ok, result = run_with_tools(
            route,
            step_messages,
            _executed_calls=set(),
            _denied_tools=set(),
            _tool_results=step_results,
            allowed_tool_names=allowed_tool_names,
            before_tool_call=approve_tool,
        )
        normalized = []
        for (name, raw_args), tool_result in step_results.items():
            try:
                params = json.loads(raw_args) if isinstance(raw_args, str) else {}
            except Exception:
                params = {}
            normalized.append({
                "tool_name": name,
                "params": params if isinstance(params, dict) else {},
                "result": tool_result,
            })
        return {
            "ok": ok,
            "answer": result.get("answer", "") if isinstance(result, dict) else "",
            "error": result.get("error") if isinstance(result, dict) else "INVALID_MODEL_RESULT",
            "tool_results": normalized,
        }

    def verify_step(step, outcome):
        tool_results = outcome.get("tool_results", [])
        for item in tool_results:
            result = item.get("result") or {}
            if result.get("ok") is not True:
                return {"status": "FAIL", "reason": str(result.get("error") or "TOOL_FAILED")}
            goal_check = result.get("goal_verification") or {}
            if goal_check.get("status") == "FAIL":
                return {
                    "status": "FAIL",
                    "reason": ", ".join(goal_check.get("reasons", [])) or "GOAL_VERIFICATION_FAILED",
                }

        criteria = step.get("acceptance_criteria", [])
        evidence = {}
        if len(criteria) == 1 and len(tool_results) == 1:
            goal_check = (tool_results[0].get("result") or {}).get("goal_verification") or {}
            if goal_check.get("status") == "PASS":
                evidence[criteria[0]["id"]] = {
                    "passed": True,
                    "evidence": (
                        f"Goal Verifier PASS; tool={tool_results[0].get('tool_name')}; "
                        + ", ".join(goal_check.get("reasons", []))
                    ),
                }
                return {"status": "PASS", "evidence": evidence}

        print(f"\nПроверка шага {step.get('id')}: автоматических доказательств недостаточно.")
        for criterion in criteria:
            print(f"Критерий: {criterion.get('id')} — {criterion.get('description')}")
            try:
                proof = input("Введи наблюдаемое подтверждение (пусто — остановить): ").strip()
            except (KeyboardInterrupt, EOFError):
                proof = ""
            if not proof:
                return {"status": "UNCERTAIN", "reason": "HUMAN_VERIFICATION_REQUIRED"}
            evidence[criterion["id"]] = {
                "passed": True,
                "evidence": "Подтверждение пользователя: " + proof,
            }
        return {"status": "PASS", "evidence": evidence}

    def persist(event, current_plan, step, detail):
        step_id = step.get("id") if isinstance(step, dict) else None
        checkpoint = {
            "phase": event,
            "step_id": step_id,
            "completed_steps": [
                item["id"] for item in current_plan.get("steps", [])
                if item.get("status") == "completed"
            ],
            "detail": detail,
        }
        task_manager.update_progress(
            task_id,
            note=f"{event}: {step_id or 'all'}",
            plan=current_plan,
            checkpoint=checkpoint,
        )

    report = execution_engine.run_multistep(
        goal,
        plan,
        execute_step,
        verify_step,
        persist=persist,
        max_safe_retries=1,
    )

    if report.get("status") == "completed":
        try:
            task_manager.complete_task(task_id)
        except task_manager.TaskManagerError as error:
            report["status"] = "paused"
            report["reason"] = "TASK_COMPLETION_PERSISTENCE_FAILED"
            print(f"⚠ План выполнен, но статус задачи не сохранён: {error}")
    else:
        try:
            current_task = task_manager.get_task(task_id)
            if current_task.get("status") == "active":
                task_manager.interrupt_task(task_id)
        except task_manager.TaskManagerError:
            pass

    print("\n" + execution_engine.format_report(report))
    print(f"ID задачи: {task_id}")
    return report


def _build_private_context_messages(layer, question, active_chat_domain, active_chat_id):
    """Build user-derived context blocks without exposing them to remote models."""
    if not context_manager.private_context_allowed(layer):
        return [{
            "role": "system",
            "name": "privacy_boundary",
            "content": (
                "Private memory, prior chat history and user-authored skill "
                "descriptors are unavailable on this non-local route. "
                "Do not claim to have consulted them."
            ),
        }]

    private_messages = []
    memory_context = get_relevant_memory(question, context_domain=active_chat_domain)
    if memory_context:
        private_messages.append({
            "role": "system",
            "name": "memory",
            "content": memory_context,
        })

    # Only prior chats from the active chat domain; current chat excluded.
    chat_history_context = context_personalization.build_chat_history_context(
        question,
        context_domain=active_chat_domain,
        active_chat_id=active_chat_id,
    )
    if chat_history_context:
        private_messages.append({
            "role": "system",
            "name": "chat_recall",
            "content": chat_history_context,
        })

    # User-authored skill descriptors are private local context too.
    selected_skills = skills_manager.select_skills(question)
    skill_context = skills_manager.render_skill_context(selected_skills)
    if skill_context:
        private_messages.append({
            "role": "system",
            "name": "skill_guidance",
            "content": skill_context,
        })
    return private_messages


def handle_offline_command(action):
    """Direct terminal control; never a tool-call or model-output action."""
    if action == "status":
        info = offline_mode.status()
        print("Сетевой режим: " + ("OFFLINE" if info["enabled"] else "ONLINE"))
        print(f"Заблокировано операций: {info['blocked_operations']}")
        print("Граница защиты: приложение Brain, не системный firewall Android.")
        return info
    if action == "off":
        if not API_KEY:
            print("OFFLINE сохранён: для ONLINE сначала настрой OPENROUTER_API_KEY и перезапусти Brain.")
            return {"ok": False, "error": "OPENROUTER_API_KEY_MISSING"}
        was_offline = offline_mode.is_enabled()
        offline_mode.disable()
        state.pop("cloud_sensitive_consent_until", None)
        if was_offline:
            mcp_bridge.mcp_start()
        print("ONLINE: внешние маршруты снова доступны; текущая модель не переключена.")
        return {"ok": True, "enabled": False}
    if action != "on":
        return {"ok": False, "error": "UNKNOWN_OFFLINE_COMMAND"}
    offline_mode.enable()
    state.pop("cloud_sensitive_consent_until", None)
    controller_unlock()
    controller_set_local_enabled(True)
    mcp_bridge.mcp_stop()
    if MOBILE_DASHBOARD_HANDLE is not None:
        handle_mobile_dashboard_stop_command()
    print("OFFLINE: внешние маршруты заблокированы; выбираю Qwen3." if terminal_ui.diagnostics_enabled()
          else "Автономный режим · запуск Qwen3…")
    if not start_local_server("qwen3"):
        print("Qwen3 недоступна. OFFLINE сохранён; облачного резерва нет.")
        return {"ok": False, "error": "LOCAL_SERVER_START_FAILED", "enabled": True}
    controller_lock_manual("qwen3", "LOCAL")
    print("Qwen3 активна. OFFLINE включён." if terminal_ui.diagnostics_enabled() else "✓ Qwen3 готова · OFFLINE")
    return {"ok": True, "enabled": True}


def handle_local_continuation(pending, chat_id):
    """One direct, display-only continuation; never route to a cloud provider."""
    if not local_continuation.route_matches(pending, chat_id, state):
        print("Нет доступного незавершённого LOCAL-ответа в этом чате.")
        return False
    route = {"model": pending.model_id, "layer": "LOCAL"}
    ok, result = controller_execute(route, pending.messages(), continuation=True)
    if ok and architecture_recall.unverified_local_tool_claim(result):
        ok, result = False, {"error": "LOCAL_UNVERIFIED_TOOL_CLAIM"}
    log_decision(task="local_continuation", layer="LOCAL", model_id=pending.model_id,
                 actual_model=result.get("model") if ok else None, ok=ok,
                 elapsed=result.get("time", 0.0),
                 error=None if ok else result.get("error"))
    if ok:
        print("Продолжение (отдельная генерация; в историю и память не записано):")
        print(result["answer"])
    else:
        print("⚠ Продолжение не завершено: " + str(result.get("error", "LOCAL_CONTINUATION_FAILED")))
        partial = result.get("local_partial_answer")
        if partial and not architecture_recall.unverified_local_tool_claim({"answer": partial}):
            print(partial)
        print("Автоматического повтора нет. Можно задать новый, более конкретный запрос.")
    return ok


def run_local_numbered_list(session, chat_id, chat_domain="general"):
    """Display verified output only; no task/chat/fact writes or remote routing."""
    if not session.matches(chat_id, state) or ACTIVE_MODE != "conversation":
        print("LOCAL: список доступен только в исходном чате и с той же ручной моделью.")
        return False
    if session.completed:
        print(session.partial_report())
        return True
    if not session.resume_control():
        print(session.status())
        print("Этот список нельзя продолжить.")
        return False
    route = {"model": session.model_id, "layer": "LOCAL"}
    # A self-contained topic needs no ambient memory, other chats or skills.
    # Explicit references retain the existing private retrieval route, but
    # only the topic is used as the retrieval query (not format/count words).
    # Mandatory Moral Core and owner moral rules remain independently enforced
    # by controller_execute for every dispatch.
    base = [{"role": "system", "content": moral_core.build_system_instruction(
        moral_core.BASE_SYSTEM_INSTRUCTION)}]
    scope = local_segmented_list.context_scope(session.topic)
    if scope == "referenced":
        base.extend(_build_private_context_messages("LOCAL", session.topic, chat_domain, chat_id))
    terminal_ui.diagnostic(f"[LOCAL_LIST_CONTEXT] scope={scope} optional_blocks={len(base) - 1}")
    grammar_confirmed = False
    emit = lambda line: print(line, flush=True)
    diagnostics = terminal_ui.diagnostics_enabled()
    live = local_live_control.LiveInput(session, emit=emit)
    if live.enabled:
        if diagnostics:
            emit("Управление во время генерации: «Сколько осталось?», «Приостанови выполнение», "
                 "«Продолжай выполнение», «Покажи результат на данный момент», «Останови выполнение». "
                 "Пауза и остановка — после текущего запроса.")
        else:
            emit("Команды: «Сколько осталось?», «Приостанови выполнение», «Продолжай выполнение», "
                 "«Покажи результат на данный момент», «Останови выполнение».")
    def on_verified(rows):
        emit("\n" + "\n".join(rows) + "\n")
    def execute(prompt, *, segment_spec, outline=False, review=False):
        nonlocal grammar_confirmed
        if not session.matches(chat_id, state):
            return False, {"error": "LOCAL_SEGMENT_ROUTE_BLOCKED", "http_attempts": 0}
        ok, result = live.call(lambda: controller_execute(
            route, base + [{"role": "user", "content": prompt}],
            segmented=True, segment_spec=segment_spec, probe_grammar=not grammar_confirmed,
            **({"outline": True} if outline else {}), **({"review": True} if review else {})))
        if ok or (isinstance(result, dict) and result.get("http_attempts", 0) > 0):
            grammar_confirmed = True
        if ok and architecture_recall.unverified_local_tool_claim(result):
            return False, {"error": "LOCAL_UNVERIFIED_TOOL_CLAIM", "http_attempts": result.get("http_attempts", 1)}
        return ok, result
    trace = emit if diagnostics else terminal_ui.diagnostic
    ok = session.prepare_outline(execute, emit=trace) and session.run(
        execute, emit=trace, review=execute, on_verified=None if diagnostics else on_verified
    )
    session.halt_at_boundary()
    if diagnostics:
        print(session.partial_report())
    elif not ok:
        # Committed blocks were already shown. Show accepted staged rows once,
        # never rejected or unfinished model text.
        if session.staged:
            print("\n".join(row["line"] for _, row in sorted(session.staged.items())))
        print(session.status())
    if not ok:
        if session.last_error == "LOCAL_LIST_PAUSED":
            print("Список приостановлен. Проверенные пункты сохранены в RAM. Продолжи выполнение.")
            return False
        if session.last_error == "LOCAL_LIST_STOPPED":
            print("Список остановлен. Проверенные пункты доступны до смены задачи или выхода из Brain.")
            return False
        print("⚠ Список не завершён: " + str(session.last_error))
        if session.last_error == "LOCAL_GRAMMAR_UNAVAILABLE":
            print("Локальный сервер не подтвердил поддержку формата. Запрос с личным контекстом не отправлен.")
        elif session.last_error == "LOCAL_GRAMMAR_REQUEST_REJECTED":
            print("Локальный сервер отклонил запрос с грамматикой. Без неё повтор не выполнялся.")
        if session.last_rejected is not None:
            print("Просмотр локального отклонённого текста: Покажи отклонённый ответ")
        if session.can_resume:
            print(("Повторить построение тематического плана: " if session.needs_outline and not session.outline
                   else "Повторить только непроверенные пункты: ") + local_segmented_list.RESUME)
    else:
        terminal_ui.diagnostic(f"Лексический фильтр завершён; предупреждений: {len(session.quality_warnings)}.")
        terminal_ui.diagnostic(f"Языковой фильтр: проверок строк {session.language_checked}; "
                               f"языковых и эпистемических предупреждений: {len(session.language_warnings)}.")
        for number, code in sorted(session.language_warnings):
            terminal_ui.diagnostic(f"  Пункт {number}: {code} (требует проверки, не доказанная ошибка).")
        terminal_ui.diagnostic(f"Выборочная семантическая проверка: {session.reviewed_count}/{session.count}; "
                               f"запросов: {session.review_attempts}; пропусков этапа: {session.review_skipped}; "
                               f"неопределённых результатов: {session.review_unresolved}.")
        if diagnostics:
            print("Структура проверена; грамотность, смысловая уникальность, отсутствие противоречий и фактическая точность не гарантированы. В историю и память не записано.")
        else:
            print(f"✓ Готово · {len(session.lines)}/{session.count}")
            if session.quality_warnings or session.language_warnings or session.review_unresolved:
                print("⚠ Есть замечания к качеству; факты требуют проверки.")
            print("Проверена структура, не достоверность фактов. В память не записано.")
    return ok


def show_local_list_rejected(session, chat_id):
    """Read-only terminal view, scoped to the originating manual LOCAL session."""
    if session is None or not session.matches(chat_id, state) or ACTIVE_MODE != "conversation":
        print("Нет доступного отклонённого ответа LOCAL в этом чате.")
        return False
    print(session.rejected_report())
    return session.last_rejected is not None


def main():
    # Безопасная проверка обновлений до запуска сервисов и загрузки пользовательских данных.
    try:
        if offline_mode.is_enabled():
            _update_result = {}
            terminal_ui.diagnostic("OFFLINE: автообновление GitHub пропущено.")
        else:
            import brain_auto_update
            _update_result = brain_auto_update.apply_update_if_safe()
    except Exception as _update_error:
        # Сбой обновления не должен блокировать запуск основной системы.
        print(f"⚠️ Проверка обновлений пропущена: {_update_error}")
        _update_result = {}

    if _update_result.get("status") == "updated":
        print(
            "\n⬆️ Brain обновлён: "
            f"{_update_result.get('from', '')[:8]} → "
            f"{_update_result.get('to', '')[:8]}"
        )
        print(f"Резервная копия Git: {_update_result.get('backup')}")
        print("Перезапуск Brain для загрузки новой версии...")
        os.execv(
            sys.executable,
            [sys.executable, os.path.abspath(__file__), *sys.argv[1:]],
        )
    elif _update_result.get("status") == "current":
        _commit = _update_result.get("commit", "")
        terminal_ui.diagnostic(f"ℹ️ Автообновление: Brain уже актуален ({_commit[:8]})")
    elif _update_result.get("status") == "skipped":
        _reason = _update_result.get("reason")
        if _reason not in ("not_fast_forward",):
            print(f"ℹ️ Автообновление не применено: {_reason}")

    # Авто-остановка серверов при выходе
    import atexit
    import signal

    def _shutdown(signum=None, frame=None):
        global MOBILE_DASHBOARD_HANDLE
        if MOBILE_DASHBOARD_HANDLE is not None:
            try:
                MOBILE_DASHBOARD_HANDLE.stop()
            except Exception:
                pass
            MOBILE_DASHBOARD_HANDLE = None
        mcp_bridge.mcp_stop()
        stop_local_server()
        # Убиваем ВСЕ оставшиеся llama-server (включая те, что не в dict)
        cleanup_llama_servers()
        if signum is not None:
            sys.exit(0)

    atexit.register(_shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    # Recover an interrupted multi-store restore before loading memory or starting MCP.
    try:
        from memory.transactional_restore import recover_interrupted_restore_transactions
        _restore_recovery = recover_interrupted_restore_transactions(
            MEMORY_FILE,
            str(task_manager.DEFAULT_STORE),
            module_manager.STATE_PATH,
        )
        if not _restore_recovery.get("ok"):
            print("⛔ Не удалось безопасно завершить восстановление резервной копии.")
            print("Brain остановлен: сохранены rollback-данные для ручной проверки.")
            return
        if _restore_recovery.get("recovered"):
            print(
                "♻️ Прерванная транзакция восстановления отменена: "
                f"{_restore_recovery['recovered']} операция(и)"
            )
    except Exception:
        print("⛔ Проверка восстановления не пройдена. Brain остановлен.")
        return

    # OFFLINE does not launch the optional external Node runtime.
    if offline_mode.is_enabled():
        terminal_ui.diagnostic("OFFLINE: внешний процесс MCP не запущен; локальные native-функции доступны.")
    else:
        mcp_bridge.mcp_start()


    # Инициализация долговременной памяти
    try:
        memory_data = load_memory()
        terminal_ui.diagnostic(f"🧠 Память загружена: {len(memory_data.get('entries', []))} записей")
    except Exception as e:
        print(f"⚠️ Ошибка загрузки памяти: {e}")

    # Хранилище предложений использует существующую директорию AI_Brain.
    global TOOL_PROPOSAL_MANAGER
    try:
        _proposal_store = os.path.join(os.path.dirname(MEMORY_FILE), "tool_proposals.json")
        TOOL_PROPOSAL_MANAGER = phase4_proposal_manager.ToolProposalManager(
            _proposal_store, REGISTRY
        )
    except Exception as _proposal_error:
        TOOL_PROPOSAL_MANAGER = None
        print(f"⚠️ Хранилище предложений недоступно: {_proposal_error}")

    load_stats()

    try:
        _recovered_tasks = task_manager.recover_active_tasks()
        if _recovered_tasks:
            print(f"♻️ Восстановлено прерванных задач: {len(_recovered_tasks)}")
    except task_manager.TaskManagerError as _task_error:
        print(f"⚠️ Хранилище задач недоступно: {_task_error}")

    print()

    if terminal_ui.diagnostics_enabled():
        print("=" * 64)
        print("🧠 PERSONAL AI BRAIN")
        print("   v1.0")
        print("=" * 64)
        print("\nПерсональный AI-ассистент")
        print("Автовыбор модели · Память · Инструменты · Многострочный ввод: long")
        print("Подсказка: введи «меню команд», чтобы открыть справочник.")
    else:
        print("─" * 32)
        print("🧠 Personal AI Brain · v1.0")
        print("─" * 32)
        print("«Меню команд» — справка")

    _active_chat = chat_system.load_or_create_active_chat()
    _active_chat_id = _active_chat.get("id") if _active_chat else None
    _active_chat_title = (_active_chat.get("title") if _active_chat else None) or "Новый чат"
    _active_chat_created_at = _active_chat.get("created_at") if _active_chat else None
    _active_chat_domain = (_active_chat.get("context_domain") if _active_chat else None) or "general"

    messages = []

    messages.append({
        "role": "system",
        "content": moral_core.build_system_instruction(moral_core.BASE_SYSTEM_INSTRUCTION)
    })

    # Patch 2.1: восстановить conversation из active chat.
    # system prompt уже добавлен выше; transient сообщения восстановлению не подлежат
    # (по контракту 2.2 они не будут сохранены).
    if _active_chat:
        for _m in (_active_chat.get("messages") or []):
            if _m.get("role") != "system":
                messages.append(_m)

    # --------------------------------------------------------
    # WARMUP — прогрев модели перед началом работы
    # --------------------------------------------------------

    if offline_mode.is_enabled():
        terminal_ui.diagnostic("OFFLINE: облачный прогрев пропущен.")
        handle_offline_command("on")
    else:
        print()
        print("⏳ Прогрев модели...")

        warmup_messages = [
            {"role": "system", "content": "Ты — помощник. Ответь коротко."},
            {"role": "user", "content": "Привет"}
        ]

        warmup_success = False
        last_warmup_error = None
        warmup_route = controller_route("general")

        if not warmup_route:
            print("⏳ Подбираю доступный AI...")
            print("⚠️ Сейчас нет свободного AI. Попробуйте ещё раз через несколько минут.")
        else:
            warmup_model = warmup_route.get("model", PRIMARY_MODEL)

            for warmup_attempt in range(1, 4):
                try:
                    ok, warmup_result = ask_warmup_model(
                        warmup_route,
                        warmup_messages,
                    )

                    if ok:
                        warmup_success = True
                        break

                    error = warmup_result.get("error", "")
                    last_warmup_error = error
                    if error in ("WARMUP_SKIPPED_NON_FREE_MODEL",) or error.startswith(
                        "WARMUP_UNSUPPORTED_LAYER:"
                    ):
                        # Детерминированный отказ: повторять запрос не нужно.
                        break
                    if error == "429":
                        # Эта модель в лимите, пробуем следующую
                        warmup_route = controller_route("general")
                        if not warmup_route:
                            break
                        warmup_model = warmup_route.get("model", PRIMARY_MODEL)
                        continue

                except Exception:
                    pass

                time.sleep(1 + warmup_attempt)

            if warmup_success:
                print(f"✅ Модель готова к работе ({warmup_model.split('/')[-1]})")
            elif last_warmup_error == "WARMUP_SKIPPED_NON_FREE_MODEL":
                print(
                    f"⏭ Прогрев пропущен: {warmup_model} не подтверждена как бесплатная; "
                    "платный запрос не отправлялся."
                )
            elif last_warmup_error and last_warmup_error != "429":
                warmup_layer = warmup_route.get("layer", "API")
                print(
                    f"⚠ Ошибка прогрева [{warmup_layer}:{warmup_model}]: "
                    f"{last_warmup_error}"
                )
            else:
                print("⏳ Подбираю доступный AI...")
                print("⚠️ Сейчас нет свободного AI. Попробуйте ещё раз через несколько минут.")

    print()

    last_memory_entry_id = None
    # Private, immediate-turn snapshot only; never persisted or routed externally.
    _previous_architecture = None
    _pending_local_answer = None
    _numbered_session = None

    while True:

        try:

            question = input(
                f"\nТы [{_active_chat_title}]: "
            ).strip()

        except (
            KeyboardInterrupt,
            EOFError
        ):

            print(
                "\nВыход."
            )

            break

        if not question:

            continue

        voice_input = False
        command = question.lower()

        # Автоматически объединяем строки/сообщения, поступившие подряд.
        # Команда long сохраняет прежний ручной режим без изменений.
        if not (command == "long" or (command.startswith("long") and len(question) > 4)):
            _text, _cancelled, _was_empty = _collect_burst_input(
                question, reader=input, idle_timeout=2.0
            )
            if _cancelled:
                print("\n⚠ Автоматический ввод отменён.")
                continue
            if not _was_empty:
                question = _text
                command = question.lower()
                if "\n" in question:
                    terminal_ui.diagnostic(f"\n📝 Автоматически объединено строк: {question.count(chr(10)) + 1}")

        # ----------------------------------------------------
        # [20] LONG — многострочный ввод (защита от bracketed paste)
        # ----------------------------------------------------

        if command == "long" or (command.startswith("long") and len(question) > 4):
            glued_first_line = question[4:] if command != "long" else None
            print("\n📝 Режим многострочного ввода. Вставляй текст, "
                  "в конце введи строку 'конец' на отдельной строке.")
            initial = [glued_first_line] if glued_first_line else None
            # Variant D: temporarily replace SIGINT handler so Ctrl+C
            # in long mode raises KeyboardInterrupt (caught by helper),
            # instead of triggering _shutdown (which exits Brain).
            _old_sigint = signal.getsignal(signal.SIGINT)
            try:
                signal.signal(signal.SIGINT, signal.default_int_handler)
                _text, _cancelled, _was_empty = _collect_multiline_input(
                    reader=input, initial_lines=initial
                )
            finally:
                signal.signal(signal.SIGINT, _old_sigint)
            if _cancelled:
                print("\n⚠ Ввод отменён.")
                continue
            if _was_empty:
                print("\n⚠ Пустой ввод, отменено.")
                continue
            question = _text
            command = question.lower()


        _list_active = (_numbered_session is not None and not _numbered_session.completed
                        and ACTIVE_MODE == "conversation"
                        and _numbered_session.matches(_active_chat_id, state))
        _list_action = local_segmented_list.command_intent(question, active=_list_active)
        if _list_action is not None:
            _pending_local_answer = None
            _previous_architecture = None
            if (_numbered_session is None or ACTIVE_MODE != "conversation"
                    or not _numbered_session.matches(_active_chat_id, state)):
                _numbered_session = None
                print("Нет активного LOCAL-списка в этом чате.")
            elif _list_action == "cancel":
                _numbered_session = None
                print("LOCAL: временный список отменён.")
            elif _list_action in {"status", "partial", "pause", "stop"}:
                local_live_control.handle_command(_numbered_session, _list_action)
            elif _list_action == "rejected":
                show_local_list_rejected(_numbered_session, _active_chat_id)
            else:
                run_local_numbered_list(_numbered_session, _active_chat_id, _active_chat_domain)
            continue
        # Unrelated accepted input clears the temporary list and its contents.
        _numbered_session = None
        if local_continuation.command_intent(question):
            _previous_architecture = None
            _resume_answer, _pending_local_answer = _pending_local_answer, None
            try:
                handle_local_continuation(_resume_answer, _active_chat_id)
            finally:
                _resume_answer = None
            continue
        # Any different accepted command or question invalidates the RAM snapshot.
        _pending_local_answer = None

        _offline_action = offline_mode.command_intent(question)
        if _offline_action is not None:
            handle_offline_command(_offline_action)
            continue
        if offline_mode.is_enabled() and command in {"voice", "голос", "панель web", "dashboard web"}:
            print("OFFLINE: этот внешний или необязательный сервис недоступен.")
            continue

        # Direct terminal input only; preserve original question and all
        # existing handlers, permissions and routing for unmatched input.
        _principle_number = architecture_recall.principle_reference(question)
        if _previous_architecture is not None and _principle_number is not None:
            _passage = architecture_recall.resolve_principle(_previous_architecture, _principle_number)
            _previous_architecture = None
            if _passage is None:
                print("Не удалось однозначно найти этот принцип в предыдущем ответе. Укажи его текст или снова запроси список.")
                continue
            print("Источник (точный фрагмент постоянной памяти):\n" + _passage)
            _explain_route = None
            if state.get("model_lock_type") == "MANUAL" and state.get("model_lock_layer") == "LOCAL":
                _explain_route = {"layer": "LOCAL", "model": state.get("model_lock")}
            try:
                _explanation = architecture_recall.explain_local(_passage, _explain_route, controller_execute)
            except Exception:
                _explanation = None
            if _explanation:
                print("\nПояснение локальной модели (интерпретация, не новое правило):\n" + _explanation)
            else:
                print("\nПояснение не получено. Точный источник показан; внешний провайдер не вызывался.")
            continue
        _previous_architecture = None
        if architecture_recall.architecture_read_request(question):
            try:
                _previous_architecture = read_architecture_records()
                print(architecture_recall.format_records(_previous_architecture))
            except MemoryReadError:
                _previous_architecture = ()
                print("⚠ Не удалось прочитать архитектурную память. Данные не изменены.")
            continue
        if moral_principles_read_request(question):
            _owner_moral = moral_core.owner_moral_context(_load_raw())
            if _owner_moral is None:
                print("⚠ Не удалось прочитать моральную память.")
            elif not _owner_moral:
                print("Действующих моральных принципов владельца нет.")
            else:
                print(_owner_moral)
                print("Источник: постоянная память. Это проверка чтения, не доказательство соблюдения моделью.")
            continue
        _categorized_memory = categorized_memory_request(question)
        if _categorized_memory is not None:
            handle_remember_command(question, *_categorized_memory)
            continue
        _memory_edit = memory_edit_request(question)
        if _memory_edit is not None:
            handle_owner_memory_edit(*_memory_edit)
            continue
        _memory_command = memory_command(question)
        if _memory_command is not None:
            question = _memory_command
            command = question.lower()
        _chat_task_command = chat_task_command(question)
        if _chat_task_command is not None:
            question = _chat_task_command
            command = question.lower()
        _resolved_command = read_only_command(question)
        if _resolved_command is not None:
            command = _resolved_command
        _inspection_command = inspection_command(question)
        if _inspection_command is not None:
            command = _inspection_command

        if command == "меню команд":
            print(render_command_menu())
            continue

        # ----------------------------------------------------
        # ВЫХОД
        # ----------------------------------------------------

        if command in {
            "выход",
            "exit",
            "quit",
            "q"
        }:

            handle_exit_command()

            break

        if command in {"журнал проверить", "audit verify"}:
            from action_audit import verify_action_audit
            _audit_check = verify_action_audit()
            if not _audit_check.get("ok"):
                print("⚠️ Журнал аудита не прошёл проверку: " + str(_audit_check.get("error")))
            elif _audit_check.get("legacy_unverified"):
                print("⚠️ Найден старый журнал без цепочки хешей. Следующая запись выполнит безопасную миграцию.")
            else:
                print(
                    "✅ Журнал проверен: "
                    f"событий={_audit_check.get('events')}, "
                    f"архивов={_audit_check.get('archives')}, "
                    f"история ограничена={_audit_check.get('history_truncated')}"
                )
            continue

        # P4.3.2: proposal commands are accepted only from direct terminal input.
        if command == "предложения" or command.startswith("предложение "):
            phase4_proposal_commands.handle_proposal_command(
                command, TOOL_PROPOSAL_MANAGER
            )
            continue

        # ----------------------------------------------------
        # MODEL CONTROLLER
        # ----------------------------------------------------

        # ----------------------------------------------------
        # [17] RUN — вызов TOOL CONTROLLER (shell)
        # ----------------------------------------------------

        # ----------------------------------------------------
        # [18] READ — вызов TOOL CONTROLLER (files, read-only)
        # ----------------------------------------------------

        # ----------------------------------------------------
        # [18] WRITE — вызов TOOL CONTROLLER (files, create-only)
        # ----------------------------------------------------

        if command.startswith("write "):
            handle_write_command(question)
            continue

        if command.startswith("read "):
            handle_read_command(question)
            continue

        if command.startswith("run "):
            handle_run_command(question)
            continue

        _model_intent_command = model_command(question)
        _cloud_model_id = cloud_model_id(question, GEMINI_MODELS)
        controller_result = (
            controller_switch(_cloud_model_id, exact_cloud=True)
            if _cloud_model_id is not None
            else controller_handle_model_command(_model_intent_command or question)
        )

        if controller_result is not None:
            # UI: человеческое сообщение вместо технического dict
            _cr_layer = controller_result.get("layer") if isinstance(controller_result, dict) else None
            _cr_model = controller_result.get("model") if isinstance(controller_result, dict) else None
            _cr_lock = controller_result.get("lock_type") if isinstance(controller_result, dict) else None
            _cr_message = controller_result.get("message") if isinstance(controller_result, dict) else None

            _local_display = {
                "qwen3": "Qwen 3 4B",
                "qwen25_3b": "Qwen 2.5 3B",
            }

            if controller_result.get("error"):
                print(f"⚠ Ошибка управления моделью: {controller_result['error']}")
            elif "local_models" in controller_result:
                for _entry in controller_result["local_models"]:
                    _name = _local_display.get(_entry["name"], _entry["name"])
                    _availability = "разрешена" if _entry["enabled"] else "отключена"
                    print(f"  {_name} — {_availability}")
            elif "mode" in controller_result and not _cr_message:
                print(f"Режим выбора: {controller_result['mode']}")
                print(f"Выбранная модель: {_local_display.get(_cr_model, _cr_model) or 'автовыбор'}")
                print(f"Слой: {_cr_layer or 'не выбран'}")
            elif _cr_layer == "LOCAL" and _cr_model:
                _display_name = _local_display.get(_cr_model, _cr_model)
                print(f"📱 {_display_name} активна")
            elif _cr_lock == "AUTO":
                print("🧠 Автовыбор AI активен")
            elif _cr_lock == "MANUAL" and _cr_model:
                _display_name = _local_display.get(_cr_model, _cr_model)
                print(f"🧠 Модель: {_display_name}")
            elif _cr_message:
                print(f"🧠 {_cr_message}")
            elif controller_result is not None:
                print("🧠 Состояние модели обновлено")
            continue

        # ----------------------------------------------------
        # ----------------------------------------------------
        # АВТОМАТИЧЕСКОЕ ЗАПОМИНАНИЕ
        # ----------------------------------------------------

        if is_explicit_memory_request(question):
            handle_remember_command(question)
            continue

        # СТАТУС
        # ----------------------------------------------------

        if command in {
            "облако разрешить личные данные один раз",
            "облако запретить",
        }:
            handle_cloud_consent_command(command)
            continue

        _mode_intent_command = mode_command(question)
        if _mode_intent_command or command == "режим" or command.startswith("режим "):
            handle_mode_command(_mode_intent_command or question, messages)
            continue

        if command in {"панель web", "dashboard web"}:
            handle_mobile_dashboard_command()
            continue

        if command in {"панель остановить", "dashboard stop"}:
            handle_mobile_dashboard_stop_command()
            continue

        if command in {"панель", "dashboard"}:
            handle_dashboard_command()
            continue

        if command in {
            "статус",
            "status"
        }:

            handle_status_command()

            continue

        # ----------------------------------------------------
        # ПАМЯТЬ — очередь кандидатов (Fact Extraction 2.0)
        # ----------------------------------------------------

        if command in {"память кандидаты", "память очередь"}:
            handle_memory_candidates_command()
            continue

        if command.startswith("память подтвердить"):
            handle_confirm_candidate_command(question)
            continue

        if command in {"память очистить-очередь", "память очистить очередь"}:
            handle_clear_candidates_command()
            continue

        # ----------------------------------------------------
        # МОДЕЛИ
        # ----------------------------------------------------

        # ----------------------------------------------------
        # SELFCHECK
        # ----------------------------------------------------

        # ----------------------------------------------------
        # VOICE — голосовой ввод (STT до модели, затем обычный pipeline)
        # ----------------------------------------------------

        if command in {
            "voice",
            "голос"
        }:

            recognized = voice_cmd()

            if not recognized:
                continue

            print(f"\n🎤 Распознано: {recognized}\n")
            # Подменяем вопрос: command остаётся "voice", другие ветки не
            # совпадут, поток доходит до detect_task -> route -> run_with_tools
            question = recognized
            voice_input = True

        # ----------------------------------------------------
        # BRIEF — брифинг из памяти (без модели, read-only)
        # ----------------------------------------------------

        if command in {
            "brief",
            "брифинг"
        }:

            brief_cmd()

            # БРИФИНГ-постобработка (Termux:API):
            # батарея + notification поверх вывода brief_cmd
            try:
                import subprocess as _sp, json as _json
                from datetime import datetime as _dt

                entries = _load_raw().get("entries", [])
                recent = sorted(
                    entries,
                    key=lambda e: str(e.get("timestamp", "")),
                    reverse=True
                )[:7]

                try:
                    _r = _sp.run(
                        ["termux-battery-status"],
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                    _b = _json.loads(_r.stdout)
                    batt = (
                        f"🔋 {_b.get('percentage', '?')}%, "
                        f"{_b.get('status', '?')}, "
                        f"{_b.get('temperature', '?')}°C"
                    )
                except Exception:
                    batt = "🔋 недоступна"

                lines = [
                    f"БРИФИНГ — {_dt.now().strftime('%d.%m.%Y %H:%M')}",
                    f"Записей в памяти: {len(entries)}",
                    batt,
                ]

                if recent:
                    lines.append("Свежие записи:")
                    for e in recent:
                        _t = " ".join(str(e.get("text", "")).split())
                        lines.append(
                            f"  • [{e.get('category', '?')}|imp {e.get('importance', '?')}] {_t[:110]}"
                        )

                brief = "\n".join(lines)

                _res = tool_execute("notify_user", {
                    "title": "AI Brain — Брифинг",
                    "message": brief[:512],
                })

                if not _res.get("ok"):
                    print(
                        f"  ⚠ Notification не доставлен: "
                        f"{_res.get('error')}"
                    )

            except Exception as e:
                print(f"  ⚠ Notification-блок брифинга не удался: {e}")

            continue

        if command in {
            "selfcheck",
            "диагностика"
        }:

            selfcheck_cmd()

            continue

        if command in {
            "модели",
            "models"
        }:

            handle_models_command(messages)

            continue

        # ----------------------------------------------------
        # РЕЙТИНГ
        # ----------------------------------------------------

        if command in {
            "рейтинг",
            "статистика",
            "stats",
            "statistics"
        }:

            handle_statistics_command()

            continue

        # ----------------------------------------------------
        # ОЧИСТКА
        # ----------------------------------------------------

        if command in {
            "очистить",
            "clear"
        }:

            handle_clear_command(messages)

            continue

        # ----------------------------------------------------
        # ЧАТЫ (UI-слой над chat_system.py)
        # ----------------------------------------------------

        if command == "чаты":
            _chats = chat_system.list_chats()
            if not _chats:
                print("\n📭 Чатов нет. Создай: «новый чат Название»")
                continue
            print()
            print("=" * 64)
            print("СПИСОК ЧАТОВ")
            print("=" * 64)
            for _i, _c in enumerate(_chats, 1):
                _marker = " ◀ активный" if _c.get("id") == _active_chat_id else ""
                print(f"  {_i:2d}. {_c.get('title', 'Новый чат')}{_marker}")
            print("=" * 64)
            print("Открыть: «чат N»  ·  Новый: «новый чат [Название]»")
            continue

        if command == "новый чат" or command.startswith("новый чат "):
            _sys_msg = next((m for m in messages if m.get("role") == "system"), None)
            if _sys_msg is None:
                print("\n⚠ Не найдено system-сообщение. Операция отменена.")
                continue
            _title = question[len("новый чат"):].strip() or None
            _new = chat_system.create_new_chat(title=_title, context_domain=_active_chat_domain)
            if not _new:
                print("\n⚠ Не удалось создать чат.")
                continue
            _active_chat = _new
            _active_chat_id = _new.get("id")
            _active_chat_title = _new.get("title") or "Новый чат"
            _active_chat_created_at = _new.get("created_at")
            _active_chat_domain = _new.get("context_domain", "general")
            messages.clear()
            messages.append(_sys_msg)
            print(f"\n📁 Создан новый чат: {_active_chat_title}")
            continue

        if command == "контекст" or command.startswith("контекст "):
            _requested_domain = (_inspection_command or question)[len("контекст"):].strip()
            if not _requested_domain:
                print("\nТекущий контекст: "
                      + project_context.domain_label(_active_chat_domain)
                      + f" ({_active_chat_domain})")
                print("Доступные домены:")
                for _domain in project_context.list_domains():
                    print(f"  {_domain['id']} — {_domain['label']}")
                print("Изменение: контекст <идентификатор или название>")
                continue
            _normalized_domain = project_context.normalize_domain(_requested_domain)
            if _normalized_domain is None:
                print("\n⚠ Неизвестный домен. Контекст не изменён.")
                continue
            if not chat_system.set_chat_context_domain(_active_chat_id, _normalized_domain):
                print("\n⚠ Не удалось сохранить контекст чата.")
                continue
            _active_chat_domain = _normalized_domain
            if isinstance(_active_chat, dict):
                _active_chat["context_domain"] = _normalized_domain
            print(f"\nКонтекст чата: {project_context.domain_label(_active_chat_domain)}")
            continue

        if command.startswith("чат название "):
            _new_title = question[len("чат название "):].strip()
            if not _new_title:
                print("\n⚠ Укажи новое название: «чат название Новое имя»")
                continue
            if not _active_chat_id:
                print("\n⚠ Нет активного чата.")
                continue
            if not chat_system.rename_chat(_active_chat_id, _new_title):
                print("\n⚠ Не удалось переименовать.")
                continue
            _active_chat_title = _new_title
            if _active_chat and isinstance(_active_chat, dict):
                _active_chat["title"] = _new_title
            print(f"\n📁 Активный чат переименован: {_active_chat_title}")
            continue

        if command.startswith("чат ") and len(question) > 4:
            _arg = question[4:].strip()
            _chats = chat_system.list_chats()
            if not _chats:
                print("\n📭 Чатов нет. Создай: «новый чат Название»")
                continue
            if not _arg.isdigit():
                print("\n⚠ Укажи номер чата: «чат N». Текущий список — «чаты»")
                continue
            _idx = int(_arg) - 1
            if _idx < 0 or _idx >= len(_chats):
                print(f"\n⚠ Номер вне диапазона 1..{len(_chats)}")
                continue
            _target_id = _chats[_idx].get("id")
            if not _target_id:
                print("\n⚠ Некорректная запись в index.")
                continue
            _loaded = chat_system.load_chat(_target_id)
            if not _loaded:
                print("\n⚠ Не удалось загрузить чат.")
                continue
            _sys_msg = next((m for m in messages if m.get("role") == "system"), None)
            if _sys_msg is None:
                print("\n⚠ Не найдено system-сообщение. Операция отменена.")
                continue
            if not chat_system.set_active_chat(_target_id):
                print("\n⚠ Не удалось переключить active chat.")
                continue
            _active_chat = _loaded
            _active_chat_id = _loaded.get("id")
            _active_chat_title = _loaded.get("title") or "Новый чат"
            _active_chat_created_at = _loaded.get("created_at")
            _active_chat_domain = _loaded.get("context_domain", "general")
            messages.clear()
            messages.append(_sys_msg)
            for _m in (_loaded.get("messages") or []):
                if _m.get("role") != "system":
                    messages.append(_m)
            _hist_count = len(messages) - 1
            print(f"\n📁 Открыт чат: {_active_chat_title}  ({_hist_count} сообщ.)")
            continue

        # ----------------------------------------------------
        # TASK MANAGER — постоянное состояние и восстановление задач
        # ----------------------------------------------------

        if command in {"задачи", "tasks"}:
            try:
                _tasks = task_manager.list_tasks(sort_by_priority=True)
                if not _tasks:
                    print("\n📭 Список задач пуст. Создай: задача создать <название>")
                else:
                    _labels = {"pending": "ожидает", "active": "активна",
                               "completed": "завершена", "interrupted": "прервана"}
                    print("\nЗАДАЧИ")
                    for _task in _tasks:
                        print(f"  {_task['id']} [{_labels[_task['status']]}] [{_task.get('priority', 'normal')}] {_task['title']}")
            except task_manager.TaskManagerError as _error:
                print(f"\n⚠️ Ошибка хранилища задач: {_error}")
            continue

        if command.startswith("задача создать "):
            _title = question[len("задача создать "):].strip()
            try:
                _created = task_manager.create_task(_title)
                print(f"\n✅ Создана задача {_created['id']}: {_created['title']}")
            except task_manager.TaskManagerError as _error:
                print(f"\n⚠️ Не удалось создать задачу: {_error}")
            continue

        if command.startswith("задача приоритет "):
            _parts = question[len("задача приоритет "):].strip().split(maxsplit=1)
            if len(_parts) != 2:
                print("\n⚠️ Формат: задача приоритет <ID> <low|normal|high|critical>")
            else:
                try:
                    _updated = task_manager.update_priority(_parts[0], _parts[1].lower())
                    print(f"\n✅ Приоритет задачи {_updated['id']}: {_updated.get('priority', 'normal')}")
                except task_manager.TaskManagerError as _error:
                    print(f"\n⚠️ Не удалось изменить приоритет: {_error}")
            continue

        if command.startswith("задача прогресс "):
            _rest = question[len("задача прогресс "):].strip()
            _task_id, _sep, _note = _rest.partition(" ")
            if not _sep or not _note.strip():
                print("\n⚠️ Формат: задача прогресс <ID> <описание последнего шага>")
            else:
                try:
                    _updated = task_manager.update_progress(_task_id, note=_note)
                    print(f"\n💾 Точка продолжения сохранена для {_updated['id']}")
                except task_manager.TaskManagerError as _error:
                    print(f"\n⚠️ Не удалось сохранить прогресс: {_error}")
            continue

        if command.startswith("задача шаг начать "):
            _rest = question[len("задача шаг начать "):].strip()
            _parts = _rest.split(maxsplit=1)
            if len(_parts) != 2:
                print("\n⚠️ Формат: задача шаг начать <ID задачи> <ID шага>")
            else:
                try:
                    _task = task_manager.get_task(_parts[0])
                    if _task.get("status") != "active":
                        raise task_manager.TaskManagerError("Сначала активируй задачу: задача продолжить <ID>")
                    if not isinstance(_task.get("plan"), dict):
                        raise task_manager.TaskManagerError("У задачи нет сохранённого плана")
                    planner.start_step(_task["plan"], _parts[1])
                    task_manager.update_progress(
                        _parts[0], note=f"В работе шаг {_parts[1]}", plan=_task["plan"]
                    )
                    print(f"\n▶️ Шаг {_parts[1]} отмечен как выполняемый")
                except (task_manager.TaskManagerError, planner.PlanValidationError) as _error:
                    print(f"\n⚠️ Не удалось начать шаг: {_error}")
            continue

        if command.startswith("задача шаг завершить "):
            _rest = question[len("задача шаг завершить "):].strip()
            _parts = _rest.split(maxsplit=2)
            if len(_parts) != 3:
                print('\n⚠️ Формат: задача шаг завершить <ID задачи> <ID шага> <JSON результатов критериев>')
            else:
                try:
                    _task = task_manager.get_task(_parts[0])
                    if _task.get("status") != "active":
                        raise task_manager.TaskManagerError("Сначала активируй задачу: задача продолжить <ID>")
                    if not isinstance(_task.get("plan"), dict):
                        raise task_manager.TaskManagerError("У задачи нет сохранённого плана")
                    _criterion_results = json.loads(_parts[2])
                    planner.complete_step(_task["plan"], _parts[1], _criterion_results)
                    task_manager.update_progress(
                        _parts[0], note=f"Завершён шаг {_parts[1]}", plan=_task["plan"]
                    )
                    print(f"\n✅ Шаг {_parts[1]} завершён; состояние плана сохранено")
                except (task_manager.TaskManagerError, planner.PlanValidationError, json.JSONDecodeError) as _error:
                    print(f"\n⚠️ Не удалось завершить шаг: {_error}")
            continue

        if command.startswith("задача продолжить ") or command.startswith("продолжить задачу "):
            _prefix = "задача продолжить " if command.startswith("задача продолжить ") else "продолжить задачу "
            _task_id = question[len(_prefix):].strip()
            try:
                _task = task_manager.start_task(_task_id)
                print(f"\n▶️ Продолжаю: {_task['title']} [{_task['status']}]")
                if _task.get("progress_note"):
                    print(f"Последняя точка: {_task['progress_note']}")
                if _task.get("checkpoint"):
                    print(f"Контрольная точка: {json.dumps(_task['checkpoint'], ensure_ascii=False)}")
                if _task.get("plan"):
                    print(planner.format_plan(_task["plan"]))
            except task_manager.TaskManagerError as _error:
                print(f"\n⚠️ Не удалось продолжить задачу: {_error}")
            continue

        if command.startswith("задача начать "):
            _task_id = question[len("задача начать "):].strip()
            try:
                _task = task_manager.start_task(_task_id)
                print(f"\n▶️ Задача активна: {_task['title']}")
            except task_manager.TaskManagerError as _error:
                print(f"\n⚠️ Не удалось начать задачу: {_error}")
            continue

        if command.startswith("задача прервать "):
            _task_id = question[len("задача прервать "):].strip()
            try:
                _task = task_manager.interrupt_task(_task_id)
                print(f"\n⏸ Задача прервана: {_task['title']}")
            except task_manager.TaskManagerError as _error:
                print(f"\n⚠️ Не удалось прервать задачу: {_error}")
            continue

        if command.startswith("задача завершить "):
            _task_id = question[len("задача завершить "):].strip()
            try:
                _task = task_manager.complete_task(_task_id)
                print(f"\n✅ Задача завершена: {_task['title']}")
            except task_manager.TaskManagerError as _error:
                print(f"\n⚠️ Не удалось завершить задачу: {_error}")
            continue

        if command.startswith("задача "):
            _task_id = (_inspection_command or question)[len("задача "):].strip()
            if not _task_id:
                print("\nКоманды: задачи | задача создать <название> | задача <ID> | задача продолжить <ID> | задача прогресс <ID> <текст> | задача прервать <ID> | задача завершить <ID>")
            else:
                try:
                    _task = task_manager.get_task(_task_id)
                    print(f"\nЗАДАЧА {_task['id']} — {_task['title']}")
                    print(f"Статус: {_task['status']} | Приоритет: {_task.get('priority', 'normal')} | Создана: {_task['created_at']}")
                    if _task.get("details"):
                        print(f"Описание: {_task['details']}")
                    if _task.get("progress_note"):
                        print(f"Последняя точка: {_task['progress_note']}")
                    if _task.get("checkpoint"):
                        print(f"Контрольная точка: {json.dumps(_task['checkpoint'], ensure_ascii=False)}")
                    if _task.get("plan"):
                        print(planner.format_plan(_task["plan"]))
                except task_manager.TaskManagerError as _error:
                    print(f"\n⚠️ {_error}")
            continue

        # ----------------------------------------------------
        # ПАМЯТЬ
        # ----------------------------------------------------

        if command in {"резервная копия зашифровать", "backup encrypt"}:
            handle_encrypted_backup_export_command()
            continue

        if command in {"резервная копия проверить", "backup verify"}:
            handle_encrypted_backup_verify_command()
            continue

        if command in {"резервная копия расшифровать", "backup decrypt"}:
            handle_encrypted_backup_decrypt_command()
            continue

        if command in {"резервная копия восстановить", "backup restore"}:
            handle_encrypted_backup_restore_command()
            continue

        if command.startswith("память карточка ") or command.startswith("память происхождение "):
            _prefix = "память карточка " if command.startswith("память карточка ") else "память происхождение "
            handle_memory_entry_inspection_command(question[len(_prefix):].strip())
            continue

        if command == "память":

            handle_show_memory_command()

            continue

        if command == "память показать":

            handle_show_all_memory_command()

            continue

        if command == "память статус":

            handle_memory_status_command()

            continue

        if command in {"память семантика", "память семантический предпросмотр"}:

            handle_semantic_memory_preview_command()

            continue

        if command.startswith("память найти "):

            handle_find_memory_command(question)

            continue

        # Explicit natural-language recall is served by local Memory Core.
        # This keeps persisted memory out of API/Gemini prompts while allowing
        # the user to retrieve a saved fact without knowing the CLI command.
        if handle_explicit_memory_recall_request(question):
            continue

        if command in {
            "память очистить",
            "память очистить подтвердить"
        }:

            handle_clear_memory_command(command)

            continue

        if (
            command.startswith("очисти из памяти ")
            or command.startswith("удали из памяти ")
            or command.startswith("забудь из памяти ")
            or command.startswith("забудь ")
            or command.startswith("удали ")
        ):
            handle_delete_memory_command(question, last_memory_entry_id)
            last_memory_entry_id = None
            continue

        # ----------------------------------------------------
        # СБРОС
        # ----------------------------------------------------

        if command in {
            "сброс",
            "reset"
        }:

            handle_reset_command(state)

            continue

        # ----------------------------------------------------
        # MULTI-STEP EXECUTION 1.4
        if command.startswith("исполнить задача "):
            _execution_task_id = question[len("исполнить задача "):].strip()
            if not _execution_task_id:
                print("\n⚠ Укажи ID: исполнить задача <ID>")
            else:
                run_brain_multistep_execution(task_id=_execution_task_id)
            continue

        if command == "исполнить" or command.startswith("исполнить "):
            _execution_goal = question[len("исполнить"):].strip()
            if not _execution_goal:
                print("\n⚠ Укажи цель: исполнить <описание задачи>")
            else:
                run_brain_multistep_execution(goal=_execution_goal)
            continue

        # PLANNER — явная команда построения плана (без исполнения)
        # ----------------------------------------------------

        _planner_goal = None
        if command == "план":
            print("\n⚠ Укажи цель: план <описание задачи>")
            continue
        if command.startswith("план "):
            _planner_goal = question[5:].strip()
            if not _planner_goal:
                print("\n⚠ Укажи цель: план <описание задачи>")
                continue

        # ----------------------------------------------------
        # ОПРЕДЕЛЯЕМ ЗАДАЧУ
        # ----------------------------------------------------

        _list_spec = local_segmented_list.parse_request(question) if not _planner_goal else None
        if (_list_spec is not None and ACTIVE_MODE == "conversation"
                and state.get("model_lock_layer") == "LOCAL"
                and state.get("model_lock_type") == "MANUAL"):
            _numbered_session = local_segmented_list.ListSession.create(
                _active_chat_id, state.get("model_lock"), question, _list_spec
            )
            run_local_numbered_list(_numbered_session, _active_chat_id, _active_chat_domain)
            continue

        task = detect_task(
            _planner_goal or question
        )

        # print()

        # print(
        #     f"Тип задачи: {task.upper()}"
        # )


        answered = False

        # ----------------------------------------------------
        # FALLBACK ПО МОДЕЛЯМ
        # ----------------------------------------------------

        # ----------------------------------------------------
        # MODEL CONTROLLER
        # ----------------------------------------------------

        route = controller_route(task)

        if not route:
            print()
            print("⚠ Модель не выбрана контроллером.")
            continue

        model_id = route.get("model")
        layer = route.get("layer")

        # Планирование отделено от обычного Tool Bridge: модель получает
        # только запрос на JSON-план и не получает инструменты исполнения.
        if _planner_goal:
            _plan_messages = [
                {"role": "system", "content": planner.PLAN_SYSTEM_PROMPT},
                {"role": "user", "content": f"Построй план для цели:\n{_planner_goal}"},
            ]
            _plan_ok, _plan_result = _controller_execute_with_moral_review(
                route, _plan_messages, tools=None
            )
            if not _plan_ok:
                print(
                    "\n⚠ Не удалось построить план: "
                    + str(_plan_result.get("error", "MODEL_REQUEST_FAILED"))
                )
                continue
            try:
                _plan = planner.parse_plan_response(
                    _plan_result.get("answer", ""), _planner_goal
                )
                try:
                    _saved_task = task_manager.create_task(
                        _planner_goal, details="План создан командой Brain", plan=_plan
                    )
                except task_manager.TaskManagerError as _save_error:
                    _saved_task = None
                    print(f"\n⚠️ План сформирован, но не сохранён: {_save_error}")
                print("\n" + planner.format_plan(_plan))
                if _saved_task:
                    print(f"\n💾 План сохранён как задача {_saved_task['id']}. Продолжение: задача продолжить {_saved_task['id']}")
            except planner.PlanValidationError as _plan_error:
                print(f"\n⚠ Модель вернула некорректный план: {_plan_error}")
            continue

        # print()
        # print(f"Модель: {model_id}")
        # print(f"Слой: {layer}")
        # print(f"Lock: {route.get('lock_type')}")

        # ----------------------------------------------------
        # КОНТЕКСТ ПАМЯТИ
        # ----------------------------------------------------

        # --- однозначный кандидат для ссылочных команд удаления ---
        last_memory_entry_id = None
        try:
            _q_words = _normalize_words(question)
            if _q_words:
                _entries = _load_raw().get("entries", [])
                _scored = []
                for _e in _entries:
                    _t = str(_e.get("text", ""))
                    if len(_t) > 300:
                        continue
                    _s = _score_entry(_e, _q_words, question)
                    if _s > 0:
                        _scored.append((_s, _e))
                if _scored:
                    _scored.sort(
                        key=lambda x: (
                            -x[0],
                            -x[1].get("importance", 5),
                            x[1].get("timestamp", ""),
                        )
                    )
                    _top = _scored[0][0]
                    _cands = [e for s, e in _scored if s == _top]
                    if len(_cands) == 1:
                        last_memory_entry_id = _cands[0].get("id")
        except Exception:
            last_memory_entry_id = None

        messages[:] = context_manager.refresh_turn_context(
            messages, _build_private_context_messages(
                layer, question, _active_chat_domain, _active_chat_id
            )
        )

        _current_user_turn = {
            "role": "user",
            "content": question
        }
        messages.append(_current_user_turn)

        # The bounded status request needs no history summarization.
        _status_pilot_turn = (_is_local_status_dialog(route, messages)
                              or _local_git_multistep_operations(route, messages) is not None)
        if not _status_pilot_turn:
            trim_history(messages, allow_summary=(layer == "LOCAL"))

        state["total_requests"] += 1

        # ----------------------------------------------------
        # CONTROLLER EXECUTE
        # ----------------------------------------------------

        with local_continuation.capture_turn() as _resume_capture:
            ok, result = execute_with_fallback(
                task,
                route,
                messages
            )
        if not ok and layer == "LOCAL" and not _status_pilot_turn:
            _pending_local_answer = local_continuation.bind_pending(
                _resume_capture, _active_chat_id, model_id, question, result
            )
        _resume_capture.clear()

        # ----------------------------------------------------
        # РЕЗУЛЬТАТ
        # ----------------------------------------------------

        if ok:
            answer = result["answer"]
            actual_model = result["model"]
            provider = result.get("provider", "unknown")
            elapsed = result["time"]

            state["active_model"] = actual_model
            state["active_provider"] = provider
            state["successful_requests"] += 1

            stats = get_model_stats(actual_model)
            stats["success"] += 1
            stats["total_time"] += elapsed

            save_stats_debounced()

            if model_id == PRIMARY_MODEL:
                state["last_glm_failure"] = 0

            log_decision(
                task=task,
                layer=layer,
                model_id=model_id,
                actual_model=actual_model,
                ok=True,
                elapsed=elapsed,
            )

            _model_short_names = {
                "nvidia/nemotron-3-super-120b-a12b:free": "Nemotron 3 Super",
                "nvidia/nemotron-3-super-120b-a12b": "Nemotron 3 Super",
                "qwen/qwen3-4b-instruct": "Qwen 3 4B",
                "qwen/qwen2.5-3b-instruct": "Qwen 2.5 3B",
                "/storage/emulated/0/модели/Qwen3-4B-Instruct-2507-Q4_K_M.gguf": "Qwen 3 4B",
                "/storage/emulated/0/модели/Qwen2.5-3B-Instruct.Q4_K_M.gguf": "Qwen 2.5 3B",
            }
            _model_display = _model_short_names.get(
                actual_model,
                actual_model.split("/")[-1].replace(":free", "")
            )

            if terminal_ui.diagnostics_enabled():
                print("─" * 64)
                print(f"✓ Готово · {elapsed:.2f} сек. · {_model_display}")
                print("─" * 64)
            else:
                print("\nBrain:")
            print()

            # P1.2: Verifier v2 — observe only, не влияет на поведение.
            try:
                _vr = verifier.verify_text_response(answer)
                _vr_ts = time.strftime("%Y-%m-%d %H:%M:%S")
                _vr_errors = _vr.get("errors") or "-"
                _vr_warnings = _vr.get("warnings") or "-"
                _vr_reasons = _vr.get("reasons") or "-"
                _vr_stats = _vr.get("stats") or {}
                _vr_line = (
                    f"{_vr_ts} | VERIFY_TEXT | "
                    f"category={_vr.get('category')} | "
                    f"ok={_vr.get('ok')} | "
                    f"length={_vr_stats.get('length', 0)} | "
                    f"lines={_vr_stats.get('lines', 0)} | "
                    f"words={_vr_stats.get('words', 0)} | "
                    f"errors={_vr_errors} | "
                    f"warnings={_vr_warnings} | "
                    f"reasons={_vr_reasons}\n"
                )
                with open(BRAIN_LOG_FILE, "a", encoding="utf-8") as _vf:
                    _vf.write(_vr_line)
            except Exception:
                pass  # observe-only: не роняем основной поток

            print(answer)

            # VOICE ROUND-TRIP: озвучка ответа, если вход был голосовым
            if voice_input:
                try:
                    _tts = tool_execute("tts_speak", {"text": answer[:512]})
                    if not _tts.get("ok"):
                        print(f"  ⚠ TTS не выполнен: {_tts.get('error')}")
                except Exception as _e:
                    print(f"  ⚠ TTS сбой: {_e}")

            # ------------------------------------------------
            # FACT EXTRACTION 2.0 — Ворота качества
            # ------------------------------------------------

            try:
                existing_memory_entries = load_entries_for_fact_extraction()
            except Exception as memory_error:
                print(
                    "\n⚠ Память недоступна или повреждена; "
                    f"извлечение фактов пропущено без изменения памяти: {memory_error}"
                )
                extraction_result = {"action": "IGNORE"}
            else:
                extraction_result = process_extraction_flow(
                    question, answer, existing_memory_entries
                )

            if extraction_result["action"] == "SAVE_PRIMARY":
                result = add_memory(
                    text=extraction_result["fact"]["text"],
                    category=extraction_result["fact"]["category"],
                    source=extraction_result["fact"]["source"],
                    confidence=extraction_result["fact"]["confidence"],
                )
                print(f"🧠 Память: {result}")
            elif extraction_result["action"] == "UPDATE_PRIMARY":
                result = update_memory_entry(extraction_result["target_entry_id"], extraction_result["fact"])
                print(f"🧠 Память: {result}")
            elif extraction_result["action"] in ("ENQUEUE", "ENQUEUE_UPDATE"):
                queued_fact = dict(extraction_result["fact"])
                if extraction_result["action"] == "ENQUEUE_UPDATE":
                    queued_fact["target_entry_id"] = extraction_result["target_entry_id"]
                    queued_fact["expected_old_text"] = extraction_result["expected_old_text"]
                if save_candidate(queued_fact):
                    print(f"💡 Факт добавлен в очередь подтверждения: «{queued_fact['text']}»")
                else:
                    print("⚠ Не удалось записать факт в очередь кандидатов; основная память не изменялась.")

            # ------------------------------------------------
            # ДОБАВЛЯЕМ ОТВЕТ В ИСТОРИЮ
            # ------------------------------------------------

            messages.append({
                "role": "assistant",
                "content": answer
            })

            # Гейт бэкенда: ответ уже показан, простой; только LOCAL-суммаризация
            trim_history(messages, allow_summary=(layer == "LOCAL"))

            # Patch 2.2: сохранить завершённый exchange в active chat.
            # Исключаем transient (memory, chat_recall), system prompt оставляем.
            if _active_chat_id:
                _persist_messages = [
                    _m for _m in messages
                    if not (_m.get("role") == "system"
                            and _m.get("name") in ("memory", "chat_recall", "skill_guidance",
                                           "privacy_boundary", "owner_moral_memory"))
                ]
                chat_system.save_chat({
                    "id": _active_chat_id,
                    "title": _active_chat_title,
                    "messages": _persist_messages,
                    "created_at": _active_chat_created_at,
                    "context_domain": _active_chat_domain,
                })

            answered = True

        else:
            if layer == "LOCAL":
                # Do not carry unanswered LOCAL requests into a later turn.
                # This changes in-memory dialogue only, not stored chat or memory.
                local_context_runtime.discard_failed_user_turn(messages, _current_user_turn)
            error = result.get(
                "error",
                "Неизвестная ошибка"
            )
            # Контракт model-результата (аудит №17): error_type через существующий классификатор
            _err_type = classify_error(error)
            result["error_type"] = _err_type

            log_decision(
                task=task,
                layer=layer,
                model_id=model_id,
                actual_model=None,
                ok=False,
                elapsed=0.0,
                error=error,
            )

            print()
            if _status_pilot_turn:
                print(_local_status_failure_message(result))
                continue  # Preserve the manual model lock; no fallback.
            if layer == "LOCAL" and error == "LOCAL_GENERATION_LIMIT_REACHED":
                print("⚠ Достигнут лимит генерации. Ответ неполный, в историю и память не сохранён.")
                if result.get("local_partial_answer"):
                    print(result["local_partial_answer"])
                if _pending_local_answer is not None:
                    print("Следующей командой можно один раз продолжить: " + local_continuation.COMMAND)
                continue
            if layer == "LOCAL" and error == "LOCAL_UNVERIFIED_TOOL_CLAIM":
                print("⚠ Ответ отклонён: модель заявила о неподтверждённой проверке или использовании инструментов. В этом режиме инструменты не вызывались.")
                continue
            if layer == "LOCAL" and state.get("model_lock_type") == "MANUAL":
                print(f"⚠ Локальный запрос не выполнен: {error}. Выбранная модель сохранена.")
                continue
            # P0.6: humanized user-facing errors, internal codes unchanged
            if _err_type == "RATE_LIMIT":
                print("⚠ Достигнут доступный лимит модели. Пробую другую модель...")
            elif _err_type == "TIMEOUT":
                print("⚠ Модель не ответила вовремя. Пробую другой вариант...")
            elif _err_type in ("NETWORK_ERROR", "SSL_ERROR"):
                print("⚠ Не удалось соединиться с моделью. Пробую другой вариант...")
            elif _err_type == "LOCAL_ERROR":
                print("⚠ Локальная модель недоступна. Пробую другой вариант...")
            elif _err_type == "MODEL_ERROR":
                print("⚠ Модель вернула пустой ответ. Пробую другую модель...")
            else:
                print("⚠ Модель временно недоступна. Пробую другую модель...")

            # Сбрасываем lock при ошибке, чтобы не зацикливаться на нерабочей модели
            failed_model = result.get("model") or model_id
            if state.get("model_lock") == failed_model:
                state["model_lock"] = None
                state["model_lock_type"] = None
                state["model_lock_layer"] = None

# ============================================================
# [17] LOCAL MODEL ROUTER — ЛОКАЛЬНАЯ МАРШРУТИЗАЦИЯ
# ============================================================

# LOCAL MODELS подключены: qwen3 (8085), granite (8088) — см. LOCAL_MODEL_SERVICES
# к MAIN LOOP. Наличие сервисов не влияет на текущий OpenRouter routing.

LOCAL_MODEL_SERVICES = {
    "qwen25_3b": {
        "url": "http://127.0.0.1:8088",
        "model": "/storage/emulated/0/модели/Qwen2.5-3B-Instruct.Q4_K_M.gguf",
        "task": "fast_text",
        "enabled": True,
    },
    "qwen3": {
        "url": "http://127.0.0.1:8085",
        "model": "/storage/emulated/0/модели/Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        "task": "general",
        "enabled": True,
    },
}


def voice_cmd():
    """Голосовой ввод: termux-speech-to-text -> текст (None при ошибке).
    Аудит #11 VOICE: STT выполняется ДО модели; текст идёт в обычный pipeline."""
    print("🎤 Слушаю... (скажи фразу, пауза = конец)")
    try:
        proc = subprocess.run(
            ["termux-speech-to-text"],
            capture_output=True, text=True, timeout=60,
        )
    except FileNotFoundError:
        print("⚠ termux-speech-to-text не найден (пакет termux-api).")
        return None
    except subprocess.TimeoutExpired:
        print("⏱ Таймаут: речь не распознана за 60 с.")
        return None
    except Exception as e:
        print(f"⚠ Ошибка STT: {e}")
        return None
    if proc.returncode != 0:
        print(f"⚠ STT завершился с кодом {proc.returncode}.")
        return None
    text = (proc.stdout or "").strip()
    if not text:
        print("⚠ Пустой результат распознавания.")
        return None
    return text


def brief_cmd():
    """Брифинг: дата + свежие записи памяти. Детерминированный, без модели, read-only."""
    from datetime import datetime as _dt
    print("\n" + "=" * 64)
    print(f"БРИФИНГ — {_dt.now().strftime('%d.%m.%Y %H:%M')}")
    print("=" * 64)
    try:
        entries = _load_raw().get("entries", [])
    except Exception as e:
        print(f"  ⚠ Память недоступна: {e}")
        return
    print(f"  Записей в памяти: {len(entries)}")
    if not entries:
        print("  Память пуста.")
        return
    recent = sorted(entries, key=lambda e: str(e.get("timestamp", "")), reverse=True)[:7]
    print("\nСвежие записи:")
    for e in recent:
        text = " ".join(str(e.get("text", "")).split())
        print(f"  • [{e.get('category', '?')}|imp {e.get('importance', '?')}] {text[:110]}")
    print()

def _read_hidden_passphrase(prompt):
    """Read a password only from a verified controlling TTY; fail closed."""
    import getpass
    import termios
    import warnings

    tty_fd = os.open("/dev/tty", os.O_RDWR | getattr(os, "O_NOCTTY", 0))
    try:
        termios.tcgetattr(tty_fd)
    finally:
        os.close(tty_fd)
    with warnings.catch_warnings():
        # Never allow getpass to fall back to an echoing stdin prompt.
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)


def handle_encrypted_backup_export_command():
    """Create an authenticated encrypted export; never overwrite or upload it."""
    from memory.encrypted_backup import (
        EncryptedBackupError,
        create_encrypted_backup,
    )

    print("\nЗашифрованная резервная копия памяти, задач и состояния модулей.")
    destination = input("Путь для файла .pabenc (выбери место для последующего переноса): ").strip()
    if not destination:
        print("Экспорт отменён: путь не указан.")
        return {"ok": False, "error": "DESTINATION_REQUIRED"}
    try:
        passphrase = _read_hidden_passphrase("Парольная фраза (минимум 12 символов): ")
        confirmation = _read_hidden_passphrase("Повтори парольную фразу: ")
    except Exception:
        print("Экспорт отменён: безопасный ввод парольной фразы недоступен.")
        return {"ok": False, "error": "SECURE_INPUT_UNAVAILABLE"}
    if passphrase != confirmation:
        print("Экспорт отменён: парольные фразы не совпадают.")
        return {"ok": False, "error": "PASSPHRASE_MISMATCH"}
    try:
        result = create_encrypted_backup(
            MEMORY_FILE,
            str(task_manager.DEFAULT_STORE),
            destination,
            passphrase,
            module_state_file=module_manager.STATE_PATH,
        )
    except EncryptedBackupError as error:
        print("Экспорт не выполнен: " + str(error))
        return {"ok": False, "error": str(error)}
    finally:
        passphrase = None
        confirmation = None
    print("\n✅ Зашифрованный экспорт создан.")
    print("Файл: " + result["encrypted_file"])
    print("Включено: " + ", ".join(result["included"]))
    print("Парольная фраза не сохранялась. Не теряй её: восстановить её из файла невозможно.")
    print("Для независимой копии перенеси этот файл на другое устройство или внешний носитель.")
    return result


def handle_encrypted_backup_verify_command():
    """Authenticate and validate an encrypted backup without writing files."""
    from memory.encrypted_backup import EncryptedBackupError, inspect_encrypted_backup

    source = input("Путь к файлу .pabenc: ").strip()
    if not source:
        return {"ok": False, "error": "SOURCE_REQUIRED"}
    try:
        passphrase = _read_hidden_passphrase("Парольная фраза: ")
        result = inspect_encrypted_backup(source, passphrase)
    except EncryptedBackupError as error:
        print("Проверка не пройдена: " + str(error))
        return {"ok": False, "error": str(error)}
    except Exception:
        print("Проверка отменена: безопасный ввод пароля недоступен.")
        return {"ok": False, "error": "SECURE_INPUT_UNAVAILABLE"}
    finally:
        passphrase = None
    print("\n✅ Резервная копия аутентифицирована и проверена.")
    print("Создана: " + str(result.get("created_at") or "не указано"))
    print("Содержимое: " + ", ".join(result.get("files", [])))
    print("Данные не записывались и не изменялись.")
    return result


def handle_encrypted_backup_decrypt_command():
    """Decrypt an authenticated backup into a new staging directory only."""
    from memory.encrypted_backup import EncryptedBackupError, decrypt_backup_to_directory

    source = input("Путь к файлу .pabenc: ").strip()
    staging = input("Новый каталог для расшифрованной staging-копии: ").strip()
    if not source or not staging:
        return {"ok": False, "error": "SOURCE_AND_STAGING_REQUIRED"}
    try:
        passphrase = _read_hidden_passphrase("Парольная фраза: ")
        confirmation = _read_hidden_passphrase("Повтори парольную фразу: ")
    except Exception:
        print("Расшифровка отменена: безопасный ввод пароля недоступен.")
        return {"ok": False, "error": "SECURE_INPUT_UNAVAILABLE"}
    if passphrase != confirmation:
        passphrase = None
        confirmation = None
        print("Расшифровка отменена: парольные фразы не совпадают.")
        return {"ok": False, "error": "PASSPHRASE_MISMATCH"}
    try:
        result = decrypt_backup_to_directory(source, staging, passphrase)
    except EncryptedBackupError as error:
        print("Расшифровка не выполнена: " + str(error))
        return {"ok": False, "error": str(error)}
    except Exception:
        print("Расшифровка не выполнена: внутренняя ошибка.")
        return {"ok": False, "error": "BACKUP_STAGING_FAILED"}
    finally:
        passphrase = None
        confirmation = None
    print("\n✅ Файлы расшифрованы в staging-каталог.")
    print("Каталог: " + result["staging_directory"])
    print("Файлы: " + ", ".join(result["restored_files"]))
    print("Рабочие хранилища Brain не изменялись.")
    print("Проверь содержимое и только затем планируй отдельное восстановление.")
    return result


def handle_encrypted_backup_restore_command():
    """Restore live stores only after an explicit typed confirmation."""
    from memory.transactional_restore import (
        TransactionalRestoreError,
        restore_encrypted_backup_transactionally,
    )

    source = input("Путь к файлу .pabenc: ").strip()
    if not source:
        return {"ok": False, "error": "SOURCE_REQUIRED"}
    confirmation = input('Для подтверждения восстановления введи ВОССТАНОВИТЬ: ').strip()
    if confirmation != "ВОССТАНОВИТЬ":
        print("Восстановление отменено. Рабочие хранилища не изменялись.")
        return {"ok": False, "error": "RESTORE_NOT_CONFIRMED"}

    try:
        passphrase = _read_hidden_passphrase("Парольная фраза резервной копии: ")
        repeated = _read_hidden_passphrase("Повтори парольную фразу: ")
    except Exception:
        print("Восстановление отменено: безопасный ввод пароля недоступен.")
        return {"ok": False, "error": "SECURE_INPUT_UNAVAILABLE"}
    if passphrase != repeated:
        passphrase = None
        repeated = None
        print("Восстановление отменено: парольные фразы не совпадают.")
        return {"ok": False, "error": "PASSPHRASE_MISMATCH"}

    try:
        result = restore_encrypted_backup_transactionally(
            source,
            passphrase,
            MEMORY_FILE,
            str(task_manager.DEFAULT_STORE),
            module_manager.STATE_PATH,
            confirmed=True,
        )
    except TransactionalRestoreError as error:
        print("Восстановление не выполнено: " + str(error))
        return {"ok": False, "error": str(error)}
    except Exception:
        print("Восстановление не выполнено: внутренняя ошибка.")
        return {"ok": False, "error": "TRANSACTIONAL_RESTORE_FAILED"}
    finally:
        passphrase = None
        repeated = None

    try:
        load_memory()
        module_manager.load_state(force=True)
        task_manager.recover_active_tasks()
    except Exception:
        print("⚠️ Данные восстановлены, но обновление состояния процесса требует перезапуска Brain.")
        return result

    print("\n✅ Восстановление завершено.")
    print("Восстановлены хранилища: " + ", ".join(result["restored_files"]))
    print("Проверки целостности и откат транзакции пройдены.")
    return result



def selfcheck_cmd():
    """Read-only самодиагностика: память, реестр, локальные модели, лог, диск."""
    import shutil

    print("\n" + "=" * 64)
    print("SELFCHECK — самодиагностика окружения")
    print("=" * 64)

    results = {}

    # 1. ПАМЯТЬ
    try:
        m = status_memory()
        cats = m.get("categories", {})
        print(f"  ✅ Память: version={m.get('version')}, записей={m.get('total')}, категорий={len(cats)}")
        results["memory"] = True
    except Exception as e:
        print(f"  ❌ Память: ошибка загрузки: {e}")
        results["memory"] = False

    # 2. РЕЕСТР (структурная целостность; 19/15/4 — информативно)
    try:
        total = len(REGISTRY.all_tools())
        model_view = len(REGISTRY.get_tools_for_model())
        hidden = total - model_view
        if total > 0 and hidden >= 0:
            print(f"  ✅ Реестр: total={total}, model={model_view}, hidden={hidden}")
            results["registry"] = True
        else:
            print(f"  ❌ Реестр: несогласованные счётчики: total={total}, model={model_view}")
            results["registry"] = False
    except Exception as e:
        print(f"  ❌ Реестр: ошибка: {e}")
        results["registry"] = False

    # 3. ЛОКАЛЬНЫЕ МОДЕЛИ (INFO: сервер опционален, не влияет на итог)
    try:
        for name, svc in get_local_model_services().items():
            if not svc.get("enabled"):
                print(f"  ⚪ {name}: отключён ({svc['url']})")
                continue
            alive = check_local_health(svc, timeout=2)
            mark = "✅" if alive else "⚪"
            state = "отвечает" if alive else "не отвечает (сервер опционален)"
            print(f"  {mark} {name}: {svc['url']} — {state}")
    except Exception as e:
        print(f"  ⚠️ Локальные модели: ошибка проверки: {e}")

    # 4. ЛОГ
    try:
        if os.access(BRAIN_LOG_FILE, os.W_OK):
            print(f"  ✅ Лог: {BRAIN_LOG_FILE} доступен на запись")
            results["log"] = True
        else:
            print(f"  ❌ Лог: {BRAIN_LOG_FILE} недоступен на запись")
            results["log"] = False
    except Exception as e:
        print(f"  ❌ Лог: ошибка: {e}")
        results["log"] = False

    # 5. ДИСК
    MIN_FREE = 500 * 1024 * 1024
    disk_warn = False
    for label, path in (("HOME", os.path.expanduser("~")), ("storage", "/storage/emulated/0")):
        try:
            u = shutil.disk_usage(path)
            free_mb = u.free // (1024 * 1024)
            if u.free >= MIN_FREE:
                print(f"  ✅ Диск {label}: свободно {free_mb} МБ")
            else:
                print(f"  ⚠️ Диск {label}: свободно только {free_mb} МБ (< порога {MIN_FREE // (1024*1024)} МБ)")
                disk_warn = True
        except Exception as e:
            print(f"  ⚠️ Диск {label}: недоступен: {e}")

    # 6. ЦЕЛОСТНОСТЬ ХРАНИЛИЩ И РЕЗЕРВНЫХ КОПИЙ (только чтение)
    try:
        integrity = integrity_audit.collect_runtime_integrity_report()
        results["integrity"] = integrity.get("ok") is True
        print(
            "  "
            + ("✅" if integrity.get("status") == "OK" else "⚠️" if integrity.get("status") == "WARNING" else "❌")
            + " Целостность: "
            + str(integrity.get("status", "UNKNOWN"))
            + f" | файлов={len(integrity.get('files', []))}"
            + f" | проверено backup={integrity.get('backups', {}).get('verified_count', 0)}"
            + f" | повреждено backup={integrity.get('backups', {}).get('invalid_count', 0)}"
        )
        for issue in integrity.get("failures", []):
            print(f"     ❌ {issue.get('label')}: {issue.get('status')}")
        for warning in integrity.get("warnings", []):
            print(f"     ⚠️ {warning}")
    except Exception as e:
        print("  ❌ Целостность: ошибка проверки (" + type(e).__name__ + ")")
        results["integrity"] = False

    print("-" * 64)
    if not all(results.values()):
        print("⚠️ SELFCHECK: ЕСТЬ ПРОБЛЕМЫ (см. ❌ выше)")
    elif disk_warn:
        print("⚠️ SELFCHECK: OK с замечаниями (мало места на диске)")
    else:
        print("🎉 SELFCHECK: OK")
    print("=" * 64)


def get_local_model_services():
    """Возвращает конфигурацию локальных моделей без их запуска."""
    return LOCAL_MODEL_SERVICES


def get_local_model_for_task(task):
    """Возвращает локальную модель для задачи. Проверяет здоровье, если нет — fallback."""
    task_lower = task.lower() if isinstance(task, str) else task
    for service in LOCAL_MODEL_SERVICES.values():
        if service["task"].lower() == task_lower and service["enabled"]:
            if check_local_health(service):
                return service
    # Fallback на granite если целевая модель недоступна или не отвечает
    fallback_name = globals().get("LOCAL_MODEL_FALLBACK")
    if fallback_name and fallback_name in LOCAL_MODEL_SERVICES:
        fb = LOCAL_MODEL_SERVICES[fallback_name]
        if fb.get("enabled") and check_local_health(fb):
            return fb
    return None


def check_local_health(service, timeout=2):
    """Быстрая проверка доступности локального сервера перед основным запросом."""
    try:
        response = requests.get(
            service["url"] + "/health",
            timeout=timeout,
        )
        return response.status_code == 200
    except requests.RequestException:
        try:
            response = requests.get(
                service["url"] + "/v1/models",
                timeout=timeout,
            )
            return response.status_code == 200
        except requests.RequestException:
            return False


def _reset_slot(url, timeout=2):
    """Сбрасывает KV-cache слота при смене модели/контекста."""
    try:
        # Получаем список слотов
        r = requests.get(url + "/slots", timeout=timeout)
        if r.status_code == 200:
            slots = r.json()
            for slot in (slots if isinstance(slots, list) else []):
                sid = slot.get("id")
                if sid is not None:
                    requests.post(
                        url + "/slots/" + str(sid),
                        json={"action": "erase"},
                        timeout=timeout,
                    )
    except Exception:
        pass


def _git_pilot_schema(operation):
    return [{"type": "function", "function": {
        "name": "git_inspect", "description": f"Read repository {operation} only",
        "parameters": {"type": "object", "properties": {
            "operation": {"type": "string", "enum": [operation]}},
            "required": ["operation"], "additionalProperties": False}}}]


def _is_status_pilot_schema(tools):
    # Historical helper name; recognizes only the explicitly supported schemas.
    return any(tools == _git_pilot_schema(op) for op in ("status", "log", "diff", "show"))


def _local_pilot_context_metrics(service, messages, tools):
    """Local tokenizer only; report sizes, never prompt text."""
    blocks = []
    for index, message in enumerate(messages):
        content = str(message.get("content", ""))
        blocks.append((f"message_{index}", content))
    blocks.append(("tool_schema", json.dumps(tools, ensure_ascii=False)))
    for label, content in blocks:
        tokens = None
        try:
            response = requests.post(service["url"] + "/tokenize",
                                     json={"content": content}, timeout=3)
            if response.status_code == 200:
                values = response.json().get("tokens")
                if isinstance(values, list):
                    tokens = len(values)
        except (requests.RequestException, ValueError, AttributeError):
            pass
        terminal_ui.diagnostic(f"  [LOCAL_CONTEXT] {label}: chars={len(content)}, tokens={tokens}")


def ask_local_model(service, messages, tools=None):
    """Запрос к локальной OpenAI-compatible llama-server."""
    url = service["url"] + "/v1/chat/completions"

    payload = {
        "model": service["model"],
        "messages": messages,
        "stream": False,
    }

    if tools:
        payload["tools"] = tools

    # Use the actual server template and tokenizer, never send private data
    # anywhere other than the managed loopback endpoint. The char guard is
    # retained when this server build cannot provide a valid measurement.
    budget = service.get("_local_context_budget")
    preflight = None
    continuation = bool(budget and budget.get("continuation") is True)
    segmented = bool(budget and budget.get("segmented") is True)
    if (continuation or segmented) and (tools or not any(
            local_context_runtime.managed_service(service, config)
            for config in LOCAL_SERVER_CONFIGS.values())):
        return False, {"error": "LOCAL_CONTINUATION_ROUTE_BLOCKED", "time": 0.0,
                       "http_attempts": 0}
    outline = bool(budget and budget.get("outline") is True)
    review = bool(budget and budget.get("review") is True)
    if review and (outline or not segmented or not local_list_grammar.valid_review_spec(budget.get("segment_spec"))):
        return False, {"error": "INVALID_LOCAL_REVIEW_SPEC", "http_attempts": 0}
    if outline and not segmented:
        return False, {"error": "INVALID_LOCAL_OUTLINE_SPEC", "http_attempts": 0}
    if segmented:
        spec = budget.get("segment_spec")
        if outline and not local_list_grammar.valid_outline_spec(spec):
            return False, {"error": "INVALID_LOCAL_OUTLINE_SPEC", "http_attempts": 0}
        if not local_list_grammar.valid_spec(spec):
            return False, {"error": "INVALID_SEGMENT_GRAMMAR_SPEC", "http_attempts": 0}
        payload["grammar"] = (local_list_grammar.build_review(spec) if review else
                              local_list_grammar.build_outline(spec) if outline else local_list_grammar.build(spec))
        if review:
            payload["temperature"] = 0
    if budget and not tools:
        preflight = local_context_runtime.check_budget(service, messages, budget)
        terminal_ui.diagnostic(local_context_runtime.format_preflight(preflight))
        if not preflight["fits"]:
            return False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED",
                           "time": 0.0, "http_attempts": 0,
                           "local_context": preflight}
        payload["cache_prompt"] = True

    generation = local_generation_policy.choose_policy(
        messages, preflight, budget["window"], tools=tools, continuation=continuation, segmented=segmented
    ) if budget else None
    if (continuation or segmented) and generation is None:
        return False, {"error": "LOCAL_SEGMENT_BUDGET_UNAVAILABLE" if segmented else "LOCAL_CONTINUATION_BUDGET_UNAVAILABLE", "time": 0.0,
                       "http_attempts": 0, "local_context": preflight}
    hint = local_generation_policy.steering_hint(generation)
    if hint is not None:
        guided = local_context_runtime.stable_prefix(messages)
        first_dialogue = next((i for i, item in enumerate(guided)
                               if item.get("role") != "system"), len(guided))
        guided.insert(first_dialogue, hint)
        guided_preflight = local_context_runtime.check_budget(service, guided, budget)
        guided_generation = local_generation_policy.choose_policy(
            guided, guided_preflight, budget["window"], tools=tools, continuation=continuation
        )
        # Measure the exact guided template; never push an otherwise valid
        # request over the prompt cap or silently use an unmeasured hint.
        if guided_generation is not None and guided_generation["fits"]:
            messages, preflight, generation = guided, guided_preflight, guided_generation
            payload["messages"] = messages
            terminal_ui.diagnostic(local_context_runtime.format_preflight(preflight))
            terminal_ui.diagnostic("  [LOCAL_GUIDANCE] applied=True")
        else:
            terminal_ui.diagnostic("  [LOCAL_GUIDANCE] applied=False")
    read_timeout = LOCAL_MODEL_RESPONSE_TIMEOUT
    if generation is not None:
        if (outline or review) and generation["fits"]:
            generation = {**generation, "max_tokens": min(24 if review else 384, generation["max_tokens"])}
        terminal_ui.diagnostic(local_generation_policy.format_policy(generation))
        if not generation["fits"]:
            return False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "time": 0.0,
                           "http_attempts": 0, "local_generation": generation}
        payload["max_tokens"] = generation["max_tokens"]
        read_timeout = generation["read_timeout_s"]

    if segmented:
        if budget.get("probe_grammar", True):
            supported = local_list_grammar.probe(service)
            terminal_ui.diagnostic(f"  [LOCAL_GRAMMAR] probe_pass={supported}")
            if not supported:
                return False, {"error": "LOCAL_GRAMMAR_UNAVAILABLE", "http_attempts": 0}
        terminal_ui.diagnostic(f"  [LOCAL_GRAMMAR] requested=True range={spec[0]}-{spec[1]} minimum_words={spec[2]} outline={outline} review={review}")

    started = time.time()

    response = None
    last_error = None



    pilot = _is_status_pilot_schema(tools)
    if pilot:
        _local_pilot_context_metrics(service, messages, tools)
    for attempt in range(1 if pilot or generation is not None else 2):
        try:


            headers = {"Content-Type": "application/json", "Accept": "application/json"}
            if continuation or segmented:
                with requests.Session() as session:
                    session.trust_env = False
                    response = session.post(url, headers=headers, json=payload,
                                            timeout=read_timeout, allow_redirects=False)
            else:
                response = requests.post(url, headers=headers, json=payload, timeout=read_timeout)
            break
        except requests.Timeout:
            last_error = "LOCAL_TIMEOUT"
            break  # Do not resend an identical slow prompt.
        except requests.RequestException as error:
            last_error = str(error)

    if response is None:
        return False, {
            "error": last_error,
            "time": time.time() - started,
            "http_attempts": attempt + 1,
            **({"local_context": preflight} if preflight is not None else {}),
            **({"local_generation": generation} if generation is not None else {}),
        }

    elapsed = time.time() - started

    if response.status_code != 200:
        return False, {
            "error": ("LOCAL_GRAMMAR_REQUEST_REJECTED" if segmented and response.status_code in (400, 422)
                      else f"LOCAL_HTTP_{response.status_code}"),
            "time": elapsed, "http_attempts": attempt + 1,
        }

    try:
        data = response.json()
    except Exception:
        return False, {
            "error": "LOCAL_INVALID_JSON",
            "time": elapsed,
        }

    choices = data.get("choices", [])

    if not choices:
        return False, {
            "error": "LOCAL_EMPTY_CHOICES",
            "time": elapsed,
        }

    message = choices[0].get("message", {})
    answer = message.get("content", "")
    tool_calls = message.get("tool_calls", None)

    if review and (tool_calls or choices[0].get("finish_reason") != "stop"
                   or not isinstance(answer, str) or answer not in local_list_grammar.REVIEW_LABELS):
        return False, {"error": "LOCAL_REVIEW_INVALID", "http_attempts": attempt + 1}

    if generation is not None and choices[0].get("finish_reason") == "length":
        # Do not treat an incomplete answer/plan as success or persist it as a fact.
        performance = local_context_runtime.performance_metrics(data)
        numeric_metrics = local_context_runtime.format_performance(performance)
        terminal_ui.diagnostic(numeric_metrics)
        terminal_ui.diagnostic(f"  [LOCAL_LIMIT] elapsed_s={elapsed:.2f}")
        # Persist only allowlisted numeric diagnostics, not prompt or partial text.
        try:
            with open(BRAIN_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | LOCAL_LIMIT | "
                        f"elapsed_s={elapsed:.2f} {numeric_metrics.strip()}\n")
        except OSError:
            pass
        return False, {"error": "LOCAL_GENERATION_LIMIT_REACHED", "time": elapsed,
                       "local_generation": generation, "http_attempts": attempt + 1,
                       "local_context": preflight, "local_performance": performance,
                       "local_partial_answer": answer if isinstance(answer, str) else ""}

    if not answer and not tool_calls:
        return False, {
            "error": "LOCAL_EMPTY_RESPONSE",
            "time": elapsed,
        }

    actual_model = data.get(
        "model",
        service["model"],
    )

    usage = data.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    token_metrics = {
        key: usage[key] for key in ("prompt_tokens", "completion_tokens")
        if type(usage.get(key)) is int and usage[key] >= 0
    }

    performance = local_context_runtime.performance_metrics(data)
    if preflight is not None:
        terminal_ui.diagnostic(local_context_runtime.format_performance(performance))

    return True, {
        "answer": answer,
        "model": actual_model,
        "provider": "local",
        "time": elapsed,
        "tool_calls": tool_calls,
        "token_metrics": token_metrics,
        **({"local_context": preflight, "local_performance": performance}
           if preflight is not None else {}),
        "http_attempts": attempt + 1,
        **({"local_generation": generation} if generation is not None else {}),
    }





def _openrouter_provider_call(model_id, messages, tools=None, service=None):
    with terminal_ui.waiting(live_input=bool(tools)):
        return ask_model(model_id, messages, tools=tools)


def _gemini_provider_call(model_id, messages, tools=None, service=None):
    with terminal_ui.waiting(live_input=bool(tools)):
        return ask_gemini_model(model_id, messages, tools=tools)


def _local_provider_call(model_id, messages, tools=None, service=None):
    budget = (service or {}).get("_local_context_budget") or {}
    label = "Готовлю ответ"
    if budget.get("outline"):
        label = "Составляю план"
    elif budget.get("review"):
        label = "Проверяю результат"
    elif budget.get("segmented"):
        spec = budget.get("segment_spec")
        if isinstance(spec, (tuple, list)) and len(spec) == 3:
            label = f"Готовлю пункты {spec[0]}–{spec[1]}"
    with terminal_ui.waiting(label, live_input=bool(tools or budget.get("segmented"))):
        return ask_local_model(service, messages, tools=tools)


PROVIDER_REGISTRY = ProviderRegistry()
PROVIDER_REGISTRY.register(
    "API",
    CallableProviderAdapter(
        "openrouter",
        ProviderCapabilities(
            supports_tools=True,
            supports_streaming=False,
            supports_images=False,
            is_local=False,
        ),
        _openrouter_provider_call,
    ),
)
PROVIDER_REGISTRY.register(
    "GEMINI",
    CallableProviderAdapter(
        "gemini",
        ProviderCapabilities(
            supports_tools=True,
            supports_streaming=False,
            supports_images=False,
            is_local=False,
        ),
        _gemini_provider_call,
    ),
)
PROVIDER_REGISTRY.register(
    "LOCAL",
    CallableProviderAdapter(
        "llama_cpp",
        ProviderCapabilities(
            supports_tools=True,
            supports_streaming=False,
            supports_images=False,
            is_local=True,
        ),
        _local_provider_call,
    ),
)

# ============================================================
# [18] MODEL CONTROLLER — ЕДИНАЯ ТОЧКА ВЫБОРА МОДЕЛИ
# ============================================================

LOCAL_MODEL_ALIASES = {
    "granite": "qwen25_3b",
    "fast_local": "qwen25_3b",
    "fast": "qwen25_3b",
    "fast_text": "qwen25_3b",
    "qwen3": "qwen3",
    "general": "qwen3",
    "fallback": "qwen3",
}

# Автокоррекция частых опечаток (маленькая клавиатура телефона)
LOCAL_MODEL_AUTOCORRECT = {
    "granit": "qwen25_3b",
    "grante": "qwen25_3b",
    "qwen": "qwen3",
    "qwen3": "qwen3",
    "fast": "qwen25_3b",
    "local": "qwen25_3b",
}

def autocorrect_local_model(name: str) -> tuple[str, bool]:
    """Возвращает (исправленное_имя, было_исправление)."""
    lower = name.strip().lower()
    # Точное совпадение в словаре
    if lower in LOCAL_MODEL_AUTOCORRECT:
        corrected = LOCAL_MODEL_AUTOCORRECT[lower]
        if corrected != lower:
            return corrected, True
        # Имя уже корректное — не исправляем
        return lower, False
    # Префиксное совпадение ТОЛЬКО если ввод короче 4 символов (защита от ложных срабатываний)
    if len(lower) < 4:
        for key, val in LOCAL_MODEL_AUTOCORRECT.items():
            if key.startswith(lower) and val != lower:
                return val, True
    return name, False



LOCAL_MODEL_ROLES = {
    "qwen25_3b": "FAST_TEXT",
    "qwen3": "GENERAL",
}

# Fallback: если основная модель задачи недоступна, пробуем granite
LOCAL_MODEL_FALLBACK = "qwen25_3b"


def controller_status():
    return {
        "mode": state.get("controller_mode", "AUTO"),
        "model": state.get("model_lock"),
        "lock_type": state.get("model_lock_type"),
        "layer": state.get("model_lock_layer"),
    }


def controller_unlock():
    state["model_lock"] = None
    state["model_lock_type"] = None
    state["model_lock_layer"] = None
    state["controller_mode"] = "AUTO"


def controller_lock_manual(model_id, layer):
    state["controller_mode"] = "MANUAL"
    state["model_lock"] = model_id
    state["model_lock_type"] = "MANUAL"
    state["model_lock_layer"] = layer

    return {
        "model": model_id,
        "layer": layer,
        "lock_type": "MANUAL",
    }


def controller_lock_auto(model_id, layer):
    state["controller_mode"] = "AUTO"
    state["model_lock"] = model_id
    state["model_lock_type"] = "AUTO"
    state["model_lock_layer"] = layer

    return {
        "model": model_id,
        "layer": layer,
        "lock_type": "AUTO",
    }


def controller_find_local(alias):
    key = str(alias).strip().lower()
    service_name = LOCAL_MODEL_ALIASES.get(key)

    if not service_name:
        return None

    service = LOCAL_MODEL_SERVICES.get(service_name)

    if not service or not service.get("enabled"):
        return None

    return service_name, service


def controller_route(task):
    if offline_mode.is_enabled():
        model = state.get("model_lock")
        if state.get("model_lock_layer") == "LOCAL" and model in LOCAL_MODEL_SERVICES:
            return {"model": model, "layer": "LOCAL", "lock_type": state.get("model_lock_type"), "locked": True}
        return None
    locked_model = state.get("model_lock")
    locked_layer = state.get("model_lock_layer")

    if locked_model:
        lock_type = state.get("model_lock_type")

        # MANUAL lock is an explicit user choice and remains authoritative.
        # AUTO lock must yield when its model enters a cooldown; otherwise the
        # sticky lock bypasses rank_models() and keeps routing to an unavailable model.
        if lock_type == "AUTO":
            locked_stats = state.get("model_stats", {}).get(locked_model, {})
            now = time.time()
            cooldown_until = max(
                locked_stats.get("cooldown_until", 0) or 0,
                locked_stats.get("empty_cooldown_until", 0) or 0,
            )
            if cooldown_until > now:
                state["model_lock"] = None
                state["model_lock_type"] = None
                state["model_lock_layer"] = None
                locked_model = None

        if locked_model:
            return {
                "model": locked_model,
                "layer": locked_layer,
                "lock_type": lock_type,
                "locked": True,
            }

    if controller_is_local_enabled():
        local_service = get_local_model_for_task(task)

        if local_service:
            local_name = None

            for name, service in LOCAL_MODEL_SERVICES.items():
                if service is local_service:
                    local_name = name
                    break

            if local_name:
                return controller_lock_auto(
                    local_name,
                    "LOCAL",
                )

    candidates = rank_models(task)

    if not candidates:
        return None

    model_id = candidates[0].get("id")

    if not model_id:
        return None

    # Определяем слой: Gemini или обычный API
    route_layer = "API"
    if model_id in GEMINI_MODELS:
        route_layer = "GEMINI"

    return controller_lock_auto(
        model_id,
        route_layer,
    )




def _owner_authority_review_response(route, messages, model_result, tools=None):
    """Reconsider unsupported model refusals once without changing route or gates."""
    if not isinstance(model_result, dict):
        return model_result, None, None

    answer = str(model_result.get("answer") or "")
    decision = owner_authority_controller.classify_model_response(answer, model_result)
    if decision.outcome == owner_authority_controller.Outcome.PROVIDER_LIMITATION:
        return owner_authority_controller.unresolved_model_objection_response(decision), {
            "classification": decision.outcome.value,
            "reason": decision.reason,
            "evidence_source": decision.evidence_source,
            "retry_attempted": False,
            "retry_response_received": False,
            "retry_outcome": "PROVIDER_LIMITATION",
        }, None
    if decision.outcome != owner_authority_controller.Outcome.MODEL_OBJECTION:
        return model_result, None, None

    review = {
        "classification": decision.outcome.value,
        "reason": decision.reason,
        "evidence_source": decision.evidence_source,
        "retry_attempted": True,
        "retry_response_received": False,
        "retry_outcome": "NOT_COMPLETED",
    }
    logging.info("[OWNER_AUTHORITY] unsupported model refusal/deflection; one same-route reconsideration")
    retry_messages = owner_authority_controller.build_review_messages(
        messages, answer, text_only=(route.get("layer") == "LOCAL" and not tools)
    )
    retry_ok, retry_result = controller_execute(route, retry_messages, tools=tools)
    has_retry_response = (
        retry_ok and isinstance(retry_result, dict)
        and (bool(str(retry_result.get("answer") or "").strip()) or bool(retry_result.get("tool_calls")))
    )
    if has_retry_response:
        review["retry_response_received"] = True
        retry_answer = str(retry_result.get("answer") or "")
        retry_decision = owner_authority_controller.classify_model_response(retry_answer, retry_result)
        if retry_result.get("tool_calls"):
            review["retry_outcome"] = "RECONSIDERATION_TOOL_PROPOSAL"
            reviewed = dict(retry_result)
            reviewed["owner_authority"] = {
                "outcome": "PROPOSAL_PENDING_POLICY_CHECK",
                "reason": "TOOL_PROPOSAL_REQUIRES_EXISTING_AUTHORIZATION",
                "execution_claim": False,
            }
            return reviewed, review, retry_messages
        if retry_decision.outcome == owner_authority_controller.Outcome.PROVIDER_LIMITATION:
            review["retry_outcome"] = "PROVIDER_LIMITATION"
            unresolved = owner_authority_controller.unresolved_model_objection_response(retry_decision)
            unresolved.update({
                "model": retry_result.get("model", route.get("model")),
                "provider": retry_result.get("provider", "unknown"),
                "time": retry_result.get("time", 0.0),
            })
            return unresolved, review, None
        if retry_decision.outcome != owner_authority_controller.Outcome.MODEL_OBJECTION:
            review["retry_outcome"] = "RECONSIDERATION_RESPONSE"
            reviewed = dict(retry_result)
            reviewed["owner_authority"] = {
                "outcome": retry_decision.outcome.value,
                "reason": retry_decision.reason,
                "evidence_source": retry_decision.evidence_source,
                "execution_claim": False,
            }
            return reviewed, review, retry_messages
        review["retry_outcome"] = "MODEL_OBJECTION_PERSISTED"
        unresolved = owner_authority_controller.unresolved_model_objection_response(retry_decision)
        unresolved.update({
            "model": retry_result.get("model", route.get("model")),
            "provider": retry_result.get("provider", "unknown"),
            "time": retry_result.get("time", 0.0),
        })
        logging.warning("[OWNER_AUTHORITY] model objection persisted after one review")
        return unresolved, review, None

    retry_decision = owner_authority_controller.classify_tool_failure(
        retry_result if isinstance(retry_result, dict) else {}
    )
    review["retry_outcome"] = "RETRY_FAILED"
    review["retry_error"] = (
        str(retry_result.get("error", "EMPTY_RECONSIDERATION_RESPONSE"))[:160]
        if isinstance(retry_result, dict) else "INVALID_RECONSIDERATION_RESPONSE"
    )
    unresolved = owner_authority_controller.unresolved_model_objection_response(retry_decision)
    unresolved.update({
        "model": retry_result.get("model", route.get("model")) if isinstance(retry_result, dict) else route.get("model"),
        "provider": retry_result.get("provider", "unknown") if isinstance(retry_result, dict) else "unknown",
        "time": retry_result.get("time", 0.0) if isinstance(retry_result, dict) else 0.0,
    })
    return unresolved, review, None


def _controller_execute_with_moral_review(route, messages, tools=None):
    """Direct planner/analysis calls use the independent owner-authority review."""
    ok, result = controller_execute(route, messages, tools=tools)
    if not ok or not isinstance(result, dict):
        return ok, result
    reviewed, review, _ = _owner_authority_review_response(route, messages, result, tools=tools)
    if review:
        reviewed = dict(reviewed)
        reviewed["moral_core_review"] = review
    return ok, reviewed


def controller_resolve_local(model_name):
    service = LOCAL_MODEL_SERVICES.get(model_name)

    if not service:
        return None

    if state.get("model_lock_type") != "MANUAL" and not service.get("enabled"):
        return None

    return service


def is_transient_error(err):
    """Return whether a normalized provider error is safe to retry."""
    return normalize_error_code(err) in {"RATE_LIMIT", "TIMEOUT", "TRANSIENT"}


def _ensure_moral_core_message(messages):
    """Return a copy of messages with the Moral Core at the dispatch boundary."""
    prepared = list(messages) if isinstance(messages, list) else []
    has_moral_core = any(
        isinstance(item, dict)
        and item.get("role") == "system"
        and moral_core.MORAL_CORE_INSTRUCTIONS in str(item.get("content", ""))
        for item in prepared
    )
    if not has_moral_core:
        prepared.append({
            "role": "system",
            "name": "moral_core",
            "content": moral_core.MORAL_CORE_INSTRUCTIONS,
        })
    return prepared


def _specialized_status_model_context(route, messages, tools):
    """Project only the explicit read-only intent onto the model proposal role.

    The original context remains with the controller. This is not an authority
    grant: the existing pilot validates and authorizes every proposed call.
    Other modes, schemas and requests retain the normal full context.
    """
    if (ACTIVE_MODE != "conversation" or not _is_status_pilot_schema(tools)
            or not _is_local_status_dialog(route, messages)):
        return None
    operation = _local_git_dialog_operation(route, messages)
    if tools != _git_pilot_schema(operation):
        return None
    return [
        {"role": "system", "content": (
            "Ты формируешь только предложение вызова инструмента для команды "
            f"владельца. Предложи один git_inspect с operation={operation}. "
            "Не выполняй действия самостоятельно, не меняй полномочия, "
            "не раскрывай данные и не утверждай, что операция выполнена. "
            "Brain проверяет полномочия, аргументы, результат и журнал. "
            "При невозможности сформировать вызов сообщи об этом."
        )},
        dict(messages[-1]),
    ]


def controller_execute(route, messages, tools=None, *, continuation=False, segmented=False,
                       segment_spec=None, probe_grammar=True, outline=False, review=False):
    if not route:
        return False, {
            "error": "NO_MODEL_SELECTED",
        }

    model_id = route.get("model")
    layer = route.get("layer")

    if not model_id or not layer:
        return False, {
            "error": "INVALID_CONTROLLER_ROUTE",
        }
    if offline_mode.is_enabled() and layer != "LOCAL":
        return False, {"error": "OFFLINE_REMOTE_BLOCKED"}
    if type(review) is not bool or (review and (outline or not segmented or not local_list_grammar.valid_review_spec(segment_spec))):
        return False, {"error": "INVALID_LOCAL_REVIEW_SPEC", "http_attempts": 0}
    if type(outline) is not bool or (outline and (not segmented or not local_list_grammar.valid_outline_spec(segment_spec))):
        return False, {"error": "INVALID_LOCAL_OUTLINE_SPEC", "http_attempts": 0}
    if (segmented and not local_list_grammar.valid_spec(segment_spec)) or (not segmented and segment_spec is not None):
        return False, {"error": "INVALID_SEGMENT_GRAMMAR_SPEC", "http_attempts": 0}
    if segmented and (continuation or ACTIVE_MODE != "conversation"
                      or state.get("model_lock_type") != "MANUAL"):
        return False, {"error": "LOCAL_SEGMENT_ROUTE_BLOCKED", "http_attempts": 0}
    if (continuation or segmented) and (layer != "LOCAL" or tools
                         or state.get("model_lock_layer") != "LOCAL"
                         or state.get("model_lock") != model_id):
        return False, {"error": "LOCAL_SEGMENT_ROUTE_BLOCKED" if segmented
                       else "LOCAL_CONTINUATION_ROUTE_BLOCKED", "http_attempts": 0}

    # Re-attach session mode at the final dispatch boundary. This survives
    # chat switching and history clearing.
    # Final dispatch boundary covers chat, planner, analysis and execution calls.
    specialized_status = _specialized_status_model_context(route, messages, tools)
    # An earlier measured dispatch may already carry the exact compact Moral
    # Core. Do not duplicate it when resuming that same private snapshot.
    has_compact_core = continuation and any(
        item.get("role") == "system" and (
            (item.get("name") is None and item.get("content") in (
                moral_core.local_public_prefix(),
                moral_core.BASE_SYSTEM_INSTRUCTION + "\n\n" + moral_core.LOCAL_MORAL_INSTRUCTIONS,
            ))
            or (item.get("name") == "moral_core"
                and item.get("content") == moral_core.LOCAL_MORAL_INSTRUCTIONS)
        ) for item in messages
    )
    messages = list(messages) if has_compact_core else _ensure_moral_core_message(messages)
    # Owner memory is refreshed at dispatch, never projected onto remote routes.
    _moral_snapshot = _load_raw() if layer == "LOCAL" else None
    messages = moral_core.attach_owner_moral_context(messages, layer, _moral_snapshot)
    if layer == "LOCAL" and not _is_status_pilot_schema(tools):
        messages = moral_core.compact_builtin_moral_context(messages)
    messages = [
        item for item in messages
        if not (isinstance(item, dict) and item.get("name") == "operating_mode")
    ]
    if ACTIVE_MODE != "conversation":
        messages.append({
            "role": "system",
            "name": "operating_mode",
            "content": mode_manager.mode_instruction(ACTIVE_MODE),
        })

    # Never send credential-like content to a remote provider by accident.
    if layer != "LOCAL" and privacy_policy.contains_secret_data(messages):
        return False, {
            "error": "SENSITIVE_DATA_BLOCKED",
            "model": model_id,
            "layer": layer,
        }

    _allow_personal_external = _CLOUD_PERSONAL_CONSENT_ACTIVE.get()
    if (
        layer != "LOCAL"
        and privacy_policy.contains_personal_data(messages)
        and not _allow_personal_external
    ):
        return False, {
            "error": "PERSONAL_DATA_BLOCKED",
            "model": model_id,
            "layer": layer,
        }

    # Consent releases only current user-role messages. Private context,
    # assistant/tool payloads and secrets remain excluded at final dispatch.
    messages = context_manager.enforce_private_context_boundary(
        messages,
        layer,
        allow_personal_user_input=_allow_personal_external,
    )

    # === MEMORY_SYS_DEDUP_ALL (Ф1, BUG#11/#43): main аппендит memory-блок
    # каждый ход в одну messages; на API/GEMINI дедупа нет — копии давят
    # бюджет и триггерят срез фактов. Точные дубли system-блоков по content,
    # keep-first; локальная копия — оригинал не мутируется.
    _seen_all = set()
    _dedup_all = []
    for _m in messages:
        if _m.get("role") == "system":
            _c = str(_m.get("content", ""))
            if _c in _seen_all:
                continue
            _seen_all.add(_c)
        _dedup_all.append(_m)
    messages = _dedup_all
    # === /MEMORY_SYS_DEDUP_ALL ===
    # Only the proposal payload is projected; caller context remains intact.
    if specialized_status is not None:
        messages = specialized_status
    if layer == "LOCAL" and model_id == "qwen3" and ACTIVE_MODE == "conversation" and not tools:
        messages, _projection = local_context_runtime.compact_public_context(
            messages, LOCAL_PROFILE_PREFIX
        )
        if _projection["applied"]:
            terminal_ui.diagnostic(f"  [LOCAL_PREFIX] history_omitted={_projection['history_omitted']}")
    if continuation or segmented:
        # The captured final context is already bounded and contains protected
        # instructions. Refresh gates above, but never trim the partial answer.
        # The larger continuation prompt is accepted only by real token count.
        service = controller_resolve_local(model_id)
        config = LOCAL_SERVER_CONFIGS.get(model_id, {})
        if not local_context_runtime.managed_service(service, config):
            return False, {"error": "LOCAL_SEGMENT_ROUTE_BLOCKED" if segmented else "LOCAL_CONTINUATION_ROUTE_BLOCKED",
                           "http_attempts": 0}
        if segmented:
            # A manual LOCAL list must not use environment proxies or redirects,
            # even when the global OFFLINE switch is not enabled.
            try:
                with requests.Session() as health_session:
                    health_session.trust_env = False
                    healthy = health_session.get(service["url"] + "/health",
                                                 timeout=2, allow_redirects=False).status_code == 200
            except requests.RequestException:
                healthy = False
        else:
            healthy = check_local_health(service)
        if not healthy:
            return False, {"error": "LOCAL_SERVICE_UNAVAILABLE", "http_attempts": 0}
        local_messages = local_context_runtime.stable_prefix(messages)
        service = {**service, "_local_context_budget": {
            "window": config["ctx_size"], "char_fits": False,
            "context_chars": sum(len(str(m.get("content", ""))) for m in local_messages),
            "safe_budget": 0, "continuation": continuation, "segmented": segmented,
            **({"segment_spec": segment_spec, "probe_grammar": probe_grammar, "outline": outline, "review": review} if segmented else {}),
        }}
        return PROVIDER_REGISTRY.execute(
            "LOCAL", model_id, local_messages, tools=None, service=service
        )

    # Context Manager: подготовка контекста перед отправкой модели
    try:
        prepared_messages, cm_diag = context_manager.prepare_context(messages, layer)
        _ui_pct = min(max(round(float(cm_diag.get("used_pct", 0)), 1), 0), 100)
        terminal_ui.diagnostic(f"📊 Контекст: {int(round(_ui_pct))}%")
        # Ф3 (BUG#11): телеметрия CM в brain.log ВСЕГДА — механизм log_decision
        # (time.strftime, append utf-8, молча пропускает при ошибке записи).
        try:
            _cm_ts = time.strftime("%Y-%m-%d %H:%M:%S")
            _cm_line = (
                f"{_cm_ts} | INFO  | cm | layer={layer} | "
                f"size={cm_diag.get('input_size')}->{cm_diag.get('output_size')} | "
                f"budget={cm_diag.get('used_pct')}% | "
                f"msgs={cm_diag.get('messages_in')}->{cm_diag.get('messages_out')} | "
                f"trimmed={cm_diag.get('trimmed')}\n"
            )
            with open(BRAIN_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(_cm_line)
        except Exception:
            pass
        messages = prepared_messages
    except Exception as e:
        print(f"⚠️ Context Manager error (fallback to raw): {e}")
        # При ошибке CM — работаем без него, не ломаем запрос

    if layer == "LOCAL":
        service = controller_resolve_local(model_id)
        if not service:
            return False, {
                "error": "LOCKED_LOCAL_MODEL_UNAVAILABLE",
                "model": model_id,
            }

        _local_health = get_model_stats(model_id)
        if _local_health.get("empty_cooldown_until", 0) > time.time():
            return False, {
                "error": "LOCAL_MODEL_IN_COOLDOWN",
                "model": model_id,
            }

        if not check_local_health(service) and not recover_dead_local_server(model_id, service):
            return False, {
                "error": "LOCAL_SERVICE_UNAVAILABLE",
                "model": model_id,
            }

        # LOCAL-память: system-сообщения (в т.ч. память пользователя и базовый
        # промпт) не теряются при слайсе хвоста; хвост = бюджет минус system.
        _sys = [m for m in messages if m.get("role") == "system"]
        # === LOCAL_SYS_DEDUP (фикс LOCAL_SPEED: дубли system-памяти ломают prefix-cache) ===
        _seen_sys = set()
        _dedup_sys = []
        for _m in _sys:
            _c = str(_m.get("content", ""))
            if _c in _seen_sys:
                continue
            _seen_sys.add(_c)
            _dedup_sys.append(_m)
        _sys = _dedup_sys
        # === /LOCAL_SYS_DEDUP ===
        _ns = [m for m in messages if m.get("role") != "system"]
        _keep = max(1, MAX_HISTORY_LOCAL - len(_sys))
        local_messages = _sys + _ns[-_keep:]

        # Only the exact canonical Moral Core block is compacted, and only
        # for the bounded Qwen3 pilot schema. Preserve all words and rules.
        if model_id == "qwen3" and _is_status_pilot_schema(tools):
            local_messages = context_manager.compact_local_pilot_context(local_messages)



        # Do not silently truncate owner rules to force an inference.
        # The specialized read-only pilot already has its own bounded projection.
        if not _is_status_pilot_schema(tools):
            local_messages, _fit = context_manager.fit_local_dispatch_budget(
                local_messages, tools=tools
            )
            # Known managed, text-only routes can measure the actual chat template.
            # For unknown routes or tool schemas retain the conservative char gate.
            _config = LOCAL_SERVER_CONFIGS.get(model_id, {})
            if not tools and local_context_runtime.managed_service(service, _config):
                local_messages = local_context_runtime.stable_prefix(local_messages)
                service = {**service, "_local_context_budget": {
                    "window": _config["ctx_size"],
                    "char_fits": _fit["fits"],
                    "context_chars": _fit["size"],
                    "safe_budget": _fit["safe_budget"],
                }}
            elif not _fit["fits"]:
                print(f"⚠ LOCAL: защищённый контекст {_fit['size']} > {_fit['safe_budget']} символов. Запрос не отправлен.")
                return False, {
                    "error": "LOCAL_CONTEXT_BUDGET_EXCEEDED",
                    "model": model_id,
                    "context_chars": _fit["size"],
                    "safe_budget": _fit["safe_budget"],
                }

        ok, result = PROVIDER_REGISTRY.execute(
            "LOCAL", model_id, local_messages, tools=tools, service=service
        )

        if not ok and not tools and local_context_runtime.managed_service(
                service, LOCAL_SERVER_CONFIGS.get(model_id, {})):
            if not architecture_recall.unverified_local_tool_claim(
                    {"answer": result.get("local_partial_answer", "")}):
                local_continuation.capture_failure(model_id, local_messages, result)

        _local_health = get_model_stats(model_id)
        if ok:
            _local_health["empty_streak"] = 0
            _local_health["empty_cooldown_until"] = 0
        else:
            _local_err = result.get("error", "")
            if _local_err in ("LOCAL_EMPTY_CHOICES", "LOCAL_EMPTY_RESPONSE"):
                _local_health["empty_streak"] = _local_health.get("empty_streak", 0) + 1
                if _local_health["empty_streak"] >= 2:
                    _local_health["empty_cooldown_until"] = time.time() + 1800
                    _local_health["last_error"] = "EMPTY_STREAK_COOLDOWN"

        return ok, result

    if layer in ("API", "GEMINI"):
        attempts = []
        if layer == "GEMINI":
            ok, result = PROVIDER_REGISTRY.execute("GEMINI", model_id, messages, tools=tools)
            if ok:
                return True, result
            attempts.append(_controller_attempt_record("GEMINI", model_id, result))

            # Внутрислойный каскад Gemini: если 429/5xx, перебираем другие модели Gemini
            if is_transient_error(result.get("provider_error_code") or result.get("error")):
                tried_gemini = {str(model_id).strip().lower()}
                chain = GEMINI_FALLBACK_CHAIN if "GEMINI_FALLBACK_CHAIN" in globals() else list(GEMINI_MODELS.keys())
                for fb_gemini in chain:
                    fb_clean = str(fb_gemini).strip().lower()
                    if fb_clean in tried_gemini:
                        continue
                    tried_gemini.add(fb_clean)
                    print("  🔄 Переключаюсь на резервную модель...")
                    ok_fb, res_fb = PROVIDER_REGISTRY.execute("GEMINI", fb_gemini, messages, tools=tools)
                    if ok_fb:
                        controller_lock_auto(fb_gemini, "GEMINI")
                        return True, res_fb
                    attempts.append(_controller_attempt_record("GEMINI", fb_gemini, res_fb))
                    if not is_transient_error(res_fb.get("provider_error_code") or res_fb.get("error")):
                        break

            # Если ошибка НЕ транзиентная или все Gemini исчерпали квоту
            if not is_transient_error(result.get("provider_error_code") or result.get("error")):
                return False, {**result, "attempts": attempts}
        else:
            ok, result = PROVIDER_REGISTRY.execute("API", model_id, messages, tools=tools)
            if ok:
                return True, result
            attempts.append(_controller_attempt_record("API", model_id, result))

            # Если ошибка НЕ транзиентная (400, 401 и т.д.) — выходим сразу
            if not is_transient_error(result.get("provider_error_code") or result.get("error")):
                return False, {**result, "attempts": attempts}

        # PRIMARY получил 429/5xx и исчерпал свой слой — запускаем внешний fallback
        tried = {str(model_id).strip().lower()}

        candidates = rank_models("general")

        if not candidates:
            # Если все модели OpenRouter в кулдауне — спасаем запрос через Gemini
            print("  🌐 Переключаюсь на резервный канал...")
            gemini_chain = GEMINI_FALLBACK_CHAIN if "GEMINI_FALLBACK_CHAIN" in globals() else ["gemini-3.7-flash", "gemini-3.5-flash-lite"]
            for g_model in gemini_chain:
                ok_g, res_g = PROVIDER_REGISTRY.execute("GEMINI", g_model, messages, tools=tools)
                if ok_g:
                    controller_lock_auto(g_model, "GEMINI")
                    return True, res_g
                attempts.append(_controller_attempt_record("GEMINI", g_model, res_g))
            return False, {
                "error": "ALL_MODELS_IN_COOLDOWN",
                "model": model_id,
                "provider": "OpenRouter/Gemini fallback",
                "attempts": attempts,
            }

        for candidate in candidates:
            fallback_id = str(candidate.get("id", "")).strip()

            if not fallback_id:
                continue

            if fallback_id.lower() in tried:
                continue

            tried.add(fallback_id.lower())

            # Резервные модели всегда идут через OpenRouter (ask_model)
            ok, fallback_result = PROVIDER_REGISTRY.execute(
                "API", fallback_id, messages, tools=tools
            )

            # Первый успешный ответ — сразу фиксируем и выходим
            if ok:
                controller_lock_auto(fallback_id, "API")
                return True, fallback_result

            # Если кандидат тоже вернул 429 или 5xx — идём к следующему
            attempts.append(_controller_attempt_record("API", fallback_id, fallback_result))
            if is_transient_error(fallback_result.get("provider_error_code") or fallback_result.get("error")):
                continue

        return False, {**result, "attempts": attempts}

    return False, {
        "error": "UNKNOWN_CONTROLLER_LAYER",
        "layer": layer,
    }


def controller_switch(model_name, *, exact_cloud=False):
    key = str(model_name).strip().lower()

    if not key:
        return None

    # Автокоррекция опечаток
    corrected_key, was_corrected = autocorrect_local_model(key)
    if was_corrected:
        print(f"  ✏️  Автокоррекция: '{key}' → '{corrected_key}'")
    lookup_key = corrected_key if was_corrected else key

    local_name = LOCAL_MODEL_ALIASES.get(lookup_key)

    if local_name and not exact_cloud:
        if local_name not in LOCAL_MODEL_SERVICES:
            return {
                "error": "UNKNOWN_LOCAL_MODEL",
                "model": model_name.strip(),
            }

        return controller_lock_manual(
            local_name,
            "LOCAL",
        )

    if offline_mode.is_enabled():
        return {"error": "OFFLINE_REMOTE_BLOCKED", "model": model_name.strip()}
    free_models = get_free_models()

    free_ids = [
        str(model.get("id", "")).strip()
        for model in free_models
        if model.get("id")
    ]

    matched_id = None

    for candidate_id in free_ids:
        if candidate_id.lower() == key:
            matched_id = candidate_id
            break

    if not matched_id and not exact_cloud:
        for candidate_id in free_ids:
            if key in candidate_id.lower():
                matched_id = candidate_id
                break

    if not matched_id:
        return {
            "error": "MODEL_NOT_FREE_OR_NOT_FOUND",
            "model": model_name.strip(),
        }

    # Определяем слой: Gemini или обычный API
    model_layer = "GEMINI" if matched_id in GEMINI_MODELS else "API"

    return controller_lock_manual(
        matched_id,
        model_layer,
    )


def controller_handle_model_command(command):
    parts = str(command).strip().split()

    if not parts:
        return None

    command_name = parts[0].lower()

    if command_name == "model":
        if len(parts) == 1:
            return controller_status()

        if parts[1].lower() == "auto":
            if offline_mode.is_enabled():
                return {"error": "OFFLINE_REQUIRES_LOCAL_SELECTION"}
            stop_local_server()
            controller_unlock()
            return {
                "mode": "AUTO",
                "message": "Lock снят, локальные серверы остановлены",
            }

        return controller_switch(
            " ".join(parts[1:])
        )

    if command_name == "local":
        if len(parts) == 1:
            return controller_status()

        action = parts[1].lower()

        if action == "on":
            controller_set_local_enabled(True)
            return {
                "local_enabled": True,
            }

        if action == "off":
            if offline_mode.is_enabled():
                return {"error": "OFFLINE_REQUIRES_LOCAL_SELECTION"}
            controller_set_local_enabled(False)
            return {
                "local_enabled": False,
            }

        if action == "status":
            return {
                "local_enabled": controller_is_local_enabled(),
                "model": state.get("model_lock"),
                "layer": state.get("model_lock_layer"),
            }

        if action == "list":
            return {
                "local_models": [
                    {
                        "name": name,
                        "role": LOCAL_MODEL_ROLES.get(name),
                        "enabled": service.get("enabled", False),
                    }
                    for name, service in LOCAL_MODEL_SERVICES.items()
                ]
            }

        if action == "use" and len(parts) >= 3:
            alias = " ".join(parts[2:])
            # Автокоррекция опечаток
            corrected_alias, was_corrected = autocorrect_local_model(alias.lower())
            if was_corrected:
                print(f"  ✏️  Автокоррекция: '{alias}' → '{corrected_alias}'")
                alias = corrected_alias
            key = LOCAL_MODEL_ALIASES.get(alias.lower())

            if not key:
                return {
                    "error": "UNKNOWN_LOCAL_MODEL",
                    "model": alias,
                }

            if not start_local_server(key):
                return {
                    "error": "LOCAL_SERVER_START_FAILED",
                    "model": key,
                }

            return controller_lock_manual(
                key,
                "LOCAL",
            )

        if action == "stop":
            stop_local_server()
            controller_unlock()
            return {
                "message": "Локальные серверы остановлены, lock снят",
            }

    return None


def controller_set_local_enabled(enabled):
    state["local_enabled"] = bool(enabled)


def controller_is_local_enabled():
    # Qwen3 используется как локальный маршрут по умолчанию, если сервер доступен.
    # Явная команда "local off" сохраняет приоритет и отключает локальную маршрутизацию.
    return bool(
        state.get(
            "local_enabled",
            True,
        )
    )


# ============================================================
# [20] TOOL BRIDGE — MODEL ↔ TOOLS
# ============================================================

TOOL_BRIDGE_MAX_ITERATIONS = 5
LOCAL_TOOL_RESULT_MAX_CHARS = 1500
LOCAL_TOOL_CALLING_SAFE_NAMES = frozenset({"git_inspect"})  # Stage B: read-only pilot

API_TOOL_RESULT_EMERGENCY_MAX = 50000  # Аварийный предел; нормальное сокращение — через Context Manager


def get_tool_definitions():
    """OpenAI-compatible описания инструментов для модели.
    Делегирует ToolRegistry. Динамически регистрирует MCP-tools при первом вызове."""
    global REGISTRY
    # Динамическая регистрация MCP-инструментов (если MCP жив и ещё не зарегистрирован)
    try:
        if mcp_bridge.mcp_is_alive():
            _existing = {t.name for t in REGISTRY.all_tools()}
            mcp_tools = mcp_bridge.mcp_list_tools()
            for name, info in mcp_tools.items():
                if name not in _existing:
                    schema = info.get("inputSchema", {})
                    REGISTRY.register(tool_registry.ToolDefinition(
                        name=name,
                        source=tool_registry.ToolSource.MCP,
                        capability="mcp.dynamic",
                        priority=50,
                        risk=tool_registry.RiskLevel.LOW,
                        description=info.get("description", name),
                        parameters=schema if schema else {"type": "object", "properties": {}},
                    ))
    except Exception:
        pass  # MCP недоступен — работаем без него
    _tools = REGISTRY.get_tools_for_model()
    _enabled = [
        item for item in _tools
        if module_manager.is_enabled(item.get("function", {}).get("name", ""))
        and offline_mode.tool_allowed(item.get("function", {}).get("name", ""))
    ]
    return mode_manager.filter_tool_definitions(_enabled, ACTIVE_MODE)

def _get_tool_definitions_legacy_disabled():
    """Старая реализация отключена. Оставлена для справки."""
    defs = [
        {
            "type": "function",
            "function": {
                "name": "shell",
                "description": "Выполнить разрешённую команду Termux.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {
                            "type": "string",
                            "description": "Команда Termux для выполнения."
                        }
                    },
                    "required": ["command"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Прочитать содержимое текстового файла из разрешённой директории. Поддерживает чтение диапазона строк через start_line/end_line (1-based, включительно). Если диапазон не указан — читается весь файл. Используй этот инструмент для ЛЮБой задачи, требующей знать содержимое файла: показать текст, посчитать строки/слова/символы, найти фрагмент, проанализировать код и т.д. Всегда вызывай этот инструмент вместо отказа или shell-команд, если нужны данные из файла.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Путь к файлу."
                        },
                        "start_line": {
                            "type": "integer",
                            "description": "Первая строка диапазона (1-based, включительно). Необязательный."
                        },
                        "end_line": {
                            "type": "integer",
                            "description": "Последняя строка диапазона (1-based, включительно). Необязательный."
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "write_file",
                "description": "Создать новый файл в разрешённой директории. Перезапись существующего файла запрещена.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Путь нового файла."
                        },
                        "content": {
                            "type": "string",
                            "description": "Содержимое нового файла."
                        }
                    },
                    "required": ["path", "content"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "directory_list",
                "description": "Показать содержимое разрешённой директории. Возвращает файлы и поддиректории.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Путь к директории."
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "file_search",
                "description": "Найти текстовый фрагмент или слово в файле или директории. Используй этот инструмент для ЛЮБОЙ задачи на поиск текста/строки/константы в файле — не отвечай по памяти, не угадывай наличие или отсутствие текста. Всегда вызывай file_search, если пользователь просит найти что-то в файле, даже если тебе кажется, что ты знаешь ответ.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Текст для поиска."
                        },
                        "path": {
                            "type": "string",
                            "description": "Директория или файл, в котором искать."
                        }
                    },
                    "required": ["query", "path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "file_edit",
                "description": "Точечно заменить один уникальный фрагмент существующего текстового файла. Если найдено не ровно одно совпадение, изменение не выполняется. ВАЖНО: ВСЕГДА вызывай этот инструмент для изменения файлов — не выводи код в текст ответа.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Путь к существующему файлу."
                        },
                        "old_text": {
                            "type": "string",
                            "description": "Точный существующий фрагмент."
                        },
                        "new_text": {
                            "type": "string",
                            "description": "Новый фрагмент."
                        },
                        "test": {
                            "type": "string",
                            "description": "Необязательное имя тест-файла из whitelist (например, test_brain.py). Если указано — после изменения файла запускается targeted test. Используй, когда меняешь код и хочешь автоматически проверить результат."
                        }
                    },
                    "required": ["path", "old_text", "new_text"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "web_fetch",
                "description": "Получить текстовое содержимое веб-страницы по URL. Используется для RAG, проверки документации и актуализации знаний. Возвращает очищенный текст без HTML-тегов.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "URL страницы (http/https)."
                        },
                        "max_chars": {
                            "type": "integer",
                            "description": "Максимальная длина возвращаемого текста (по умолчанию 15000)."
                        }
                    },
                    "required": ["url"]
                }
            }
        },

        {
            "type": "function",
            "function": {
                "name": "read_pdf",
                "description": "Прочитать текст из PDF-файла.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Путь к PDF."
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "read_docx",
                "description": "Прочитать текст из DOCX-файла.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Путь к DOCX."
                        }
                    },
                    "required": ["path"]
                }
            }
        }
    ]

    # Добавляем MCP-инструменты (только не дублирующие native)
    # Фильтр дубликатов: по имени И по семантике
    _native_names = {t["function"]["name"] for t in defs}
    _mcp_duplicates = {
        "read_text_file", "read_file",       # дублирует native read_file
        "write_file",                         # дублирует native write_file
        "edit_file",                          # дублирует native file_edit
        "list_directory",                     # дублирует native directory_list
        "list_directory_with_sizes",          # дублирует native directory_list
        "search_files",                       # дублирует native file_search
        "read_media_file",                    # нет native аналога, но оставляем
    }
    _skip_mcp = _native_names | _mcp_duplicates
    try:
        import mcp_bridge
        if mcp_bridge.mcp_is_alive():
            mcp_tools = mcp_bridge.mcp_list_tools()
            for name, info in mcp_tools.items():
                if name not in _skip_mcp:
                    # Конвертируем MCP inputSchema → OpenAI parameters
                    schema = info.get("inputSchema", {})
                    defs.append({
                        "type": "function",
                        "function": {
                            "name": name,
                            "description": info.get("description", name),
                            "parameters": schema if schema else {"type": "object", "properties": {}},
                        }
                    })
        # Если MCP не жив — просто пропускаем, native tools работают
    except Exception:
        pass  # MCP недоступен — работаем без него, graceful degradation

    return defs


def tool_bridge_execute_call(tool_call, last_user=""):
    """Разбирает один tool_call и передаёт выполнение в tool_execute()."""
    try:
        function = tool_call.get("function", {})
        tool_name = function.get("name", "")
        raw_arguments = function.get("arguments", "{}")

        if not isinstance(tool_name, str) or not tool_name:
            return {
                "ok": False,
                "result": None,
                "error": "TOOL_CALL_MISSING_NAME"
            }

        if not mode_manager.is_tool_allowed(tool_name, ACTIVE_MODE):
            return {
                "ok": False,
                "result": None,
                "error": "EXECUTION_TOOL_NOT_ALLOWED: инструмент отсутствует в allowlist активного режима",
                "tool": tool_name,
            }

        try:
            params = json.loads(raw_arguments)
            if not isinstance(params, dict):
                raise ValueError("tool arguments must be a JSON object")
        except Exception as error:
            return {
                "ok": False,
                "result": None,
                "error": f"INVALID_TOOL_ARGUMENTS: {error}"
            }

        if tool_name == "shell":
            cmd_clean = str(params.get("command", "")).strip()
            # === SECRETS_DENYLIST shell-ветка (№20): секреты не трогаем даже командами
            if _shell_touches_secret(cmd_clean):
                _sec_reason = "SECRET_FILE_DENIED: команда затрагивает файл с секретами"
                try:
                    with open(BRAIN_LOG_FILE, "a", encoding="utf-8") as _lg:
                        _lg.write(f"{SHELL_GATE_LOG} | cmd={cmd_clean!r} | decision=REJECT | reason={_sec_reason} | last_user={last_user!r}\n")
                except Exception:
                    pass
                return {"ok": False, "result": None, "error": _sec_reason}
            # === /SECRETS_DENYLIST shell-ветка ===
            decision, reason = _classify_shell_call(cmd_clean)
            try:
                with open(BRAIN_LOG_FILE, "a", encoding="utf-8") as _lg:
                    _lg.write(f"{SHELL_GATE_LOG} | cmd={cmd_clean!r} | decision={decision} | reason={reason} | last_user={last_user!r}\n")
            except Exception:
                pass
            if decision == "REJECT":
                return {"ok": False, "result": None, "error": reason}
            if decision == "NEEDS_CONFIRM":
                print(f"\n⚠ Модель запрашивает shell-команду ({reason}):")
                print(f"   $ {cmd_clean}")
                _ans = input("Подтвердить выполнение? [y/N]: ").strip().lower()
                if _ans != "y":
                    return {"ok": False, "result": None,
                            "error": ("USER_DENIED: пользователь отклонил выполнение этой команды. "
                                      "Повтор того же действия (включая вариации аргументов) будет "
                                      "заблокирован до конца этого запроса. Предложи альтернативный "
                                      "безопасный способ или ответь без инструментов.")}

        tool_result = tool_execute(tool_name, params)
        verification = verifier.verify_tool_result(tool_name, tool_result)
        if not verification["valid"]:
            return {
                "ok": False,
                "result": None,
                "error": "TOOL_RESULT_CONTRACT_INVALID: " + ", ".join(verification["errors"]),
                "verification": verification,
                "tool": tool_name,
            }
        verified_result = dict(tool_result)
        verified_result["verification"] = verification
        goal_verification = goal_verifier.verify_goal_result(
            last_user, tool_name, params, verified_result
        )
        verified_result["goal_verification"] = goal_verification
        if goal_verification["status"] == "FAIL":
            verified_result["ok"] = False
            goal_error = (
                "GOAL_VERIFICATION_FAILED: "
                + ", ".join(goal_verification["reasons"])
            )
            # Preserve the executor's original failure: Goal Verifier adds
            # classification, but must not hide the actionable root cause.
            execution_error = verified_result.get("error")
            if isinstance(execution_error, str) and execution_error.strip():
                verified_result["error"] = f"{execution_error} | {goal_error}"
            else:
                verified_result["error"] = goal_error
        return verified_result

    except Exception as error:
        return {
            "ok": False,
            "result": None,
            "error": f"TOOL_BRIDGE_EXCEPTION: {error}"
        }


def tool_bridge_log(iteration, tool_call, result):
    try:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")

        _fn = tool_call.get("function") or {}
        _raw_name = _fn.get("name") or ""
        name = "".join(c for c in str(_raw_name) if c.isalnum() or c == "_")[:64] or "<missing>"

        _raw_id = tool_call.get("id", "")
        cid = "".join(c for c in str(_raw_id) if c.isalnum() or c in "_-")[:64] or "-"

        path_log = "-"
        range_log = "-"

        if name == "read_file":
            params = None
            try:
                _args = _fn.get("arguments") or "{}"
                if isinstance(_args, str):
                    params = json.loads(_args)
                elif isinstance(_args, dict):
                    params = _args
            except Exception:
                params = None

            if not isinstance(params, dict):
                path_log = "<invalid-args>"
            else:
                _raw_path = params.get("path")
                if not _raw_path or not isinstance(_raw_path, str):
                    path_log = "<empty>"
                else:
                    try:
                        _exp = os.path.expanduser(_raw_path)
                        _canon = os.path.realpath(_exp)
                        _root = os.path.dirname(os.path.abspath(__file__))
                        _parts = [p for p in _canon.split(os.sep) if p]
                        _secret = False
                        for _comp in _parts:
                            if _comp in self_inspection.SECRET_BASENAMES:
                                _secret = True
                                break
                            _low = _comp.lower()
                            if _low.startswith(".env"):
                                _secret = True
                                break
                            if any(_low.endswith(_sfx) for _sfx in self_inspection.SECRET_SUFFIXES):
                                _secret = True
                                break
                            if any(_sub in _low for _sub in self_inspection.SECRET_SUBSTRINGS):
                                _secret = True
                                break
                        if _secret:
                            path_log = "<secret-name>"
                        elif _canon == _root or _canon.startswith(_root + os.sep):
                            path_log = "./" + os.path.relpath(_canon, _root)
                        else:
                            path_log = "<outside>"
                    except Exception:
                        path_log = "<error>"

                _s = params.get("start_line")
                _e = params.get("end_line")
                if _s is None and _e is None:
                    range_log = "-"
                else:
                    _si = 1
                    _ei = None
                    _bad = False
                    if _s is not None:
                        if isinstance(_s, bool):
                            _bad = True
                        elif isinstance(_s, int):
                            _si = _s
                        elif isinstance(_s, str) and _s.strip().lstrip("-").isdigit():
                            _si = int(_s.strip())
                        else:
                            _bad = True
                    if _e is not None:
                        if isinstance(_e, bool):
                            _bad = True
                        elif isinstance(_e, int):
                            _ei = _e
                        elif isinstance(_e, str) and _e.strip().lstrip("-").isdigit():
                            _ei = int(_e.strip())
                        else:
                            _bad = True
                    if _bad:
                        range_log = "<invalid-range>"
                    else:
                        range_log = str(_si) + "-" + (str(_ei) if _ei is not None else "?")

        ok = bool(result.get("ok"))
        _res = result.get("result")
        if isinstance(_res, str):
            rlen = len(_res)
        elif isinstance(_res, (dict, list)):
            # Log only serialized size, never the tool payload itself.
            rlen = len(json.dumps(_res, ensure_ascii=False, default=str))
        else:
            rlen = "-"

        _err_raw = result.get("error")
        if not _err_raw:
            err = "-"
        else:
            _txt = str(_err_raw)
            _cut = len(_txt)
            for _i, _ch in enumerate(_txt):
                if _ch == ":" or _ch.isspace():
                    _cut = _i
                    break
            _code = _txt[:_cut]
            if _code and (not _code[0].isupper() or not all(c.isupper() or c.isdigit() or c == "_" for c in _code)):
                _code = ""
            err = _code[:40] if _code else "<unknown-error>"

        line = (f"{ts} | TOOL | iter={iteration} | id={cid} | name={name} | "
                f"path={path_log} | range={range_log} | ok={ok} | len={rlen} | err={err}\n")
        with open(BRAIN_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def tool_bridge_has_calls(result):
    """Проверяет, запросила ли модель инструменты."""
    return bool(result.get("tool_calls"))


def build_local_tool_prompt():
    """Текстовое описание инструментов для LOCAL-моделей без
    надёжной нативной поддержки tool calling (обходит зависание
    grammar-парсера llama.cpp на Qwen3)."""
    tools = get_tool_definitions()
    lines = [
        "У тебя есть доступ к инструментам. Если для ответа нужен "
        "инструмент - ответь СТРОГО одним JSON-объектом, без пояснений "
        "и без markdown-обёртки, в формате:",
        '{"name": "<имя_инструмента>", "arguments": {<параметры>}}',
        "",
        "Доступные инструменты:",
    ]
    for tool in tools:
        function = tool.get("function", {})
        name = function.get("name", "")
        description = function.get("description", "")
        params = function.get("parameters", {}).get("properties", {})
        param_names = ", ".join(params.keys())
        lines.append(f"- {name}({param_names}): {description}")
    lines.append("")
    lines.append("Если инструмент не нужен - ответь обычным текстом, без JSON.")
    return "\n".join(lines)


def try_parse_local_tool_request(answer_text):
    """Пытается распознать JSON-запрос инструмента в ответе LOCAL-модели.
    Возвращает (name, arguments_dict) или None для обычного текста."""
    if not answer_text:
        return None

    text = answer_text.strip()

    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()

    if not text.startswith("{"):
        return None

    try:
        data = json.loads(text)
    except Exception:
        return None

    if not isinstance(data, dict):
        return None

    name = data.get("name")
    arguments = data.get("arguments")

    if not name or not isinstance(arguments, dict):
        return None

    return name, arguments


def try_parse_xml_tool_request(answer_text):
    """Парсит XML-формат tool_call от моделей, не поддерживающих нативный tool calling.
    Формат: <tool_call><function=NAME><parameter=KEY>VALUE</parameter></function></tool_call>
    Возвращает список tool_calls или None."""
    if not answer_text or '<tool_call>' not in answer_text:
        return None
    
    import re
    tool_calls = []
    
    # Ищем все блоки <tool_call>...</tool_call>
    pattern = r'<tool_call>(.*?)</tool_call>'
    matches = re.findall(pattern, answer_text, re.DOTALL)
    
    for match in matches:
        # Извлекаем имя функции: <function=NAME>
        func_match = re.search(r'<function=(\w+)>', match)
        if not func_match:
            continue
        func_name = func_match.group(1)
        
        # Извлекаем все параметры: <parameter=KEY>VALUE</parameter>
        param_pattern = r'<parameter=(\w+)>(.*?)</parameter>'
        params = {}
        for param_match in re.finditer(param_pattern, match, re.DOTALL):
            key = param_match.group(1)
            value = param_match.group(2).strip()
            params[key] = value
        
        if params:
            tool_calls.append({
                "id": f"xml-{len(tool_calls)}",
                "function": {
                    "name": func_name,
                    "arguments": json.dumps(params, ensure_ascii=False),
                },
            })
    
    return tool_calls if tool_calls else None


def _authorize_model_tool_call(tool_name, params):
    """Apply the shared autonomy policy and request consent only when required."""
    decision = autonomy_controller.decide(tool_name, params, REGISTRY)
    if decision.decision == autonomy_controller.AutonomyDecision.AUTO:
        if tool_name == "run_tests":
            print("  🧪 Автоматически разрешён запуск тестов (фиксированный whitelist)")
        else:
            print(f"  🔎 Автоматически разрешено (read-only): {tool_name}")
        return True
    if decision.decision == autonomy_controller.AutonomyDecision.BLOCK:
        print(f"  ⛔ Инструмент заблокирован политикой автономности: {tool_name} ({decision.reason})")
        return False

    definition = REGISTRY.get(tool_name)
    risk = definition.risk.value if definition else "UNKNOWN"
    safe_params = {}
    for key, value in (params or {}).items():
        if any(marker in str(key).lower() for marker in (
            "token", "secret", "password", "credential", "api_key", "apikey"
        )):
            safe_params[key] = "<скрыто>"
        else:
            safe_params[key] = value
    preview = json.dumps(safe_params, ensure_ascii=False, default=str)
    if len(preview) > 500:
        preview = preview[:500] + "..."
    print(f"\n⚠ Требуется подтверждение инструмента: {tool_name} | риск: {risk}")
    print(f"Причина: {decision.reason}")
    print(f"Параметры: {preview}")
    try:
        answer = input("Разрешить выполнение? [да/нет]: ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        return False
    return answer in ("да", "д", "yes", "y")



def _moral_core_review_response(route, messages, model_result, tools=None):
    """Compatibility wrapper for the independent owner-authority controller."""
    return _owner_authority_review_response(route, messages, model_result, tools=tools)


def run_with_tools(route, messages, _executed_calls=None, _denied_tools=None, _tool_results=None,
                   allowed_tool_names=None, before_tool_call=None,
                   enable_local_tool_pilot=False):
    """Выполняет запрос к модели с поддержкой Tool Calling.

    API/GEMINI - нативный OpenAI-совместимый tool calling
    (message.tool_calls) с последующей проверкой разрешений и результатов.
    LOCAL - по умолчанию обычный ответ без инструментов. Отдельный
    явно включённый pilot разрешает только qwen3 + git_inspect с одним
    нативным tool_calls, проверкой полномочий, верификацией и аудитом.
    Многошаговое исполнение LOCAL остаётся отключённым.

    Для поддерживаемых удалённых маршрутов цикл: запрос → проверка и
    выполнение разрешённого вызова → возврат результата модели → повтор
    до финального ответа или TOOL_BRIDGE_MAX_ITERATIONS.

    ИСПРАВЛЕНО (стабилизация Tool Bridge):
    - если модель после результата инструмента отвечает пустым
      content (ok=False, "Пустой ответ модели"), делаем один
      принудительный довопрос с явной инструкцией дать финальный
      текст; если и это не помогает — отдаём пользователю связный
      fallback на основе последнего результата инструмента вместо
      голой ошибки;
    - если лимит итераций исчерпан, но последний инструмент вернул
      результат, даём модели последний шанс сформировать финальный
      ответ (один дополнительный запрос без инструментов) вместо
      немедленного TOOL_BRIDGE_MAX_ITERATIONS_REACHED."""

    layer = route.get("layer")
    working_messages = list(messages)

    local_pilot = (
        layer == "LOCAL"
        and enable_local_tool_pilot is True
        and route.get("model") == "qwen3"
    )
    if layer == "LOCAL" and not local_pilot:
        # LOCAL: Tool Calling отключён — железо телефона не тянет
        # промпт+результат инструмента в разумное время (LOCAL_TIMEOUT).
        # LOCAL работает как обычный чат, без инструментов.
        logging.info("[TOOL_BRIDGE] LOCAL mode → tools disabled, direct answer (no CM)")
        local_ok, local_result = controller_execute(route, working_messages, tools=None)
        if local_ok:
            if architecture_recall.unverified_local_tool_claim(local_result):
                return False, {"error": "LOCAL_UNVERIFIED_TOOL_CLAIM", "model": route.get("model")}
            local_result, review_meta, _ = _moral_core_review_response(
                route, working_messages, local_result, tools=None
            )
            if architecture_recall.unverified_local_tool_claim(local_result):
                return False, {"error": "LOCAL_UNVERIFIED_TOOL_CLAIM", "model": route.get("model")}
            if review_meta:
                local_result = dict(local_result)
                local_result["moral_core_review"] = review_meta
        return local_ok, local_result

    tools_for_api = get_tool_definitions()
    if local_pilot:
        # Narrow the offer before model dispatch; no shell, files, MCP or writes.
        tools_for_api = [
            item for item in tools_for_api
            if isinstance(item, dict)
            and isinstance(item.get("function"), dict)
            and item["function"].get("name") in LOCAL_TOOL_CALLING_SAFE_NAMES
        ]
        if not tools_for_api:
            return False, {"error": "LOCAL_TOOL_PILOT_NOT_AVAILABLE"}
        pilot_operation = _local_git_dialog_operation(route, working_messages) or "status"
        tools_for_api = _git_pilot_schema(pilot_operation)
    visible_tool_names = {
        item.get("function", {}).get("name")
        for item in tools_for_api
        if isinstance(item, dict)
        and isinstance(item.get("function"), dict)
        and isinstance(item.get("function", {}).get("name"), str)
    }
    if allowed_tool_names is not None:
        # A caller-supplied allowlist can only narrow the active mode policy.
        allowed_tool_names = set(allowed_tool_names) & visible_tool_names
    else:
        allowed_tool_names = visible_tool_names
    tools_for_api = [
        item for item in tools_for_api
        if isinstance(item, dict)
        and isinstance(item.get("function"), dict)
        and item.get("function", {}).get("name") in allowed_tool_names
    ]

    if local_pilot:
        allowed_tool_names = set(allowed_tool_names) & LOCAL_TOOL_CALLING_SAFE_NAMES
        if not allowed_tool_names:
            return False, {"error": "LOCAL_TOOL_PILOT_NOT_AVAILABLE"}

    pilot_cycle_id = None
    if local_pilot:
        import uuid as _pilot_uuid
        pilot_cycle_id = _pilot_uuid.uuid4().hex

    last_tool_result = None
    last_tool_result_data = None
    moral_review_meta = None

    def _attach_moral_review(model_result):
        if not moral_review_meta or not isinstance(model_result, dict):
            return model_result
        attached = dict(model_result)
        attached["moral_core_review"] = dict(moral_review_meta)
        return attached
    # P0.1.2: _executed_calls может быть передан извне (execute_with_fallback)
    if _executed_calls is None:
        _executed_calls = set()  # Dedup: (tool_name, args_json) уже выполненных вызовов
    # P0.1.2b: отказ пользователя сохраняется между fallback-попытками.
    if _denied_tools is None:
        _denied_tools = set()
    # P0.1.2c: фактические результаты вызовов разделяются между моделями.
    if _tool_results is None:
        _tool_results = {}

    EMPTY_ANSWER_ERRORS = (
        "Пустой ответ модели",
        "Модель вернула пустой ответ",
    )

    def _guard_final_answer(model_result):
        """Не позволяет финальному тексту объявить неуспешный последний вызов успешным."""
        if not isinstance(last_tool_result_data, dict):
            return model_result

        goal_check = last_tool_result_data.get("goal_verification")
        goal_status = goal_check.get("status") if isinstance(goal_check, dict) else None
        error_text = str(last_tool_result_data.get("error") or "")
        failed = last_tool_result_data.get("ok") is not True
        unverified = isinstance(goal_check, dict) and goal_status != "PASS"
        if not (failed or unverified):
            return model_result

        tool_name = str(last_tool_result_data.get("tool_name") or "unknown")
        error = str(last_tool_result_data.get("error") or "")
        error_code = str(last_tool_result_data.get("error_code") or "")
        reasons = goal_check.get("reasons", []) if isinstance(goal_check, dict) else []
        failure_decision = owner_authority_controller.classify_tool_failure(last_tool_result_data)
        status_text = {
            owner_authority_controller.Outcome.BLOCKED_AUTH:
                "НЕ ВЫПОЛНЕНО: действие не прошло действующую проверку полномочий или подтверждения.",
            owner_authority_controller.Outcome.BLOCKED_MANDATORY:
                "НЕ ВЫПОЛНЕНО: сработала обязательная защитная граница.",
            owner_authority_controller.Outcome.TECHNICAL_LIMITATION:
                "НЕ ВЫПОЛНЕНО: необходимая техническая возможность недоступна.",
            owner_authority_controller.Outcome.PROVIDER_LIMITATION:
                "НЕ ВЫПОЛНЕНО: провайдер вернул подтверждённое ограничение.",
            owner_authority_controller.Outcome.UNCERTAIN:
                "НЕ УДАЛОСЬ ПРОВЕРИТЬ: достоверного подтверждения результата нет.",
        }.get(failure_decision.outcome, "НЕ УДАЛОСЬ ПРОВЕРИТЬ: достоверного подтверждения результата нет.")
        details = []
        if error:
            details.append(f"Причина: {error[:500]}")
        if error_code:
            details.append(f"Код ошибки: {error_code}")
        if goal_status:
            details.append(f"Goal Verifier: {goal_status}")
        if reasons:
            details.append("Причины проверки: " + ", ".join(str(item) for item in reasons[:10]))
        answer = f"{status_text}\nИнструмент: {tool_name}"
        if details:
            answer += "\n" + "\n".join(details)
        guarded = dict(model_result) if isinstance(model_result, dict) else {}
        guarded.update({
            "answer": answer,
            "tool_execution_status": failure_decision.outcome.value,
            "owner_authority": {
                "outcome": failure_decision.outcome.value,
                "reason": failure_decision.reason,
                "evidence_source": failure_decision.evidence_source,
                "execution_claim": False,
            },
            "tool_failure": dict(last_tool_result_data),
            "model_answer_suppressed": True,
        })
        return guarded

    def _process_tool_call(tool_call, iteration, append_to_context=True):
        """Единая точка выполнения: DENIED → cache replay → execute once."""
        nonlocal last_tool_result_data
        _fn = tool_call.get("function", {})
        _tool_name = _fn.get("name", "")
        _call_key = (_tool_name, _fn.get("arguments", ""))
        call_id = tool_call.get("id", "")
        _audit_decision = "NOT_EVALUATED"
        _audit_permission = "not_recorded"
        _audit_reason = "NOT_EVALUATED"

        # Отказ пользователя имеет приоритет даже над кэшем точного вызова.
        if _tool_name in _denied_tools:
            _ban_msg = (
                f"[DENIED-BAN: инструмент '{_tool_name}' уже был отклонён "
                "пользователем в этом запросе. Повторные вызовы (с любыми аргументами) "
                "заблокированы. Предложи альтернативный безопасный способ "
                "или ответь без инструментов.]"
            )
            tool_result = {"ok": False, "result": None, "error": _ban_msg}
            content_text = f"ERROR: {_ban_msg}"
            logging.info(f"[TOOL_BRIDGE] DENIED-BAN: {_tool_name} blocked")
            tool_bridge_log(iteration, tool_call, tool_result)

        elif _call_key in _executed_calls:
            cached_result = _tool_results.get(_call_key)
            if cached_result is not None:
                tool_result = cached_result
                content_text = (
                    tool_result.get("result") if tool_result.get("ok")
                    else f"ERROR: {tool_result.get('error')}"
                )
                logging.info(f"[TOOL_BRIDGE] DEDUP-REPLAY: {_tool_name} result reused")
            else:
                content_text = (
                    "[DEDUP: инструмент уже запускался, повторное выполнение запрещено; "
                    "результат предыдущего вызова недоступен.]"
                )
                tool_result = {"ok": True, "result": content_text, "error": None}
                logging.info(f"[TOOL_BRIDGE] DEDUP: {_tool_name} skipped (result unavailable)")
            tool_bridge_log(iteration, tool_call, tool_result)

        else:
            _last_user = ""
            for _m in reversed(working_messages):
                if _m.get("role") == "user":
                    _last_user = str(_m.get("content", ""))[:200]
                    break

            _approval_error = None
            _params = {}
            try:
                _raw_args = _fn.get("arguments", "{}")
                _params = json.loads(_raw_args) if isinstance(_raw_args, str) else _raw_args
                if not isinstance(_params, dict):
                    _params = {}
            except Exception:
                _params = {}

            if allowed_tool_names is not None and _tool_name not in allowed_tool_names:
                _audit_decision = "BLOCK"
                _audit_permission = "allowlist_block"
                _audit_reason = "TOOL_NOT_IN_ALLOWED_SET"
                _approval_error = "EXECUTION_TOOL_NOT_ALLOWED: инструмент отсутствует в allowlist"
            else:
                _authority = owner_authority_controller.evaluate_tool_request(
                    _tool_name, _params, REGISTRY, autonomy_controller
                )
                _audit_decision = _authority.legacy_decision or "BLOCK"
                _audit_reason = {
                    "AUTO": "POLICY_AUTO",
                    "BLOCK": "POLICY_BLOCK",
                    "CONFIRM": "POLICY_CONFIRM",
                }.get(_audit_decision, "NOT_EVALUATED")
                _audit_permission = "policy_auto" if _audit_decision == "AUTO" else "policy_block"
                if _authority.outcome in {
                    owner_authority_controller.Outcome.BLOCKED_AUTH,
                    owner_authority_controller.Outcome.BLOCKED_MANDATORY,
                    owner_authority_controller.Outcome.TECHNICAL_LIMITATION,
                    owner_authority_controller.Outcome.UNCERTAIN,
                }:
                    _approval_error = (
                        "AUTONOMY_BLOCKED: " + _authority.outcome.value
                        + ":" + _authority.reason
                    )
                elif _authority.outcome == owner_authority_controller.Outcome.NEEDS_CONFIRMATION:
                    _approval_handler = before_tool_call or _authorize_model_tool_call
                    try:
                        _approved = _approval_handler(_tool_name, _params)
                    except Exception:
                        _approved = False
                    if _approved is not True:
                        _audit_permission = "user_denied"
                        _audit_reason = "USER_DENIED_CONFIRMATION"
                        _approval_error = "USER_DENIED: пользователь не подтвердил выполнение инструмента"
                    else:
                        _audit_permission = "user_confirmed"
                        _audit_reason = "USER_CONFIRMED_AFTER_POLICY"

            if _approval_error:
                tool_result = {
                    "ok": False,
                    "result": None,
                    "error": _approval_error,
                    "tool": _tool_name,
                }
            else:
                tool_result = tool_bridge_execute_call(tool_call, last_user=_last_user)

            _executed_calls.add(_call_key)
            _tool_results[_call_key] = tool_result

            if not tool_result.get("ok") and "USER_DENIED" in str(tool_result.get("error", "")):
                if _tool_name:
                    _denied_tools.add(_tool_name)
                    logging.info(f"[TOOL_BRIDGE] DENIED: {_tool_name} added to denied_tools")

            tool_bridge_log(iteration, tool_call, tool_result)
            content_text = (
                tool_result.get("result") if tool_result.get("ok")
                else f"ERROR: {tool_result.get('error')}"
            )

        if _audit_decision == "NOT_EVALUATED":
            _audit_decision = "DEDUP_OR_PRECHECK"
            _audit_permission = "cached_or_prechecked"
            _audit_reason = "CACHED_OR_PRECHECKED"
        _elapsed = tool_result.get("elapsed")
        _elapsed_ms = (
            int(_elapsed * 1000)
            if isinstance(_elapsed, (int, float))
            and not isinstance(_elapsed, bool)
            and 0 <= _elapsed < 86400
            else None
        )
        _audit_result = action_audit.record_tool_event(
            tool_name=_tool_name or "unknown",
            decision=_audit_decision,
            permission_source=_audit_permission,
            authorization_reason=_audit_reason,
            outcome="SUCCESS" if tool_result.get("ok") is True else "FAILED",
            error_code="TOOL_EXECUTION_FAILED" if tool_result.get("ok") is not True else None,
            elapsed_ms=_elapsed_ms,
            **({"cycle_id": pilot_cycle_id, "stage": "TOOL_EXECUTION"} if local_pilot else {}),
        )
        if not _audit_result.get("ok"):
            logging.warning("[ACTION_AUDIT] event write failed: %s", _audit_result.get("error", "UNKNOWN"))
        goal_verification = tool_result.get("goal_verification")
        last_tool_result_data = {
            "tool_name": _tool_name,
            "ok": tool_result.get("ok"),
            "error": tool_result.get("error"),
            "error_code": tool_result.get("error_code"),
            "goal_verification": goal_verification,
            "audit_ok": _audit_result.get("ok") is True,
            "audit_event_id": _audit_result.get("event_id"),
            "tool_elapsed_ms": _elapsed_ms,
            "audit_decision": _audit_decision,
            "audit_permission": _audit_permission,
            "audit_reason": _audit_reason,
        }
        if isinstance(goal_verification, dict):
            _goal_status = goal_verification.get("status", "UNCERTAIN")
            _goal_reasons = ", ".join(goal_verification.get("reasons", []))
            content_text = (
                f"{content_text}\n[GOAL_VERIFICATION: {_goal_status}"
                + (f" — {_goal_reasons}" if _goal_reasons else "")
                + "]"
            )

        if append_to_context:
            if layer == "LOCAL":
                local_text = str(content_text)
                if len(local_text) > LOCAL_TOOL_RESULT_MAX_CHARS:
                    local_text = local_text[:LOCAL_TOOL_RESULT_MAX_CHARS] + (
                        "\n... [обрезано для LOCAL, слишком длинный результат]"
                    )
                working_messages.append({
                    "role": "user",
                    "content": (
                        f"[РЕЗУЛЬТАТ ИНСТРУМЕНТА]: {local_text}\n\n"
                        "Ответь пользователю на основе этого результата обычным текстом."
                    ),
                })
            else:
                api_text = str(content_text)
                if len(api_text) > API_TOOL_RESULT_EMERGENCY_MAX:
                    api_text = api_text[:API_TOOL_RESULT_EMERGENCY_MAX] + (
                        "\n... [АВАРИЙНАЯ ОБРЕЗКА: результат превысил 50K, передан частично]"
                    )
                working_messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": api_text,
                })
        return content_text

    if local_pilot:
        # Privacy-preserving append-only cycle. Each stage must be durable
        # before proceeding; absent evidence fails closed.
        import time as _pilot_time

        _cycle_started = _pilot_time.monotonic()
        _cycle_stage_events = []
        _cycle_tool_evidence = None

        def _record_cycle_stage(stage, outcome, error_code=None, *, tool_name="git_inspect",
                                decision="NOT_EVALUATED", permission="not_recorded",
                                reason="NOT_EVALUATED", elapsed_ms=None):
            audit = action_audit.record_tool_event(
                tool_name=tool_name,
                decision=decision,
                permission_source=permission,
                authorization_reason=reason,
                outcome=outcome,
                error_code=error_code,
                elapsed_ms=elapsed_ms,
                cycle_id=pilot_cycle_id,
                stage=stage,
            )
            if audit.get("ok") is not True or not audit.get("event_id"):
                logging.warning("[LOCAL_PILOT] audit failed at %s: %s", stage, audit.get("error"))
                return False
            _cycle_stage_events.append(audit["event_id"])
            return True

        def _pilot_stop(error, *, first_ms=None, final_ms=None):
            # Report a failed terminal state even if the caller rejects a
            # model response or policy pre-check before tool execution.
            _record_cycle_stage(
                "END", "FAILED", error_code=error,
                elapsed_ms=round((_pilot_time.monotonic() - _cycle_started) * 1000),
            )
            return False, {
                "error": error,
                "model_answer_suppressed": True,
                "local_pilot_evidence": {
                    "cycle_id": pilot_cycle_id,
                    "event_ids": list(_cycle_stage_events),
                    "audit_event_id": _cycle_tool_evidence,
                    "first_request_ms": first_ms,
                    "final_request_ms": final_ms,
                    "terminal": "FAILED",
                },
            }

        if not _record_cycle_stage("START", "SUCCESS"):
            return _pilot_stop("LOCAL_TOOL_PILOT_AUDIT_FAILED")
        _terminal_written = False
        try:
            _pilot_start = _pilot_time.monotonic()
            ok, first = controller_execute(route, working_messages, tools=tools_for_api)
            _first_ms = round((_pilot_time.monotonic() - _pilot_start) * 1000)
            if not _record_cycle_stage("MODEL_REQUEST", "SUCCESS" if ok else "FAILED",
                                       error_code=None if ok else "LOCAL_TOOL_PILOT_MODEL_FAILED",
                                       elapsed_ms=_first_ms):
                return _pilot_stop("LOCAL_TOOL_PILOT_AUDIT_FAILED", first_ms=_first_ms)
            if not ok or not isinstance(first, dict):
                failed, result = _pilot_stop("LOCAL_TOOL_PILOT_MODEL_FAILED", first_ms=_first_ms)
                if isinstance(first, dict):
                    code = first.get("provider_error_code") or first.get("error")
                    if isinstance(code, str) and code.isascii() and code.replace("_", "").isalnum() and len(code) <= 80:
                        result["provider_error_code"] = code
                return failed, result
            native_calls = first.get("tool_calls")
            if native_calls is None or native_calls == []:
                return _pilot_stop("LOCAL_TOOL_PILOT_NO_CALL", first_ms=_first_ms)
            if not isinstance(native_calls, list) or len(native_calls) != 1:
                return _pilot_stop("LOCAL_TOOL_PILOT_CALL_COUNT_REJECTED", first_ms=_first_ms)
            call = native_calls[0]
            if (not isinstance(call, dict) or not isinstance(call.get("function"), dict)
                    or not isinstance(call.get("id"), str) or not call["id"].strip()
                    or call.get("type", "function") != "function"):
                return _pilot_stop("LOCAL_TOOL_PILOT_INVALID_CALL", first_ms=_first_ms)
            fn = call["function"]
            if fn.get("name") not in allowed_tool_names:
                return _pilot_stop("LOCAL_TOOL_PILOT_UNAUTHORIZED_TOOL", first_ms=_first_ms)
            raw = fn.get("arguments")
            if not isinstance(raw, str) or len(raw) > 1024:
                return _pilot_stop("LOCAL_TOOL_PILOT_INVALID_ARGUMENTS", first_ms=_first_ms)
            try:
                params = json.loads(raw)
            except (ValueError, TypeError):
                return _pilot_stop("LOCAL_TOOL_PILOT_INVALID_ARGUMENTS", first_ms=_first_ms)
            if not isinstance(params, dict) or set(params) != {"operation"} or params["operation"] != pilot_operation:
                return _pilot_stop("LOCAL_TOOL_PILOT_INVALID_ARGUMENTS", first_ms=_first_ms)
            if not _record_cycle_stage("CALL_VALIDATED", "SUCCESS"):
                return _pilot_stop("LOCAL_TOOL_PILOT_AUDIT_FAILED", first_ms=_first_ms)

            # Preserve Owner Authority, Tool Bridge, Goal Verifier and Action Audit.
            content_text = _process_tool_call(call, 1, append_to_context=False)
            if (not last_tool_result_data or not last_tool_result_data.get("audit_ok")
                    or not last_tool_result_data.get("audit_event_id")):
                return _pilot_stop("LOCAL_TOOL_PILOT_AUDIT_FAILED", first_ms=_first_ms)
            _cycle_tool_evidence = last_tool_result_data["audit_event_id"]
            _cycle_stage_events.append(_cycle_tool_evidence)
            verified = last_tool_result_data.get("goal_verification")
            verified_ok = (
                last_tool_result_data.get("ok") is True
                and isinstance(verified, dict)
                and verified.get("status") == "PASS"
            )
            if not _record_cycle_stage(
                "VERIFICATION", "SUCCESS" if verified_ok else "FAILED",
                decision=last_tool_result_data["audit_decision"],
                permission=last_tool_result_data["audit_permission"],
                reason=last_tool_result_data["audit_reason"],
            ):
                return _pilot_stop("LOCAL_TOOL_PILOT_AUDIT_FAILED", first_ms=_first_ms)
            if not verified_ok:
                return _pilot_stop("LOCAL_TOOL_PILOT_UNVERIFIED", first_ms=_first_ms)

            # The verified read-only result is authoritative. Do not ask a
            # model to paraphrase it or allow a second tool proposal.
            result_text = str(content_text)
            if len(result_text) > LOCAL_TOOL_RESULT_MAX_CHARS:
                result_text = result_text[:LOCAL_TOOL_RESULT_MAX_CHARS] + "\n[результат сокращён]"
            final = {
                "answer": f"Проверенный результат git_inspect {pilot_operation}:\n" + result_text,
                "model": first.get("model", route.get("model")),
                "provider": first.get("provider", "local"),
                "time": first.get("time"),
                "tool_calls": None,
                "provider_error_code": None,
                "retryable": False,
            }
            _final_ms = 0  # No second model request.
            if not _record_cycle_stage("FINAL_RESPONSE", "SUCCESS"):
                return _pilot_stop("LOCAL_TOOL_PILOT_AUDIT_FAILED", first_ms=_first_ms, final_ms=_final_ms)
            if not _record_cycle_stage("END", "SUCCESS",
                                       elapsed_ms=round((_pilot_time.monotonic() - _cycle_started) * 1000)):
                return _pilot_stop("LOCAL_TOOL_PILOT_AUDIT_FAILED", first_ms=_first_ms, final_ms=_final_ms)

            _terminal_written = True
            final = dict(final)
            final["local_pilot_evidence"] = {
                "cycle_id": pilot_cycle_id,
                "event_ids": list(_cycle_stage_events),
                "audit_event_id": _cycle_tool_evidence,
                "goal_status": "PASS",
                "first_request_ms": _first_ms,
                "tool_elapsed_ms": last_tool_result_data["tool_elapsed_ms"],
                "final_request_ms": _final_ms,
                "model_request_count": 1,
                "token_metrics": first.get("token_metrics", {}),
                "response_mode": "verified_tool_result",
                "terminal": "SUCCESS",
            }
            return True, _guard_final_answer(final)
        except KeyboardInterrupt:
            if not _terminal_written:
                return _pilot_stop("LOCAL_GIT_PLAN_INTERRUPTED")
            raise

    for iteration in range(1, TOOL_BRIDGE_MAX_ITERATIONS + 1):
        logging.info(f"[TOOL_BRIDGE] iter {iteration}/{TOOL_BRIDGE_MAX_ITERATIONS} → calling model ({route.get('model', '?')})")

        ok, result = controller_execute(route, working_messages, tools=tools_for_api)

        if not ok:
            error = result.get("error", "")

            if error in EMPTY_ANSWER_ERRORS and last_tool_result is not None:
                # Модель "зависла" пустым ответом после результата инструмента.
                # Один принудительный довопрос с явной инструкцией.
                working_messages.append({
                    "role": "user",
                    "content": (
                        "Дай, пожалуйста, финальный текстовый ответ пользователю "
                        "на основе результата инструмента выше. Без вызова "
                        "инструментов, просто обычный текст."
                    ),
                })

                ok_retry, result_retry = controller_execute(
                    route, working_messages, tools=None
                )

                if ok_retry and (result_retry.get("answer") or "").strip():
                    return True, _guard_final_answer(_attach_moral_review(result_retry))

                # Даже принудительный довопрос не помог — отдаём
                # пользователю связный fallback вместо голой ошибки.
                fallback_text = (
                    "[СЫРОЙ ВЫВОД ИНСТРУМЕНТА — не обработан моделью]\n"
                    "Не удалось получить развёрнутый ответ модели, но "
                    "инструмент отработал. Результат последнего вызова:\n\n"
                    f"{last_tool_result}\n\n"
                    "[КОНЕЦ СЫРОГО ВЫВОДА ИНСТРУМЕНТА]"
                )
                return True, _guard_final_answer({
                    "answer": fallback_text,
                    "model": result.get("model", route.get("model")),
                    "provider": result.get("provider", "fallback"),
                    "time": result.get("time", 0.0),
                })

            return False, result

        if not result.get("tool_calls") and moral_review_meta is None:
            result, moral_review_meta, retry_context = _moral_core_review_response(
                route, working_messages, result, tools=tools_for_api
            )
            if retry_context is not None:
                working_messages = retry_context

        answer_text = result.get("answer", "") or ""

        if layer == "LOCAL":
            parsed = try_parse_local_tool_request(answer_text)
            if parsed is None:
                return True, _guard_final_answer(_attach_moral_review(result))
            tool_name, tool_arguments = parsed
            tool_calls = [{
                "id": f"local-{iteration}",
                "function": {
                    "name": tool_name,
                    "arguments": json.dumps(tool_arguments, ensure_ascii=False),
                },
            }]
            working_messages.append({
                "role": "assistant",
                "content": answer_text,
            })
        else:
            # API модели: сначала проверяем нативный tool_calls, затем fallback на XML парсинг
            if tool_bridge_has_calls(result):
                tool_calls = result.get("tool_calls") or []
            else:
                # Fallback: парсим XML <tool_call> из текста ответа
                xml_calls = try_parse_xml_tool_request(answer_text)
                if xml_calls:
                    # Эвристика: если есть существенный текст ПОМИМО XML —
                    # это финальный ответ, а не намеренный tool call.
                    # Предотвращает зацикливание Nemotron на XML в answer.
                    import re as _re
                    _text_without_xml = _re.sub(
                        r'<tool_call>.*?</tool_call>', '', answer_text, flags=_re.DOTALL
                    ).strip()
                    if len(_text_without_xml) > 100:
                        return True, _guard_final_answer(_attach_moral_review(result))
                    tool_calls = xml_calls
                else:
                    logging.info(f"[TOOL_BRIDGE] iter {iteration}: model returned text answer (no tool calls) → DONE")
                    return True, _guard_final_answer(_attach_moral_review(result))
            working_messages.append({
                "role": "assistant",
                "content": answer_text,
                "tool_calls": tool_calls,
            })

        for tool_call in tool_calls:
            last_tool_result = _process_tool_call(tool_call, iteration)


    # Лимит итераций исчерпан. Если последний инструмент дал результат,
    # даём модели последний шанс сформировать финальный ответ.
    if last_tool_result is not None:
        # Единый направляющий промпт для всех слоев (API, GEMINI, LOCAL)
        working_messages.append({
            "role": "user",
            "content": (
                "Лимит шагов анализа исчерпан. "
                "Сформируй итоговый ответ пользователю на основе всех полученных выше данных. "
                "Ответь обычным текстом, не пытайся вызывать новые инструменты."
            ),
        })

        ok_final, result_final = controller_execute(
            route, working_messages, tools=None
        )
        if ok_final and (result_final.get("answer") or "").strip():
            final_answer = result_final.get("answer", "")
            # Патч А: если модель снова вывела XML tool_call в финальном ответе,
            # выполняем его и даём ещё один шанс дать текстовый ответ
            xml_calls = try_parse_xml_tool_request(final_answer)
            if xml_calls:
                for extra_call in xml_calls[:1]:  # только первый вызов
                    extra_content = _process_tool_call(
                        extra_call, TOOL_BRIDGE_MAX_ITERATIONS + 1,
                        append_to_context=False,
                    )
                    if layer != "LOCAL" and len(str(extra_content)) > API_TOOL_RESULT_EMERGENCY_MAX:
                        extra_content = str(extra_content)[:API_TOOL_RESULT_EMERGENCY_MAX] + (
                            "\n... [АВАРИЙНАЯ ОБРЕЗКА: >50K]"
                        )
                    elif layer == "LOCAL" and len(str(extra_content)) > LOCAL_TOOL_RESULT_MAX_CHARS:
                        extra_content = str(extra_content)[:LOCAL_TOOL_RESULT_MAX_CHARS] + (
                            "\n... [обрезано]"
                        )
                    working_messages.append({
                        "role": "user",
                        "content": (
                            f"[РЕЗУЛЬТАТ ДОПОЛНИТЕЛЬНОГО ИНСТРУМЕНТА]: {extra_content}\n\n"
                            "Дай финальный текстовый ответ пользователю на основе всех результатов выше."
                        ),
                    })
                ok_extra, result_extra = controller_execute(
                    route, working_messages, tools=None
                )
                if ok_extra and (result_extra.get("answer") or "").strip():
                    return True, _guard_final_answer(_attach_moral_review(result_extra))
            return True, _guard_final_answer(_attach_moral_review(result_final))

        # Fallback: если модель не смогла дать связный ответ, отдаем результат последнего инструмента
        fallback_text = (
            "Достигнут лимит шагов анализа, но данные были получены. "
            "Результат последнего вызова инструмента:\n\n"
            f"{last_tool_result}"
        )
        return True, _guard_final_answer({
            "answer": fallback_text,
            "model": route.get("model", ""),
            "provider": "fallback",
            "layer": layer,
            "iterations_reached": True,
        })

    return False, {
        "error": "TOOL_BRIDGE_MAX_ITERATIONS_REACHED",
        "provider": "fallback",
        "model": route.get("model", ""),
        "time": 0.0,
    }



# ============================================================
# ============================================================
# [16] ЗАПУСК

# ============================================================


# ============================================================

def _local_git_dialog_operation(route, messages):
    """Conservative one-turn activation; no history or model-generated authority."""
    if route.get("layer") != "LOCAL" or route.get("model") != "qwen3":
        return None
    if not messages or messages[-1].get("role") != "user":
        return None
    content = messages[-1].get("content")
    if not isinstance(content, str):
        return None
    normalized = " ".join(content.casefold().split()).rstrip(".?!")
    if normalized in {
        "проверь состояние git-репозитория",
        "проверь статус git",
        "покажи статус git",
        "проверь состояние репозитория",
        "какое состояние git-репозитория",
        "покажи состояние репозитория",
        "check git status",
        "show git status",
    }:
        return "status"
    if normalized in {"покажи историю коммитов", "покажи последние коммиты", "show git log"}:
        return "log"
    if normalized in {"покажи незастейдженные изменения", "покажи изменения рабочего дерева", "show git diff"}:
        return "diff"
    if normalized in {"покажи последний коммит", "покажи текущий коммит", "show git head"}:
        return "show"
    return None


def _local_git_multistep_operations(route, messages):
    """Only the explicitly supported owner utterance activates this pilot."""
    if (ACTIVE_MODE != "conversation" or route.get("layer") != "LOCAL"
            or route.get("model") != "qwen3" or not messages
            or messages[-1].get("role") != "user"):
        return None
    content = messages[-1].get("content")
    if not isinstance(content, str):
        return None
    normalized = " ".join(content.casefold().split()).rstrip(".?!")
    if normalized == "проверь состояние репозитория, покажи последний коммит и историю изменений":
        return ("status", "show", "log")
    return None


def _run_local_git_multistep(route, messages):
    # Scope SIGINT to the active plan; preserve normal CLI shutdown elsewhere.
    import signal
    import threading
    if threading.current_thread() is not threading.main_thread():
        return _run_local_git_multistep_impl(route, messages)
    previous = signal.getsignal(signal.SIGINT)
    try:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        return _run_local_git_multistep_impl(route, messages)
    finally:
        signal.signal(signal.SIGINT, previous)


def _run_local_git_multistep_impl(route, messages):
    operations = _local_git_multistep_operations(route, messages)
    if operations is None:
        return False, {"error": "LOCAL_GIT_PLAN_NOT_AUTHORIZED"}
    goal = messages[-1]["content"]
    plan = planner.build_local_git_plan(goal, operations)
    phrases = {
        "status": "Проверь состояние репозитория",
        "show": "Покажи последний коммит",
        "log": "Покажи историю коммитов",
        "diff": "Покажи изменения рабочего дерева",
    }
    started = time.monotonic()
    task_id = None
    answers = []
    proofs = {}
    try:
        task_id = task_manager.create_task(
            goal, details="LOCAL_GIT_BOUNDED_V1", plan=plan
        )["id"]
        task_manager.start_task(task_id)

        def execute_step(step):
            operation = step["id"][4:]
            scoped = _local_status_context(messages[:-1] + [
                {"role": "user", "content": phrases[operation]}
            ])
            ok, result = run_with_tools(
                route, scoped, allowed_tool_names={"git_inspect"},
                enable_local_tool_pilot=True,
            )
            if not ok or not isinstance(result, dict):
                return {"ok": False, "error": (result.get("error") or "LOCAL_GIT_STEP_FAILED")
                        if isinstance(result, dict) else "LOCAL_GIT_STEP_FAILED"}
            proof = result.get("local_pilot_evidence", {})
            if (not isinstance(proof, dict) or proof.get("terminal") != "SUCCESS"
                    or proof.get("goal_status") != "PASS"
                    or not isinstance(proof.get("cycle_id"), str)
                    or not proof["cycle_id"]
                    or proof["cycle_id"] in proofs.values()
                    or not proof.get("audit_event_id")
                    or not isinstance(proof.get("event_ids"), list)
                    or len(proof["event_ids"]) != 7
                    or any(not isinstance(e, str) or not e for e in proof["event_ids"])
                    or len(set(proof["event_ids"])) != 7
                    or proof["audit_event_id"] not in proof["event_ids"]
                    or not isinstance(result.get("answer"), str)
                    or not result["answer"].startswith(
                        f"Проверенный результат git_inspect {operation}:\n")):
                return {"ok": False, "error": "LOCAL_GIT_STEP_EVIDENCE_MISSING"}
            proofs[step["id"]] = proof["cycle_id"]
            answers.append(result["answer"])
            return {"ok": True}

        def verify_step(step, outcome):
            cycle = proofs.get(step["id"])
            if not cycle:
                return {"status": "UNCERTAIN", "reason": "LOCAL_GIT_STEP_EVIDENCE_MISSING"}
            return {"status": "PASS", "evidence": {
                "AC1": {"passed": True, "evidence": "Goal Verifier PASS; cycle=" + cycle}
            }}

        def persist(event, current_plan, step, detail):
            task_manager.update_progress(
                task_id, plan=current_plan,
                checkpoint={"phase": event, "step_id": step["id"] if step else None,
                            "cycles": dict(proofs)},
            )

        report = execution_engine.run_multistep(
            goal, plan, execute_step, verify_step, persist=persist, max_safe_retries=0
        )
        if report.get("status") == "completed":
            task_manager.complete_task(task_id)
            return True, {
                "answer": execution_engine.format_report(report) + "\nID задачи: "
                          + task_id + "\n\n" + "\n\n".join(answers),
                "model": route["model"], "provider": "local",
                "time": time.monotonic() - started,
            }
        error = report.get("reason", "LOCAL_GIT_PLAN_PAUSED")
    except KeyboardInterrupt:
        error = "LOCAL_GIT_PLAN_INTERRUPTED"
    except Exception:
        error = "LOCAL_GIT_PLAN_PERSISTENCE_OR_EXECUTION_FAILED"
    if task_id:
        try:
            if task_manager.get_task(task_id).get("status") in {"pending", "active"}:
                task_manager.interrupt_task(task_id)
        except Exception:
            error = "LOCAL_GIT_PLAN_INTERRUPT_PERSISTENCE_FAILED"
    return False, {"error": error, "local_git_task_id": task_id,
                   "local_git_partial_answers": answers}


def _is_local_status_dialog(route, messages):
    return _local_git_dialog_operation(route, messages) is not None


def _local_status_context(messages):
    """Keep system rules and protected memory, not unrelated dialogue or recall."""
    scoped = []
    seen = set()
    for m in messages[:-1]:
        if m.get("role") != "system" or m.get("name") in {"chat_recall", "history_summary"}:
            continue
        content = m.get("content", "")
        if m.get("name") == "memory" and isinstance(content, str):
            content = context_manager._trim_memory_to_core(content, max_chars=0)
            m = {**m, "content": content}
        key = (m.get("name"), str(content))
        if key not in seen:
            seen.add(key)
            scoped.append(m)
    return scoped + [messages[-1]]


def _local_status_failure_message(result):
    error = result.get("error", "UNKNOWN")
    cause = result.get("provider_error_code")
    suffix = f" ({cause})" if cause else ""
    partial = result.get("local_git_partial_answers", [])
    message = f"⚠ Локальная проверка не завершена: {error}{suffix}. Модель не переключается."
    if partial:
        message += "\nПодтверждённые результаты отдельных операций:\n" + "\n\n".join(partial)
    if result.get("local_git_task_id"):
        message += "\nID задачи: " + result["local_git_task_id"]
    return message


def _execute_with_fallback_impl(task, initial_route, messages, max_attempts=3):
    """Выполняет запрос с автоматическим переключением на резервные модели при сбоях."""
    # Explicit current-turn read-only intent: no fallback or model switching.
    if _local_git_multistep_operations(initial_route, messages):
        return _run_local_git_multistep(initial_route, messages)
    if _is_local_status_dialog(initial_route, messages):
        return run_with_tools(
            initial_route, _local_status_context(messages),
            allowed_tool_names={"git_inspect"},
            enable_local_tool_pilot=True,
        )

    current_route = initial_route
    initial_layer = initial_route.get("layer") if isinstance(initial_route, dict) else None
    last_result = None
    _executed_calls = set()  # P0.1.2: сохраняется между fallback-попытками
    _denied_tools = set()    # P0.1.2b: сохраняется между fallback-попытками
    _tool_results = {}       # P0.1.2c: кэш фактических результатов вызовов

    for attempt in range(1, max_attempts + 1):
        if attempt > 1:
            current_route = controller_route(task)
            if not current_route:
                print("\n⚠ Нет доступных резервных моделей для продолжения.")
                break

            # A LOCAL route is a privacy choice. Never silently send the same
            # user request/history to an external provider after local failure.
            if initial_layer == "LOCAL" and current_route.get("layer") != "LOCAL":
                # controller_route() may have installed an AUTO cloud lock;
                # clear it so the next user request does not inherit that route.
                if state.get("model_lock_type") == "AUTO":
                    state["model_lock"] = None
                    state["model_lock_type"] = None
                    state["model_lock_layer"] = None
                print(
                    "\n⚠ Локальная модель недоступна. Внешний провайдер не вызван; "
                    "переключение нужно выбрать вручную."
                )
                return False, {
                    "error": "LOCAL_TO_REMOTE_FALLBACK_BLOCKED",
                    "initial_layer": "LOCAL",
                    "fallback_layer": current_route.get("layer"),
                }

        curr_model = current_route.get("model", "unknown")
        ok, result = run_with_tools(current_route, messages,
                                    _executed_calls=_executed_calls,
                                    _denied_tools=_denied_tools,
                                    _tool_results=_tool_results)

        if ok:
            return True, result

        last_result = result
        error = result.get("provider_error_code") or result.get("error", "Неизвестная ошибка")
        if error in {"SENSITIVE_DATA_BLOCKED", "PERSONAL_DATA_BLOCKED"}:
            # Never retry a privacy rejection against another external provider.
            return False, result
        _err_type = classify_error(error)
        if initial_layer == "LOCAL" and (
            state.get("model_lock_type") == "MANUAL"
            or _err_type == "TIMEOUT"
            or result.get("local_generation") is not None
            or result.get("error") in {"LOCAL_CONTEXT_BUDGET_EXCEEDED", "LOCAL_UNVERIFIED_TOOL_CLAIM", "LOCAL_GENERATION_LIMIT_REACHED"}
        ):
            print("\n⚠ Локальный запрос не завершён. Повтор не выполняется; выбор модели сохранён.")
            return False, result

        failed_model = result.get("model") or curr_model
        _f_stats = get_model_stats(failed_model)

        if _err_type == "RATE_LIMIT":
            _f_stats["cooldown_until"] = max(_f_stats.get("cooldown_until", 0), time.time() + MODEL_429_COOLDOWN)
            print(f"\n⚠ Достигнут доступный лимит модели {failed_model}. Переключаюсь на резерв...")
        else:
            _f_stats["cooldown_until"] = max(_f_stats.get("cooldown_until", 0), time.time() + 30)
            _f_stats["last_error"] = str(error)[:200]
            print(f"\n⚠ Сбой модели {failed_model} ({_err_type}). Переключаюсь на резерв...")

        if state.get("model_lock") == failed_model:
            state["model_lock"] = None
            state["model_lock_type"] = None
            state["model_lock_layer"] = None

    return False, (last_result or {"error": "ALL_FALLBACK_MODELS_FAILED"})

def execute_with_fallback(task, initial_route, messages, max_attempts=3):
    """Consume one consent for the full current-user request/fallback chain."""
    initial_layer = (
        initial_route.get("layer")
        if isinstance(initial_route, dict)
        else None
    )
    external_request = isinstance(initial_layer, str) and initial_layer != "LOCAL"
    personal_user_request = privacy_policy.contains_personal_user_input(messages)
    consent_until = state.get("cloud_sensitive_consent_until", 0)
    consent_active = (
        external_request
        and personal_user_request
        and isinstance(consent_until, (int, float))
        and not isinstance(consent_until, bool)
        and consent_until > time.monotonic()
    )
    if external_request and personal_user_request:
        # Consume even an expired/invalid grant; it can never authorize a later request.
        state.pop("cloud_sensitive_consent_until", None)

    token = _CLOUD_PERSONAL_CONSENT_ACTIVE.set(consent_active)
    try:
        return _execute_with_fallback_impl(
            task, initial_route, messages, max_attempts=max_attempts
        )
    finally:
        _CLOUD_PERSONAL_CONSENT_ACTIVE.reset(token)


# [21] TOOL CONTROLLER — TERMUX (shell execution)
# ============================================================
import subprocess

TOOL_ALLOWED_COMMANDS = (
    "ls", "pwd", "echo", "df", "free", "ps", "wc",
)

# Запрещённые символы для shell-команд (tool_shell, _classify_shell_call).
# shell-operators + control-characters (POSIX: \n — command separator).
FORBIDDEN_SHELL_CHARS = (
    ";", "&", "|", "`", "$", ">", "<",     # shell operators
    "\n", "\r", "\0", "\t", "\v", "\f",    # control characters
)


def truncate_output(text: str, max_lines: int = 60) -> str:
    """Обрезает длинный вывод команды до max_lines строк."""
    if not text:
        return text
    all_lines = text.split("\n")
    if len(all_lines) <= max_lines:
        return text
    shown = "\n".join(all_lines[:max_lines])
    hidden = len(all_lines) - max_lines
    return f"{shown}\n... ещё {hidden} строк(и) скрыто"


def get_command_hint(bad_command, allowed_commands):
    """Спрашивает модель, что пользователь, возможно, имел в виду,
    когда ввёл команду вне белого списка. Возвращает текст-подсказку
    (не выполняет ничего, только совет)."""
    allowed_list = ", ".join(allowed_commands)
    prompt = (
        f"Пользователь в Termux ввёл команду: '{bad_command}'. "
        f"Она не входит в разрешённый список: {allowed_list}. "
        f"Кратко (2-3 предложения, по-русски) предположи, что пользователь "
        f"хотел сделать, и если это похоже на опечатку в разрешённой команде - "
        f"подскажи правильный вариант. Если это не опечатка, а просто "
        f"неразрешённая операция - объясни, что этот инструмент её не поддерживает."
    )
    messages = [{"role": "user", "content": prompt}]

    ok, data = ask_model(PRIMARY_MODEL, messages)

    if not ok and data.get("error") == "429":
        for candidate in get_free_models():
            candidate_id = candidate.get("id") if isinstance(candidate, dict) else candidate
            if not candidate_id or candidate_id == PRIMARY_MODEL:
                continue
            ok, data = ask_model(candidate_id, messages)
            if ok:
                break

    if not ok:
        return None

    return data.get("answer", "").strip()


FILE_READING_CMDS = ("cat", "head", "tail", "grep", "stat")
SHELL_GATE_LOG = "SHELL_GATE"

def _extract_shell_paths(cmd_clean):
    """Кандидаты-пути (аудит #14b): токены с / или ~ — всегда;
    прочие не-флаги — только если существуют на filesystem (относительные тоже).
    Несуществующие без /~ путями НЕ считаются -> ветка WITHOUT_PATH."""
    import os as _os
    toks = cmd_clean.split()[1:]
    out = []
    for t in toks:
        if t.startswith("-"):
            continue
        if "/" in t or t.startswith("~"):
            out.append(t)
            continue
        try:
            if _os.path.exists(_os.path.realpath(_os.path.expanduser(t))):
                out.append(t)
        except Exception:
            pass
    return out

def _path_in_allowed_dirs(p):
    """Та же проверка, что в tool_read_file: realpath+expanduser + префикс FILES_ALLOWED_DIRS."""
    try:
        real = os.path.realpath(os.path.expanduser(p))
    except Exception:
        return False
    return _files_path_allowed(real)

def _shell_touches_secret(cmd: str) -> bool:
    """№20: True, если в shell-команде упоминается секретный файл.
    Проверка по тексту команды (полный путь в shell не раскрывается)."""
    low = cmd.lower()
    for marker in (".env", ".pem", ".key", "credential"):
        if marker in low:
            return True
    return False


def _classify_shell_call(cmd_clean):
    """Классификация model-initiated shell-вызова (аудит #14):
    REJECT / AUTO_OK / NEEDS_CONFIRM."""
    if "\n" in cmd_clean or "\r" in cmd_clean:
        return "REJECT", "MULTILINE_COMMAND_NOT_ALLOWED"
    for ch in FORBIDDEN_SHELL_CHARS:
        if ch in cmd_clean:
            return "REJECT", "SHELL_OPERATORS_NOT_ALLOWED"
    head = cmd_clean.split()[0] if cmd_clean.split() else ""
    paths = _extract_shell_paths(cmd_clean)
    if head in FILE_READING_CMDS:
        if paths and all(_path_in_allowed_dirs(p) for p in paths):
            return "AUTO_OK", "file-read inside allowed dirs"
        if paths:
            return "NEEDS_CONFIRM", "PATH_OUTSIDE_ALLOWED_DIRS: " + " ".join(paths)
        return "NEEDS_CONFIRM", "FILE_READING_WITHOUT_PATH"
    if head in TOOL_ALLOWED_COMMANDS and not paths:
        return "AUTO_OK", "safe whitelist command"
    return "NEEDS_CONFIRM", "COMMAND_NOT_IN_WHITELIST: " + head


def tool_shell(command: str, timeout: int = 15) -> dict:
    """Выполняет shell-команду только из белого списка. Возвращает
    {ok, result, error} — единый контракт для всех будущих инструментов."""
    cmd_clean = command.strip()
    cmd_head = cmd_clean.split()[0] if cmd_clean else ""
    if cmd_head not in TOOL_ALLOWED_COMMANDS:
        return {"ok": False, "result": None,
                "error": f"COMMAND_NOT_ALLOWED: '{cmd_head}'"}
    
    # Явная проверка однострочности (правило shell-безопасности).
    if "\n" in command or "\r" in command:
        return {"ok": False, "result": None,
                "error": "MULTILINE_COMMAND_NOT_ALLOWED"}

    # shell-operators и прочие control-символы.
    for forbidden_char in FORBIDDEN_SHELL_CHARS:
        if forbidden_char in cmd_clean:
            return {"ok": False, "result": None,
                    "error": "SHELL_OPERATORS_NOT_ALLOWED"}
    try:
        proc = subprocess.run(
            command, shell=True, timeout=timeout,
            capture_output=True, text=True
        )
        return {
            "ok": proc.returncode == 0,
            "result": truncate_output(proc.stdout.strip()),
            "error": proc.stderr.strip() if proc.returncode != 0 else None,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "result": None, "error": "TIMEOUT"}
    except Exception as e:
        return {"ok": False, "result": None, "error": f"EXCEPTION: {e}"}


TEST_WHITELIST = (
    "test_brain.py", "test_debounce.py", "test_log.py",
    "test_registry_contract.py", "test_retry.py", "test_tool_bridge.py",
    "test_verifier.py", "test_file_edit_real.py", "test_local_qwen3.py",
    "test_goal_verifier.py",
    "test_p3_2_4_semantic_guardrails.py",
    "test_p3_2_4_5_semantic_guard_safety.py",
    "test_project_context.py",
    "test_chat_recall_domains.py",
    "test_chat_system_domains.py",
    "test_tool_run_tests.py",
    "test_git_readonly.py",
    "test_autonomy_controller.py",
    "test_tool_bridge_autonomy.py",
    "test_p3_2_4_6_ingestion.py",
    "test_fact_frame_extractor.py",
    "test_local_embedding_provider.py",
    "test_p3_2_4_9_provider_integration.py",
)

ENV_SIGNATURES = (
    "ConnectionRefused", "ConnectionError", "ReadTimeout", "ConnectTimeout",
    "HTTP 429", "HTTPError", "OpenRouter HTTP", "LOCAL_SERVICE_UNAVAILABLE",
    "No endpoints found",
)


def _classify_test_fail(output: str) -> str:
    """Env vs code_fail — формализованная ручная матрица (аудиты №5-14)."""
    for sig in ENV_SIGNATURES:
        if sig in output:
            return "environment"
    return "code"


def tool_run_tests(params: dict) -> dict:
    """Test Runner (аудит №16): запуск whitelisted тест-файлов.
    scope=full (все whitelist) или targeted (один test=<имя>). JSON-контракт:
    per_test[{test, ok, rc, elapsed, tail}], env_fails, code_fails."""
    scope = (params.get("scope") or "full").strip().lower()
    test_file = (params.get("test") or "").strip()

    if scope == "targeted":
        if test_file not in TEST_WHITELIST:
            return {"ok": False, "result": None,
                    "error": f"UNKNOWN_TEST: {test_file or '(пусто)'} (whitelist только)"}
        to_run = [test_file]
    elif scope == "full":
        to_run = list(TEST_WHITELIST)
    else:
        return {"ok": False, "result": None, "error": f"BAD_SCOPE: {scope}"}

    per_test, env_fails, code_fails = [], [], []
    for tf in to_run:
        t0 = time.time()
        output = ""
        try:
            proc = subprocess.run(
                [sys.executable, tf],
                capture_output=True, text=True, timeout=180,
            )
            elapsed = round(time.time() - t0, 2)
            output = (proc.stdout or "") + (proc.stderr or "")
            ok = proc.returncode == 0
            tail = output[-200:]
            entry = {"test": tf, "ok": ok, "rc": proc.returncode,
                     "elapsed": elapsed, "tail": tail}
        except subprocess.TimeoutExpired:
            elapsed = round(time.time() - t0, 2)
            output = "TIMEOUT 180s"
            entry = {"test": tf, "ok": False, "rc": -1, "elapsed": elapsed,
                     "tail": output, "timeout": True}
        except Exception as e:
            elapsed = round(time.time() - t0, 2)
            output = f"SPAWN ERROR: {e}"
            entry = {"test": tf, "ok": False, "rc": -1, "elapsed": elapsed,
                     "tail": output}
        per_test.append(entry)
        if not entry["ok"]:
            # Classify only this test's output; never reuse a previous loop iteration.
            classification = _classify_test_fail(output)
            entry["classification"] = classification
            (env_fails if classification == "environment" else code_fails).append(
                {"test": tf, "signature": (entry.get("tail") or "")[:120]})

    failed = sum(1 for e in per_test if not e["ok"])
    return {"ok": failed == 0, "result": {
        "total": len(per_test), "passed": len(per_test) - failed,
        "failed": failed, "env_fails": env_fails, "code_fails": code_fails,
        "per_test": per_test,
    }, "error": None if failed == 0 else f"{failed} failed"}


def tool_notify_user(title: str, message: str) -> dict:
    """System notification via termux-notification (Termux:API).
    Audit #10 DEVICE_TOOLS. List-argv only (no shell), strip + cap 64/512."""
    try:
        title = (title or "").strip()
        message = (message or "").strip()
        if not title or not message:
            return {"ok": False, "result": None, "error": "EMPTY_TITLE_OR_MESSAGE"}
        title = title[:64]
        message = message[:512]
        if any(ord(c) < 32 and c not in "\n\t" for c in title + message):
            return {"ok": False, "result": None, "error": "CONTROL_CHARACTERS"}
        proc = subprocess.run(
            ["termux-notification", "--title", title, "--content", message],
            capture_output=True, text=True, timeout=10,
        )
        if proc.returncode != 0:
            return {"ok": False, "result": None, "error": f"NOTIFY_RC_{proc.returncode}"}
        return {"ok": True, "result": "notification sent", "error": None}
    except subprocess.TimeoutExpired:
        return {"ok": False, "result": None, "error": "TIMEOUT"}
    except FileNotFoundError:
        return {"ok": False, "result": None, "error": "TERMUX_API_CLI_MISSING"}
    except Exception as e:
        return {"ok": False, "result": None, "error": f"EXCEPTION: {e}"}


def _briefing_conf_get(key, default):
    """Чтение briefing.conf (key=value)."""
    try:
        for line in open("briefing.conf", encoding="utf-8"):
            line = line.strip()
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    return default


def _briefing_conf_set(key, value):
    """Запись/обновление key=value в briefing.conf (другие строки сохраняются)."""
    lines = []
    try:
        lines = open("briefing.conf", encoding="utf-8").read().splitlines()
    except Exception:
        pass
    out, found = [], False
    for line in lines:
        if line.strip().startswith(key + "="):
            out.append(f'{key}="{value}"')
            found = True
        else:
            out.append(line)
    if not found:
        out.append(f'{key}="{value}"')
    open("briefing.conf", "w", encoding="utf-8").write("\n".join(out) + "\n")


def tool_briefing_set(params: dict) -> dict:
    """Управление брифингом (аудит №13): mode/on/morning_from — запись в briefing.conf.
    Параметры (любая комбинация):
      action: on | off | mode-auto | mode-morning_evening | set-morning <час>"""
    action = (params.get("action") or "").strip().lower()
    if not action:
        return {"ok": False, "result": None, "error": "EMPTY_ACTION"}
    allowed = {"on", "off", "mode-auto", "mode-morning_evening", "set-morning"}
    if action not in allowed:
        return {"ok": False, "result": None,
                "error": f"UNKNOWN_ACTION: {action} (допустимо: {', '.join(sorted(allowed))})"}
    try:
        if action == "on":
            _briefing_conf_set("BRIEFING_ON", "on")
            return {"ok": True, "result": "Брифинг включён.", "error": None}
        if action == "off":
            _briefing_conf_set("BRIEFING_ON", "off")
            return {"ok": True, "result": "Брифинг выключен.", "error": None}
        if action == "mode-auto":
            _briefing_conf_set("BRIEFING_MODE", "auto")
            return {"ok": True, "result": "Режим: auto (утренний, окно с MORNING_FROM).", "error": None}
        if action == "mode-morning_evening":
            _briefing_conf_set("BRIEFING_MODE", "morning_evening")
            return {"ok": True, "result": "Режим: morning_evening (утро + вечер).", "error": None}
        if action == "set-morning":
            h = str(params.get("hour", "")).strip()
            if not h.isdigit() or not (0 <= int(h) <= 23):
                return {"ok": False, "result": None, "error": "BAD_HOUR"}
            _briefing_conf_set("MORNING_FROM", h)
            return {"ok": True, "result": f"Утренний брифинг начиная с {h}:00.", "error": None}
    except Exception as e:
        return {"ok": False, "result": None, "error": f"EXCEPTION: {e}"}


def tool_tts_speak(text: str) -> dict:
    """TTS via termux-tts-speak (Termux:API). List-argv only, strip + cap 512."""
    try:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "result": None, "error": "EMPTY_TEXT"}
        text = text[:512]
        if any(ord(c) < 32 and c not in "\n\t" for c in text):
            return {"ok": False, "result": None, "error": "CONTROL_CHARACTERS"}
        proc = subprocess.run(
            ["termux-tts-speak", text],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0:
            return {"ok": False, "result": None, "error": f"TTS_RC_{proc.returncode}"}
        return {"ok": True, "result": "speech finished", "error": None}
    except subprocess.TimeoutExpired:
        return {"ok": False, "result": None, "error": "TIMEOUT"}
    except FileNotFoundError:
        return {"ok": False, "result": None, "error": "TERMUX_API_CLI_MISSING"}
    except Exception as e:
        return {"ok": False, "result": None, "error": f"EXCEPTION: {e}"}


def tool_execute(tool_name: str, params: dict) -> dict:
    if not offline_mode.tool_allowed(tool_name):
        return {"ok": False, "result": None, "error": "OFFLINE_TOOL_BLOCKED"}
    _mm_status = module_manager.get_status(tool_name)
    if _mm_status == "disabled":
        return {"ok": False, "result": None,
                "error": f"MODULE_DISABLED: {tool_name}"}
    if _mm_status == "indeterminate":
        return {"ok": False, "result": None,
                "error": "MODULE_STATE_INDETERMINATE"}

    if tool_name == "publish_cpa_gadget":
        # Use the bridge shipped with this repository. Do not depend on a
        # separately installed ~/cpa_bot copy whose API may have drifted.
        bridge_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "cpa_brain_bridge.py",
        )
        if not os.path.isfile(bridge_path):
            return {
                "ok": False, "result": None,
                "error": f"CPA_BRIDGE_NOT_FOUND: {bridge_path}",
            }
        try:
            spec = importlib.util.spec_from_file_location(
                "personal_ai_brain_cpa_bridge", bridge_path
            )
            if spec is None or spec.loader is None:
                return {
                    "ok": False, "result": None,
                    "error": "CPA_BRIDGE_LOAD_ERROR",
                }
            bridge = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bridge)
            res = bridge.publish_cpa_gadget(
                product_url=params.get("product_url", ""),
                title=params.get("title", ""),
                description=params.get("description", ""),
                price=params.get("price", ""),
                image_url=params.get("image_url"),
                dry_run=True,  # Brain never publishes without a separate approved flow.
                confirm_publish=False,
            )
            post_text = res.get("post_text")
            return {
                "ok": res.get("ok", False),
                "result": res.get("result") or post_text,
                "post_text": post_text,
                "error": res.get("error"),
            }
        except Exception as err:
            return {
                "ok": False, "result": None,
                "error": f"CPA_BRIDGE_EXECUTION_ERROR: {str(err)}",
            }
    """Контракт tool-результата (аудит №17): делегирует в impl и
    добавляет tool/elapsed/error_type аддитивно."""
    import time as _t
    _t0 = _t.time()
    result = _tool_execute_impl(tool_name, params)
    try:
        result.setdefault("tool", tool_name)
        result.setdefault("elapsed", round(_t.time() - _t0, 3))
        if result.get("error"):
            if not result.get("error_type"):
                result["error_type"] = classify_error(result["error"])
            # Preserve the machine-readable root cause independently from
            # error classification: lower layers may already set error_type.
            if not result.get("error_code"):
                error_code = goal_verifier.extract_error_code(result["error"])
                if error_code:
                    result["error_code"] = error_code
        elif result.get("ok"):
            result["error_type"] = None
    except Exception:
        pass
    return result


def _tool_execute_impl(tool_name: str, params: dict) -> dict:
    # Native tools are dispatched locally. Only registered MCP tools may
    # reach the MCP bridge; otherwise local-only tools would be misrouted.
    _native_tools = {
        "shell", "read_file", "write_file", "file_edit", "file_search",
        "directory_list", "web_fetch", "read_pdf", "read_docx",
        "notify_user", "tts_speak", "briefing_set", "run_tests",
        "self_inspection", "memory_audit", "git_inspect",
        "tool_catalog", "propose_tool", "self_improvement_report", "record_answer_feedback", "solution_library", "module_improvement",
    }
    # Единая проверка безопасности через Registry (Native + MCP)
    sec_ok, sec_reason = REGISTRY.security_check(tool_name, params)
    if not sec_ok:
        return {"ok": False, "result": None, "error": sec_reason}

    if tool_name not in _native_tools:
        # Graceful degradation: проверяем жив ли MCP
        if not mcp_bridge.mcp_is_alive():
            # Пробуем перезапустить
            if not mcp_bridge.mcp_start():
                return {"ok": False, "result": None, "error": "MCP_SERVER_UNAVAILABLE"}
        result = mcp_bridge.mcp_call(tool_name, params)
        # Если MCP упал во время вызова — помечаем и возвращаем ошибку
        if not result.get("ok") and "not running" in str(result.get("content", "")):
            mcp_bridge.mcp_stop()  # очищаем мёртвый процесс
        # Конвертируем MCP-формат → Tool Bridge формат
        return {
            "ok": result.get("ok", False),
            "result": result.get("content", ""),
            "error": result.get("content", "") if not result.get("ok") else None,
        }
    """Единая точка входа для локальных Native-инструментов."""
    if tool_name == "tool_catalog":
        return {"ok": True, "result": phase4_tool_catalog.build_tool_catalog(REGISTRY), "error": None}
    if tool_name == "propose_tool":
        try:
            proposal = phase4_tool_proposals.create_tool_proposal(
                name=params.get("name"),
                purpose=params.get("purpose"),
                capability=params.get("capability"),
                risk=params.get("risk"),
                execution_scope=params.get("execution_scope"),
                required_permissions=params.get("required_permissions"),
                constraints=params.get("constraints"),
                acceptance_tests=params.get("acceptance_tests"),
            )
            if TOOL_PROPOSAL_MANAGER is None:
                return {"ok": False, "result": None, "error": "PROPOSAL_STORE_UNAVAILABLE"}
            record = TOOL_PROPOSAL_MANAGER.create(proposal)
            return {
                "ok": True,
                "result": {
                    "proposal": proposal,
                    "proposal_record": record,
                    "inert_code_draft": phase4_tool_proposals.render_python_stub(proposal),
                },
                "error": None,
            }
        except (TypeError, ValueError, OSError) as error:
            return {"ok": False, "result": None, "error": f"INVALID_OR_UNPERSISTED_TOOL_PROPOSAL: {error}"}
    if tool_name == "git_inspect":
        return git_readonly.inspect_repo(params)
    if tool_name == "memory_audit":
        return audit_memory()
    if tool_name == "run_tests":
        return tool_run_tests(params)
    if tool_name == "notify_user":
        return tool_notify_user(params.get("title", ""), params.get("message", ""))
    if tool_name == "briefing_set":
        return tool_briefing_set(params)
    if tool_name == "tts_speak":
        return tool_tts_speak(params.get("text", ""))
    if tool_name == "shell":
        return tool_shell(params.get("command", ""))
    if tool_name == "read_file":
        return tool_read_file(
            params.get("path", ""),
            start_line=params.get("start_line"),
            end_line=params.get("end_line"),
        )
    if tool_name == "write_file":
        return tool_write_file(params.get("path", ""), params.get("content", ""))
    if tool_name == "directory_list":
        return tool_directory_list(params.get("path", ""))
    if tool_name == "file_search":
        return tool_file_search(
            params.get("query", ""),
            params.get("path", "")
        )
    if tool_name == "file_edit":
        return tool_file_edit(
            params.get("path", ""),
            params.get("old_text", ""),
            params.get("new_text", ""),
            test=params.get("test")
        )
    if tool_name == "web_fetch":
        return tool_web_fetch(params.get("url", ""), params.get("max_chars", 15000))

    if tool_name == "read_pdf":
        return tool_read_pdf(params.get("path", ""))
    if tool_name == "read_docx":
        return tool_read_docx(params.get("path", ""))
    if tool_name == "self_inspection":
        return self_inspection.collect()
    if tool_name == "self_improvement_report":
        try:
            from self_improvement import collect_diagnostics
            from self_improvement.commands import build_quality_report
            report = collect_diagnostics(registry=REGISTRY)
            try:
                report["quality"] = build_quality_report(MEMORY_FILE)
            except Exception as quality_error:
                report["quality"] = {
                    "status": "UNKNOWN",
                    "error": "QUALITY_HISTORY_UNAVAILABLE: " + type(quality_error).__name__,
                }
            return {"ok": True, "result": report, "error": None}
        except Exception as error:
            return {"ok": False, "result": None, "error": "SELF_IMPROVEMENT_DIAGNOSTICS_FAILED: " + type(error).__name__}
    if tool_name == "record_answer_feedback":
        try:
            from self_improvement.commands import record_answer_feedback
            record = record_answer_feedback(
                MEMORY_FILE,
                params.get("category"),
                params.get("outcome"),
                params.get("evidence_code", ""),
            )
            return {"ok": True, "result": record, "error": None}
        except (TypeError, ValueError, OSError) as error:
            return {"ok": False, "result": None, "error": "ANSWER_FEEDBACK_NOT_RECORDED: " + str(error)}
    if tool_name == "solution_library":
        try:
            from self_improvement.commands import manage_solution_library
            operation = params.get("operation")
            library_params = {key: value for key, value in params.items() if key != "operation"}
            result = manage_solution_library(MEMORY_FILE, operation, library_params)
            return {"ok": True, "result": result, "error": None}
        except (TypeError, ValueError, OSError) as error:
            return {"ok": False, "result": None, "error": "SOLUTION_LIBRARY_OPERATION_FAILED: " + str(error)}
    if tool_name == "module_improvement":
        try:
            from self_improvement.commands import manage_module_improvements
            operation = params.get("operation")
            proposal_params = {key: value for key, value in params.items() if key != "operation"}
            result = manage_module_improvements(MEMORY_FILE, operation, proposal_params)
            return {"ok": True, "result": result, "error": None}
        except (TypeError, ValueError, OSError) as error:
            return {"ok": False, "result": None, "error": "MODULE_IMPROVEMENT_OPERATION_FAILED: " + str(error)}
    return {"ok": False, "result": None, "error": f"UNKNOWN_TOOL: {tool_name}"}
# ============================================================

# ============================================================
# [22] TOOL CONTROLLER — FILES (read-only, уровень B)
# ============================================================
FILES_ALLOWED_DIRS = (
    "/data/data/com.termux/files/home/personal_ai_brain",
    "/storage/emulated/0/Download",
    "/storage/emulated/0/Documents",
    "/storage/emulated/0/\u043c\u043e\u0434\u0435\u043b\u0438",
)

FILES_MAX_CHARS = 20000

# === SECRETS_DENYLIST (№20): файлы с секретами не читаются/не пишутся никогда.
# Матчится по ПОЛНОМУ пути (realpath) — обход через ~/ или ./ невозможен.
SECRETS_DENY_BASENAMES = (".env", ".pem")
SECRETS_DENY_SUBSTRINGS = ("credential",)
SECRETS_DENY_SUFFIXES = (".key",)


def _is_secret_path(real_path: str) -> bool:
    base = os.path.basename(real_path)
    if base in SECRETS_DENY_BASENAMES or base.startswith(".env"):
        return True
    low = base.lower()
    if any(s in low for s in SECRETS_DENY_SUBSTRINGS):
        return True
    if any(low.endswith(sfx) for sfx in SECRETS_DENY_SUFFIXES):
        return True
    return False


def _files_path_allowed(real_path: str) -> bool:
    """Containment-проверка (аудит #15 PATH_SPOOF) + denylist секретов (№20)."""
    if _is_secret_path(real_path):
        return False
    return any(
        real_path == allowed or real_path.startswith(allowed + os.sep)
        for allowed in FILES_ALLOWED_DIRS
    )


def tool_read_file(path: str, start_line=None, end_line=None) -> dict:
    """Читает файл только из разрешённых директорий (FILES_ALLOWED_DIRS).
    Поддерживает необязательный диапазон строк start_line..end_line (1-based, включительно)."""
    try:
        real_path = os.path.realpath(os.path.expanduser(path))
    except Exception as e:
        return {"ok": False, "result": None, "error": f"BAD_PATH: {e}"}

    if not _files_path_allowed(real_path):
        return {"ok": False, "result": None,
                "error": f"PATH_NOT_ALLOWED: '{real_path}'"}

    if not os.path.isfile(real_path):
        return {"ok": False, "result": None,
                "error": f"NOT_A_FILE: '{real_path}'"}

    # Чтение диапазона строк
    if start_line is not None or end_line is not None:
        try:
            s = int(start_line) if start_line is not None else 1
            e = int(end_line) if end_line is not None else None
            if s < 1:
                s = 1
            if e is not None and e < s:
                return {"ok": False, "result": None,
                        "error": f"INVALID_RANGE: end_line ({e}) < start_line ({s})"}
            with open(real_path, "r", encoding="utf-8", errors="replace") as f:
                lines_out = []
                for i, line in enumerate(f, 1):
                    if i < s:
                        continue
                    if e is not None and i > e:
                        break
                    lines_out.append(line)
            content = "".join(lines_out)
            if not content:
                return {"ok": False, "result": None,
                        "error": f"EMPTY_RANGE: no lines in range {s}-{e}"}
            header = f"[Строки {s}-{e} из файла {os.path.basename(real_path)}]\n"
            return {"ok": True, "result": header + content, "error": None}
        except ValueError as ve:
            return {"ok": False, "result": None, "error": f"INVALID_LINE_PARAM: {ve}"}
        except Exception as ex:
            return {"ok": False, "result": None, "error": f"READ_ERROR: {ex}"}

    # Полное чтение (без диапазона) — прежнее поведение
    try:
        with open(real_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(FILES_MAX_CHARS + 1)
    except Exception as e:
        return {"ok": False, "result": None, "error": f"READ_ERROR: {e}"}

    if len(content) > FILES_MAX_CHARS:
        content = content[:FILES_MAX_CHARS] + "\n... файл обрезан, превышен лимит символов"

    return {"ok": True, "result": content, "error": None}


FILES_MAX_WRITE_CHARS = 20000

def tool_write_file(path: str, content: str) -> dict:
    """Создаёт НОВЫЙ файл в разрешённых директориях. Если файл уже
    существует — отказ (перезапись не поддерживается этим инструментом)."""
    if content is None or len(content) > FILES_MAX_WRITE_CHARS:
        return {"ok": False, "result": None,
                "error": f"CONTENT_TOO_LARGE: max {FILES_MAX_WRITE_CHARS} chars"}

    try:
        real_path = os.path.realpath(os.path.expanduser(path))
    except Exception as e:
        return {"ok": False, "result": None, "error": f"BAD_PATH: {e}"}

    if not _files_path_allowed(real_path):
        return {"ok": False, "result": None,
                "error": f"PATH_NOT_ALLOWED: '{real_path}'"}

    if os.path.exists(real_path):
        return {"ok": False, "result": None,
                "error": f"FILE_ALREADY_EXISTS: '{real_path}' (\u043f\u0435\u0440\u0435\u0437\u0430\u043f\u0438\u0441\u044c \u0437\u0430\u043f\u0440\u0435\u0449\u0435\u043d\u0430 \u044d\u0442\u0438\u043c \u0438\u043d\u0441\u0442\u0440\u0443\u043c\u0435\u043d\u0442\u043e\u043c)"}

    try:
        os.makedirs(os.path.dirname(real_path), exist_ok=True)
        with open(real_path, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        return {"ok": False, "result": None, "error": f"WRITE_ERROR: {e}"}

    return {"ok": True, "result": f"\u0424\u0430\u0439\u043b \u0441\u043e\u0437\u0434\u0430\u043d: {real_path}", "error": None}


# ============================================================
# [23] TOOL CONTROLLER — FILE SEARCH / EDIT / DIRECTORY
# ============================================================

FILES_MAX_SEARCH_RESULTS = 100
FILES_MAX_EDIT_CHARS = 20000


def tool_web_fetch(url: str, max_chars: int = 15000) -> dict:
    if offline_mode.is_enabled():
        return {"ok": False, "result": None, "error": "OFFLINE_REMOTE_BLOCKED"}
    """Получает текстовое содержимое веб-страницы. Безопасность: только http/https, блокировка приватных IP."""
    import re as _re
    from urllib.parse import urlparse

    if not url:
        return {"ok": False, "result": None, "error": "EMPTY_URL"}

    try:
        parsed = urlparse(url)
    except Exception:
        return {"ok": False, "result": None, "error": "INVALID_URL"}

    if parsed.scheme not in ("http", "https"):
        return {"ok": False, "result": None, "error": f"SCHEME_NOT_ALLOWED: '{parsed.scheme}'"}

    hostname = parsed.hostname or ""
    # Блокировка приватных IP и localhost
    private_patterns = [
        r"^localhost$", r"^127\.", r"^10\.", r"^172\.(1[6-9]|2\d|3[01])\.",
        r"^192\.168\.", r"^0\.", r"^::1$", r"^fc", r"^fd", r"^fe80:",
    ]
    for pat in private_patterns:
        if _re.match(pat, hostname, _re.IGNORECASE):
            return {"ok": False, "result": None, "error": f"PRIVATE_HOST_BLOCKED: '{hostname}'"}

    try:
        resp = requests.get(
            url,
            timeout=15,
            headers={"User-Agent": "PersonalAIBrain/4.4 (Termux)"},
            allow_redirects=True,
        )
        resp.raise_for_status()
    except requests.Timeout:
        return {"ok": False, "result": None, "error": "TIMEOUT"}
    except requests.ConnectionError:
        return {"ok": False, "result": None, "error": "CONNECTION_ERROR"}
    except requests.HTTPError as e:
        return {"ok": False, "result": None, "error": f"HTTP_{e.response.status_code}"}
    except Exception as e:
        return {"ok": False, "result": None, "error": f"FETCH_ERROR: {e}"}

    content_type = resp.headers.get("Content-Type", "")
    if "text/html" in content_type:
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                tag.decompose()
            text = soup.get_text(separator="\n", strip=True)
        except ImportError:
            text = _re.sub(r"<[^>]+>", "", resp.text)
    else:
        text = resp.text

    # Нормализация пробелов
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text = "\n".join(lines)

    if len(text) > max_chars:
        text = text[:max_chars] + "\n... [TRUNCATED]"

    return {"ok": True, "result": text, "error": None}


def tool_directory_list(path: str) -> dict:
    """Показывает содержимое разрешённой директории."""
    try:
        real_path = os.path.realpath(os.path.expanduser(path))
    except Exception as e:
        return {"ok": False, "result": None, "error": f"BAD_PATH: {e}"}

    if not any(
        real_path == allowed or real_path.startswith(allowed + os.sep)
        for allowed in FILES_ALLOWED_DIRS
    ):
        return {
            "ok": False,
            "result": None,
            "error": f"PATH_NOT_ALLOWED: '{real_path}'"
        }

    if not os.path.isdir(real_path):
        return {
            "ok": False,
            "result": None,
            "error": f"NOT_A_DIRECTORY: '{real_path}'"
        }

    try:
        entries = []
        for entry in sorted(os.scandir(real_path), key=lambda e: e.name.lower()):
            prefix = "[DIR] " if entry.is_dir() else "[FILE]"
            entries.append(f"{prefix} {entry.name}")

        if not entries:
            result = "(директория пуста)"
        else:
            result = "\n".join(entries)

        return {"ok": True, "result": result, "error": None}

    except Exception as e:
        return {
            "ok": False,
            "result": None,
            "error": f"DIRECTORY_LIST_ERROR: {e}"
        }


def tool_file_search(query: str, path: str) -> dict:
    """Ищет текст в файле или рекурсивно в разрешённой директории."""
    if not query:
        return {"ok": False, "result": None, "error": "EMPTY_QUERY"}

    try:
        real_path = os.path.realpath(os.path.expanduser(path))
    except Exception as e:
        return {"ok": False, "result": None, "error": f"BAD_PATH: {e}"}

    if not any(
        real_path == allowed or real_path.startswith(allowed + os.sep)
        for allowed in FILES_ALLOWED_DIRS
    ):
        return {
            "ok": False,
            "result": None,
            "error": f"PATH_NOT_ALLOWED: '{real_path}'"
        }

    if not os.path.exists(real_path):
        return {
            "ok": False,
            "result": None,
            "error": f"PATH_NOT_FOUND: '{real_path}'"
        }

    files_to_search = []

    if os.path.isfile(real_path):
        files_to_search.append(real_path)
    elif os.path.isdir(real_path):
        for root, dirs, files in os.walk(real_path):
            dirs[:] = [
                d for d in dirs
                if d not in {".git", "__pycache__", ".venv", "venv", "node_modules", ".backups", "backups_golden", ".diag_tmp"}
            ]
            for name in files:
                files_to_search.append(os.path.join(root, name))

    results = []

    for file_path in files_to_search:
        if len(results) >= FILES_MAX_SEARCH_RESULTS:
            break

        try:
            with open(
                file_path,
                "r",
                encoding="utf-8",
                errors="replace"
            ) as f:
                for line_no, line in enumerate(f, 1):
                    if query.lower() in line.lower():
                        results.append(
                            f"{file_path}:{line_no}: {line.rstrip()}"
                        )

                        if len(results) >= FILES_MAX_SEARCH_RESULTS:
                            break

        except (OSError, UnicodeError):
            continue

    if not results:
        return {
            "ok": True,
            "result": f"Совпадений не найдено: {query}",
            "error": None
        }

    result = "\n".join(results)

    if len(result) > FILES_MAX_CHARS:
        result = (
            result[:FILES_MAX_CHARS]
            + "\n... результаты обрезаны"
        )

    return {
        "ok": True,
        "result": result,
        "error": None
    }


def tool_file_edit(path: str, old_text: str, new_text: str, test: str = None) -> dict:
    """Точечно изменяет существующий файл только при одном совпадении."""
    if not old_text:
        return {
            "ok": False,
            "result": None,
            "error": "EMPTY_OLD_TEXT"
        }

    if len(new_text) > FILES_MAX_EDIT_CHARS:
        return {
            "ok": False,
            "result": None,
            "error": f"NEW_TEXT_TOO_LARGE: max {FILES_MAX_EDIT_CHARS} chars"
        }

    try:
        real_path = os.path.realpath(os.path.expanduser(path))
    except Exception as e:
        return {
            "ok": False,
            "result": None,
            "error": f"BAD_PATH: {e}"
        }

    if not any(
        real_path == allowed or real_path.startswith(allowed + os.sep)
        for allowed in FILES_ALLOWED_DIRS
    ):
        return {
            "ok": False,
            "result": None,
            "error": f"PATH_NOT_ALLOWED: '{real_path}'"
        }

    if not os.path.isfile(real_path):
        return {
            "ok": False,
            "result": None,
            "error": f"NOT_A_FILE: '{real_path}'"
        }

    try:
        with open(
            real_path,
            "r",
            encoding="utf-8",
            errors="replace"
        ) as f:
            content = f.read()
    except Exception as e:
        return {
            "ok": False,
            "result": None,
            "error": f"READ_ERROR: {e}"
        }

    count = content.count(old_text)

    if count != 1:
        return {
            "ok": False,
            "result": None,
            "error": (
                f"EDIT_REQUIRES_EXACTLY_ONE_MATCH: найдено {count}"
            )
        }

    new_content = content.replace(old_text, new_text, 1)

    if len(new_content) > FILES_MAX_EDIT_CHARS * 2:
        return {
            "ok": False,
            "result": None,
            "error": "EDITED_FILE_TOO_LARGE"
        }

    # BACKUP: постоянная копия перед изменением
    try:
        backup_dir = os.path.join(
            os.path.dirname(os.path.realpath(__file__)),
            ".backups"
        )
        os.makedirs(backup_dir, exist_ok=True)

        base_name = os.path.basename(real_path)
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        backup_path = os.path.join(
            backup_dir,
            f"{base_name}.bak_{timestamp}"
        )

        import shutil
        shutil.copy2(real_path, backup_path)
    except Exception as e:
        return {
            "ok": False,
            "result": None,
            "error": f"BACKUP_ERROR: {e}"
        }

    try:
        with open(real_path, "w", encoding="utf-8") as f:
            f.write(new_content)
    except Exception as e:
        return {
            "ok": False,
            "result": None,
            "error": f"WRITE_ERROR: {e}"
        }

    # VERIFIER v2: diff + py_compile + targeted test
    verifier_result = verifier.verify_file_edit(
        real_path,
        content,
        new_content,
        test_name=test,
        test_runner=tool_run_tests
    )

    if verifier_result.get("rollback"):
        return {
            "ok": False,
            "result": None,
            "error": f"VERIFIER_PY_COMPILE_FAILED: {verifier_result.get('errors')}",
            "verifier": verifier_result
        }

    if verifier_result.get("ok") is False:
        return {
            "ok": False,
            "result": None,
            "error": f"VERIFIER_FAILED: {verifier_result.get('errors')}",
            "verifier": verifier_result
        }

    verified_mark = " VERIFIED" if real_path.endswith(".py") else ""
    return {
        "ok": True,
        "result": (
            f"Файл изменён: {real_path}. "
            f"Заменено совпадение: 1{verified_mark}"
        ),
        "error": None,
        "verifier": verifier_result
    }


# ============================================================
# [24] TOOL CONTROLLER — DOCUMENTS (read-only, PDF, DOCX)
# ============================================================

def _check_allowed_path(path: str):
    """\u041e\u0431\u0449\u0430\u044f \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u043f\u0443\u0442\u0438 \u0447\u0435\u0440\u0435\u0437 whitelist. \u0412\u043e\u0437\u0432\u0440\u0430\u0449\u0430\u0435\u0442 (real_path, error) - error is None if OK."""
    try:
        real_path = os.path.realpath(os.path.expanduser(path))
    except Exception as e:
        return None, f"BAD_PATH: {e}"
    if not _files_path_allowed(real_path):
        return None, f"PATH_NOT_ALLOWED: '{real_path}'"
    if not os.path.isfile(real_path):
        return None, f"NOT_A_FILE: '{real_path}'"
    return real_path, None


def tool_read_pdf(path: str) -> dict:
    """\u0418\u0437\u0432\u043b\u0435\u043a\u0430\u0435\u0442 \u0442\u0435\u043a\u0441\u0442 \u0438\u0437 PDF \u0432 \u0440\u0430\u0437\u0440\u0435\u0448\u0451\u043d\u043d\u044b\u0445 \u0434\u0438\u0440\u0435\u043a\u0442\u043e\u0440\u0438\u044f\u0445."""
    real_path, err = _check_allowed_path(path)
    if err:
        return {"ok": False, "result": None, "error": err}
    try:
        from pypdf import PdfReader
        reader = PdfReader(real_path)
        text_parts = []
        for page in reader.pages:
            text_parts.append(page.extract_text() or "")
        content = "\n".join(text_parts).strip()
    except Exception as e:
        return {"ok": False, "result": None, "error": f"PDF_READ_ERROR: {e}"}

    if not content:
        return {"ok": False, "result": None, "error": "NO_TEXT_EXTRACTED (\u0432\u043e\u0437\u043c\u043e\u0436\u043d\u043e \u0441\u043a\u0430\u043d\u0438\u0440\u043e\u0432\u0430\u043d\u043d\u044b\u0439 PDF \u0431\u0435\u0437 \u0442\u0435\u043a\u0441\u0442\u043e\u0432\u043e\u0433\u043e \u0441\u043b\u043e\u044f)"}

    if len(content) > FILES_MAX_CHARS:
        content = content[:FILES_MAX_CHARS] + "\n... \u0442\u0435\u043a\u0441\u0442 \u043e\u0431\u0440\u0435\u0437\u0430\u043d, \u043f\u0440\u0435\u0432\u044b\u0448\u0435\u043d \u043b\u0438\u043c\u0438\u0442 \u0441\u0438\u043c\u0432\u043e\u043b\u043e\u0432"

    return {"ok": True, "result": content, "error": None}


def tool_read_docx(path: str) -> dict:
    """\u0418\u0437\u0432\u043b\u0435\u043a\u0430\u0435\u0442 \u0442\u0435\u043a\u0441\u0442 \u0438\u0437 DOCX \u0432 \u0440\u0430\u0437\u0440\u0435\u0448\u0451\u043d\u043d\u044b\u0445 \u0434\u0438\u0440\u0435\u043a\u0442\u043e\u0440\u0438\u044f\u0445."""
    real_path, err = _check_allowed_path(path)
    if err:
        return {"ok": False, "result": None, "error": err}
    try:
        import docx
        doc = docx.Document(real_path)
        content = "\n".join(p.text for p in doc.paragraphs).strip()
    except Exception as e:
        return {"ok": False, "result": None, "error": f"DOCX_READ_ERROR: {e}"}

    if not content:
        return {"ok": False, "result": None, "error": "NO_TEXT_EXTRACTED"}

    if len(content) > FILES_MAX_CHARS:
        content = content[:FILES_MAX_CHARS] + "\n... \u0442\u0435\u043a\u0441\u0442 \u043e\u0431\u0440\u0435\u0437\u0430\u043d, \u043f\u0440\u0435\u0432\u044b\u0448\u0435\u043d \u043b\u0438\u043c\u0438\u0442 \u0441\u0438\u043c\u0432\u043e\u043b\u043e\u0432"

    return {"ok": True, "result": content, "error": None}
# ============================================================
# ============================================================

if __name__ == "__main__":

    main()
