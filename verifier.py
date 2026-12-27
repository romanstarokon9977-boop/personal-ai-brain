"""
Verifier — модуль проверки качества сгенерированного кода.

Проверяет:
- синтаксис Python (ast.parse)
- возможность импорта (без выполнения __main__)
- базовые эвристики (дубли, размер)

Возвращает детальный отчёт об ошибках и предупреждениях.
"""

import ast
import math
import difflib
import re
import tempfile
import importlib.util
import sys
import os
import time as _time
from typing import Dict, List, Optional


# ============================================================
# ИЗВЛЕЧЕНИЕ КОДА ИЗ ОТВЕТА МОДЕЛИ
# ============================================================

def extract_python_blocks(text: str) -> List[str]:
    """
    Извлекает все блоки ```python ... ``` из текста.
    Если блоков нет — возвращает весь текст как один блок.
    """
    if not text:
        return []

    pattern = r"```python\s*(.*?)\s*```"
    matches = re.findall(pattern, text, re.DOTALL | re.IGNORECASE)

    if matches:
        return [m.strip() for m in matches if m.strip()]

    # Если нет markdown-блоков, пробуем найти любой блок кода
    pattern2 = r"```\s*(.*?)\s*```"
    matches2 = re.findall(pattern2, text, re.DOTALL)

    if matches2:
        return [m.strip() for m in matches2 if m.strip()]

    # Возвращаем весь текст как есть
    return [text.strip()] if text.strip() else []


# ============================================================
# ПРОВЕРКА СИНТАКСИСА
# ============================================================

def check_syntax(code: str) -> Dict:
    """
    Проверяет синтаксис Python-кода через ast.parse.

    Returns:
        {"ok": bool, "errors": [...], "line": int или None}
    """
    try:
        ast.parse(code)
        return {"ok": True, "errors": [], "line": None}
    except SyntaxError as e:
        return {
            "ok": False,
            "errors": [f"SyntaxError на строке {e.lineno}: {e.msg}"],
            "line": e.lineno
        }
    except Exception as e:
        return {
            "ok": False,
            "errors": [f"Ошибка разбора: {str(e)}"],
            "line": None
        }


# ============================================================
# СТАТИЧЕСКИЙ АНАЛИЗ: поиск неопределённых переменных
# ============================================================

def check_undefined_variables(code: str) -> Dict:
    """
    Статический анализ через AST для обнаружения использования
    неопределённых переменных (NameError).
    
    Это базовая проверка: находит обращения к именам, которые
    не определены в текущей области видимости.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {"ok": True, "errors": []}  # синтаксис проверяется отдельно
    
    errors = []
    
    class NameChecker(ast.NodeVisitor):
        def __init__(self):
            self.defined_names = set()
            self.used_names = []
            
        def visit_FunctionDef(self, node):
            self.defined_names.add(node.name)
            for arg in node.args.args:
                self.defined_names.add(arg.arg)
            self.generic_visit(node)
            
        def visit_ClassDef(self, node):
            self.defined_names.add(node.name)
            self.generic_visit(node)
            
        def visit_Name(self, node):
            if isinstance(node.ctx, ast.Load):
                self.used_names.append((node.id, node.lineno))
            elif isinstance(node.ctx, ast.Store):
                self.defined_names.add(node.id)
            self.generic_visit(node)
            
        def visit_ExceptHandler(self, node):
            # except ValueError as ve: — переменная "ve" определяется здесь
            if node.name:
                self.defined_names.add(node.name)
            self.generic_visit(node)
            
        def visit_ExceptHandler(self, node):
            # except ValueError as ve: — переменная "ve" определяется здесь
            if node.name:
                self.defined_names.add(node.name)
            self.generic_visit(node)
            
        def visit_Import(self, node):
            for alias in node.names:
                name = alias.asname if alias.asname else alias.name.split('.')[0]
                self.defined_names.add(name)
            self.generic_visit(node)
            
        def visit_ImportFrom(self, node):
            for alias in node.names:
                name = alias.asname if alias.asname else alias.name
                self.defined_names.add(name)
            self.generic_visit(node)
    
    checker = NameChecker()
    checker.visit(tree)
    
    # Стандартные встроенные имена
    builtins = set([
        'print', 'len', 'range', 'int', 'float', 'str', 'list', 'dict',
        'set', 'tuple', 'bool', 'type', 'isinstance', 'issubclass',
        'abs', 'all', 'any', 'bin', 'chr', 'dir', 'divmod', 'enumerate',
        'filter', 'format', 'frozenset', 'getattr', 'globals', 'hasattr',
        'hash', 'help', 'hex', 'id', 'input', 'iter', 'map', 'max', 'min',
        'next', 'object', 'oct', 'open', 'ord', 'pow', 'property', 'repr',
        'reversed', 'round', 'setattr', 'slice', 'sorted', 'staticmethod',
        'sum', 'super', 'vars', 'zip', 'Exception', 'ValueError', 'TypeError',
        'KeyError', 'IndexError', 'AttributeError', 'ZeroDivisionError',
        'FileNotFoundError', 'RuntimeError', 'StopIteration', 'True', 'False',
        'None', 'NotImplemented', 'Ellipsis',
        '__name__', '__main__', '__file__', '__doc__', '__package__',
        '__spec__', '__loader__', '__builtins__'
    ])
    
    # Ищем неопределённые имена
    for name, lineno in checker.used_names:
        if name not in checker.defined_names and name not in builtins:
            # Пропускаем модульные атрибуты (например, math.sqrt)
            if '.' in name:
                continue
            errors.append(f"Возможно неопределённая переменная '{name}' на строке {lineno}")
    
    return {"ok": len(errors) == 0, "errors": errors[:5]}  # максимум 5 ошибок


# ============================================================
# ПРОВЕРКА ИМПОРТА (без выполнения __main__)
# ============================================================

def check_import(code: str) -> Dict:
    """
    Пытается импортировать код как модуль, НЕ выполняя блок __main__.

    Это безопасная проверка: если в коде ошибки уровня импорта
    (например, NameError, ImportError) — они будут обнаружены.
    """
    # Убираем блок if __name__ == "__main__" для безопасного импорта
    safe_code = re.sub(
        r'if\s+__name__\s*==\s*["\']__main__["\']\s*:.*$',
        '# __main__ block removed for verification',
        code,
        flags=re.DOTALL | re.MULTILINE
    )

    try:
        with tempfile.NamedTemporaryFile(
            mode='w',
            suffix='.py',
            delete=False,
            encoding='utf-8'
        ) as f:
            f.write(safe_code)
            temp_path = f.name

        spec = importlib.util.spec_from_file_location(
            "_verifier_temp",
            temp_path
        )
        module = importlib.util.module_from_spec(spec)

        # Не добавляем в sys.modules, чтобы не засорять
        spec.loader.exec_module(module)

        return {"ok": True, "errors": [], "module": module}

    except Exception as e:
        error_type = type(e).__name__
        return {
            "ok": False,
            "errors": [f"{error_type} при импорте: {str(e)}"],
            "line": getattr(e, 'lineno', None)
        }
    finally:
        try:
            if 'temp_path' in locals() and os.path.exists(temp_path):
                os.unlink(temp_path)
        except Exception:
            pass


# ============================================================
# ЭВРИСТИКИ КАЧЕСТВА
# ============================================================

def check_quality(code: str) -> Dict:
    """
    Простые эвристики качества:
    - размер кода
    - наличие дублирующихся определений функций
    - наличие пустых блоков
    """
    warnings = []

    # Проверяем размер
    lines = code.split('\n')
    if len(lines) > 500:
        warnings.append(f"Код очень большой ({len(lines)} строк)")

    if len(lines) < 3:
        warnings.append("Код слишком короткий, возможно неполный")

    # Проверяем дубли определений функций
    func_pattern = r'def\s+(\w+)\s*\('
    func_names = re.findall(func_pattern, code)
    seen = set()
    duplicates = set()

    for name in func_names:
        if name in seen:
            duplicates.add(name)
        seen.add(name)

    errors = []

    if duplicates:
        errors.append(f"Дублирующиеся функции: {', '.join(sorted(duplicates))}")

    # Проверяем дубли классов
    class_pattern = r'class\s+(\w+)\s*[\(:]'
    class_names = re.findall(class_pattern, code)
    seen_classes = set()
    dup_classes = set()

    for name in class_names:
        if name in seen_classes:
            dup_classes.add(name)
        seen_classes.add(name)

    if dup_classes:
        warnings.append(f"Дублирующиеся классы: {', '.join(sorted(dup_classes))}")

    # Проверяем точки входа
    main_blocks = code.count('if __name__')
    if main_blocks > 1:
        warnings.append(f"Несколько блоков __main__ ({main_blocks})")

    return {
        "errors": errors,
        "warnings": warnings,
        "lines": len(lines),
        "functions": len(set(func_names)),
        "classes": len(set(class_names))
    }


# ============================================================
# ГЛАВНАЯ ФУНКЦИЯ ВЕРИФИКАЦИИ
# ============================================================

def verify_code(code: str, language: str = "python") -> Dict:
    """
    Полная проверка кода.

    Returns:
        {
            "ok": bool,           # код полностью валиден
            "syntax_ok": bool,    # синтаксис в порядке
            "import_ok": bool,    # импорт проходит
            "errors": [...],      # критические ошибки
            "warnings": [...],    # предупреждения
            "stats": {...}        # статистика
        }
    """
    if not code or not code.strip():
        return {
            "ok": False,
            "syntax_ok": False,
            "import_ok": False,
            "errors": ["Пустой код"],
            "warnings": [],
            "stats": {}
        }

    if language.lower() != "python":
        # Fail-closed: неподдерживаемый язык не считается успешно проверенным.
        return {
            "ok": False,
            "status": "NOT_CHECKED",
            "syntax_ok": None,
            "import_ok": None,
            "errors": [],
            "warnings": [
                f"Проверка языка {language} не выполнена: поддерживается только Python"
            ],
            "stats": {"lines": len(code.split('\n'))}
        }

    # 1. Проверка синтаксиса
    syntax = check_syntax(code)

    if not syntax["ok"]:
        return {
            "ok": False,
            "syntax_ok": False,
            "import_ok": False,
            "errors": syntax["errors"],
            "warnings": [],
            "stats": {}
        }

    # 2. Проверка неопределённых переменных
    undefined_check = check_undefined_variables(code)
    
    # 3. Проверка импорта
    import_check = check_import(code)

    # 3. Проверка качества
    quality = check_quality(code)

    all_errors = []
    if not import_check["ok"]:
        all_errors.extend(import_check["errors"])
    
    all_errors.extend(quality.get("errors", []))
    all_errors.extend(undefined_check.get("errors", []))

    ok = syntax["ok"] and import_check["ok"] and len(all_errors) == 0

    return {
        "ok": ok,
        "syntax_ok": syntax["ok"],
        "import_ok": import_check["ok"],
        "errors": all_errors,
        "warnings": quality["warnings"],
        "stats": {
            "lines": quality["lines"],
            "functions": quality["functions"],
            "classes": quality["classes"]
        }
    }


# ============================================================
# ФОРМАТИРОВАНИЕ ОТЧЁТА
# ============================================================

def format_report(report: Dict) -> str:
    """
    Форматирует отчёт для вывода пользователю.
    """
    lines = []

    if report.get("status") == "NOT_CHECKED":
        lines.append("⚪ Проверка не выполнена")
    elif report["ok"]:
        lines.append("✅ Код прошёл проверку")
    else:
        lines.append("❌ Код содержит ошибки")

    if report.get("errors"):
        lines.append("\nОшибки:")
        for err in report["errors"]:
            lines.append(f"  • {err}")

    if report.get("warnings"):
        lines.append("\nПредупреждения:")
        for warn in report["warnings"]:
            lines.append(f"  ⚠ {warn}")

    stats = report.get("stats", {})
    if stats:
        lines.append(f"\nСтатистика: {stats.get('lines', 0)} строк, "
                     f"{stats.get('functions', 0)} функций, "
                     f"{stats.get('classes', 0)} классов")

    return "\n".join(lines)


# ============================================================
# VERIFIER v2 — ПРОВЕРКА ПОСЛЕ FILE_EDIT
# ============================================================

def verify_file_edit(real_path, old_content, new_content,
                     test_name=None, test_runner=None):
    """
    Проверка после file_edit.

    Порядок:
      1. diff (old_content vs new_content) → .backups/basename.diff_TIMESTAMP
      2. py_compile (если .py) — FAIL = rollback
      3. targeted test (если test_name и test_runner) — FAIL = без rollback

    Returns:
        {
            "ok": bool,
            "py_compile": "PASS" | "FAIL" | "SKIP",
            "diff_saved": str | None,
            "targeted_test": {name, status, result},
            "rollback": bool,
            "errors": [str],
        }
    """
    result = {
        "ok": True,
        "py_compile": "SKIP",
        "postcondition": "SKIP",
        "diff_saved": None,
        "targeted_test": {"name": test_name, "status": "SKIP", "result": None},
        "rollback": False,
        "errors": [],
    }

    # --- 1. DIFF ---
    try:
        old_lines = old_content.splitlines(keepends=True)
        new_lines = new_content.splitlines(keepends=True)
        diff_text = "".join(
            difflib.unified_diff(
                old_lines, new_lines,
                fromfile=real_path + " (before)",
                tofile=real_path + " (after)",
            )
        )

        backup_dir = os.path.join(
            os.path.dirname(os.path.realpath(__file__)),
            ".backups"
        )
        os.makedirs(backup_dir, exist_ok=True)
        base_name = os.path.basename(real_path)
        timestamp = _time.strftime("%Y%m%d_%H%M%S")
        diff_path = os.path.join(
            backup_dir,
            f"{base_name}.diff_{timestamp}"
        )
        with open(diff_path, "w", encoding="utf-8") as f:
            f.write(diff_text)

        result["diff_saved"] = diff_path
    except Exception as e:
        result["errors"].append(f"DIFF_SAVE_ERROR: {e}")

    # --- 1b. POSTCONDITION: independently read back persisted content ---
    result["postcondition"] = "FAIL"
    try:
        with open(real_path, "r", encoding="utf-8") as persisted_file:
            persisted_content = persisted_file.read()
    except Exception as read_error:
        result["errors"].append(f"POSTCONDITION_READ_FAILED: {read_error}")
        try:
            with open(real_path, "w", encoding="utf-8") as restore_file:
                restore_file.write(old_content)
            with open(real_path, "r", encoding="utf-8") as restored_file:
                result["rollback"] = restored_file.read() == old_content
            if not result["rollback"]:
                result["errors"].append("POSTCONDITION_ROLLBACK_MISMATCH")
        except Exception as rollback_error:
            result["errors"].append(f"POSTCONDITION_ROLLBACK_FAILED: {rollback_error}")
        result["ok"] = False
        return result

    if persisted_content != new_content:
        result["errors"].append("POSTCONDITION_CONTENT_MISMATCH")
        try:
            with open(real_path, "w", encoding="utf-8") as restore_file:
                restore_file.write(old_content)
            with open(real_path, "r", encoding="utf-8") as restored_file:
                result["rollback"] = restored_file.read() == old_content
            if not result["rollback"]:
                result["errors"].append("POSTCONDITION_ROLLBACK_MISMATCH")
        except Exception as rollback_error:
            result["errors"].append(f"POSTCONDITION_ROLLBACK_FAILED: {rollback_error}")
        result["ok"] = False
        return result
    result["postcondition"] = "PASS"

    # --- 2. PY_COMPILE (только для .py) ---
    if real_path.endswith(".py"):
        try:
            import py_compile
            py_compile.compile(real_path, doraise=True)
            result["py_compile"] = "PASS"
        except py_compile.PyCompileError as e:
            result["py_compile"] = "FAIL"
            result["errors"].append(f"PY_COMPILE_FAILED: {e}")
            try:
                with open(real_path, "w", encoding="utf-8") as f:
                    f.write(old_content)
                result["rollback"] = True
            except Exception as rb_err:
                result["errors"].append(f"ROLLBACK_FAILED: {rb_err}")
            result["ok"] = False
            return result
        except Exception as e:
            result["py_compile"] = "FAIL"
            result["errors"].append(f"PY_COMPILE_EXCEPTION: {e}")
            try:
                with open(real_path, "w", encoding="utf-8") as f:
                    f.write(old_content)
                result["rollback"] = True
            except Exception as rb_err:
                result["errors"].append(f"ROLLBACK_FAILED: {rb_err}")
            result["ok"] = False
            return result

    # --- 3. TARGETED TEST ---
    if test_name and test_runner is not None:
        try:
            tr_result = test_runner({"scope": "targeted", "test": test_name})
            result["targeted_test"]["result"] = tr_result
            if tr_result.get("ok") is True:
                result["targeted_test"]["status"] = "PASS"
            else:
                result["targeted_test"]["status"] = "FAIL"
                result["errors"].append(f"TARGETED_TEST_FAILED: {test_name}")
                result["ok"] = False
        except Exception as e:
            result["targeted_test"]["status"] = "ERROR"
            result["errors"].append(f"TARGETED_TEST_EXCEPTION: {e}")
            result["ok"] = False

    return result


# ============================================================
# VERIFIER v2 — ПРОВЕРКА ФАКТИЧЕСКОГО РЕЗУЛЬТАТА ИНСТРУМЕНТА
# ============================================================

def verify_tool_result(tool_name, tool_result) -> Dict:
    """
    Проверяет контракт фактического результата Tool Bridge.

    Проверка не делает выводов о смысловой правильности данных.
    Она подтверждает, что исполнитель вернул корректный envelope:
    bool ok, payload для успеха, error для отказа и корректные
    необязательные метаданные.

    Returns:
        { "valid": bool, "status": "PASS" | "FAIL",
          "tool": str, "errors": [str] }
    """
    errors = []

    if not isinstance(tool_name, str) or not tool_name.strip():
        errors.append("INVALID_TOOL_NAME")

    if not isinstance(tool_result, dict):
        errors.append("RESULT_NOT_OBJECT")
        return {
            "valid": False,
            "status": "FAIL",
            "tool": tool_name if isinstance(tool_name, str) else "",
            "errors": errors,
        }

    if type(tool_result.get("ok")) is not bool:
        errors.append("OK_FLAG_NOT_BOOLEAN")
    else:
        if tool_result["ok"] is True:
            if "result" not in tool_result:
                errors.append("SUCCESS_RESULT_MISSING")
            if tool_result.get("error") not in (None, ""):
                errors.append("SUCCESS_HAS_ERROR")
        else:
            error = tool_result.get("error")
            if not isinstance(error, str) or not error.strip():
                errors.append("FAILURE_ERROR_MISSING")

    returned_tool = tool_result.get("tool")
    if returned_tool is not None:
        if not isinstance(returned_tool, str) or returned_tool != tool_name:
            errors.append("TOOL_NAME_MISMATCH")

    if "elapsed" in tool_result:
        elapsed = tool_result["elapsed"]
        if (
            isinstance(elapsed, bool)
            or not isinstance(elapsed, (int, float))
            or not math.isfinite(elapsed)
            or elapsed < 0
        ):
            errors.append("INVALID_ELAPSED")

    if "error_type" in tool_result:
        error_type = tool_result["error_type"]
        if error_type is not None and not isinstance(error_type, str):
            errors.append("INVALID_ERROR_TYPE")

    return {
        "valid": not errors,
        "status": "PASS" if not errors else "FAIL",
        "tool": tool_name if isinstance(tool_name, str) else "",
        "errors": errors,
    }


# ============================================================
# VERIFIER v3 — ПРОВЕРКА ТЕКСТОВОГО ОТВЕТА МОДЕЛИ
# ============================================================

def verify_text_response(response, context=None) -> Dict:
    """
    Детерминированная проверка текстового ответа модели.

    НЕ оценивает смысловую правильность ответа.
    Проверяет только технические признаки:
      - empty       — пустой / whitespace
      - malformed   — ответ сам является технической ошибкой
      - incomplete  — явные признаки структурного/технического обрыва
      - suspicious  — пользовательский текст содержит внутренний debug-маркер
      - valid       — всё остальное

    Returns:
        {
            "ok": bool,          # True только для category == "valid"
            "category": str,     # valid | empty | malformed | incomplete | suspicious
            "errors": [str],     # критические причины
            "warnings": [str],   # некритические замечания
            "stats": {           # метрики текста
                "length": int,
                "lines": int,
                "words": int,
            },
            "reasons": [str],    # детальные причины решения
        }
    """
    result = {
        "ok": False,
        "category": "valid",
        "errors": [],
        "warnings": [],
        "stats": {"length": 0, "lines": 0, "words": 0},
        "reasons": [],
    }

    text = "" if response is None else str(response)
    stripped = text.strip()
    result["stats"]["length"] = len(text)
    result["stats"]["lines"] = len(text.splitlines()) if text else 0
    result["stats"]["words"] = len(stripped.split()) if stripped else 0

    # --- 1. EMPTY ---
    if not stripped:
        result["category"] = "empty"
        result["errors"].append("EMPTY_RESPONSE")
        result["reasons"].append("Ответ пустой или содержит только пробелы")
        return result

    # --- 2. MALFORMED: ответ САМ является технической ошибкой ---
    first_line = stripped.splitlines()[0] if stripped else ""
    is_short = len(stripped) <= 60

    # 2a. Traceback — только если ответ НАЧИНАЕТСЯ с него
    if first_line.startswith("Traceback (most recent call last)"):
        result["category"] = "malformed"
        result["errors"].append("MALFORMED_MARKER:Traceback")
        result["reasons"].append("Ответ начинается с Traceback (most recent call last)")
        return result

    # 2b. Одиночный технический код — весь ответ состоит из маркера.
    if is_short:
        # 2b-1. HTTP_4xx / HTTP_5xx — строго трёхзначный код
        if re.match(r'^HTTP_[45][0-9]{2}[.!]?$', stripped):
            code = stripped.rstrip(".!")
            result["category"] = "malformed"
            result["errors"].append(f"MALFORMED_MARKER:{code}")
            result["reasons"].append(f"Ответ состоит из HTTP-кода: {code!r}")
            return result

        # 2b-2. LOCAL_HTTP_NNN — строго трёхзначный код
        if re.match(r'^LOCAL_HTTP_[0-9]{3}[.!]?$', stripped):
            code = stripped.rstrip(".!")
            result["category"] = "malformed"
            result["errors"].append(f"MALFORMED_MARKER:{code}")
            result["reasons"].append(f"Ответ состоит из LOCAL HTTP-кода: {code!r}")
            return result

        # 2b-3. Именованные константы — точное совпадение
        single_code_markers = (
            "LOCAL_SERVICE_UNAVAILABLE",
            "LOCAL_TIMEOUT",
            "LOCAL_EMPTY_CHOICES",
            "LOCAL_EMPTY_RESPONSE",
            "TOOL_BRIDGE_EXCEPTION",
            "TOOL_BRIDGE_MAX_ITERATIONS_REACHED",
            "INVALID_TOOL_ARGUMENTS",
            "TOOL_CALL_MISSING_NAME",
            "PATH_NOT_ALLOWED",
            "COMMAND_NOT_ALLOWED",
            "ALL_MODELS_IN_COOLDOWN",
            "NO_MODEL_SELECTED",
            "INVALID_CONTROLLER_ROUTE",
            "GEMINI_API_KEY не установлен",
        )
        for marker in single_code_markers:
            if stripped == marker or stripped == marker + "." or stripped == marker + "!":
                result["category"] = "malformed"
                result["errors"].append(f"MALFORMED_MARKER:{marker}")
                result["reasons"].append(f"Ответ состоит из технического кода: {marker!r}")
                return result

    # 2c. <error>...</error> — только если ответ НАЧИНАЕТСЯ с <error>
    if first_line.startswith("<error>") or first_line.startswith("<ERROR>"):
        result["category"] = "malformed"
        result["errors"].append("MALFORMED_MARKER:error_tag")
        result["reasons"].append("Ответ начинается с тега <error>")
        return result

    # 2d. [Errno ...] — только если ответ НАЧИНАЕТСЯ с него
    if first_line.startswith("[Errno "):
        result["category"] = "malformed"
        result["errors"].append("MALFORMED_MARKER:errno")
        result["reasons"].append("Ответ начинается с [Errno ")
        return result

    # --- 3. INCOMPLETE: только явные детерминированные признаки ---
    fence_count = text.count("```")
    if fence_count % 2 == 1:
        result["category"] = "incomplete"
        result["errors"].append("UNCLOSED_CODE_FENCE")
        result["reasons"].append("Ответ содержит незакрытый блок ``` (нечётное число маркеров)")
        return result

    truncation_markers = (
        "<truncated>",
        "[truncated]",
        "<cut>",
        "[cut]",
        "…<end>",
    )
    for marker in truncation_markers:
        if marker in text:
            result["category"] = "incomplete"
            result["errors"].append(f"TRUNCATION_MARKER:{marker}")
            result["reasons"].append(f"Ответ содержит явный маркер обрыва: {marker!r}")
            return result

    # --- 4. SUSPICIOUS: только явные присвоения внутренних переменных ---
    suspicious_assignments = (
        "lock_type =", "lock_type=",
        "model_lock =", "model_lock=",
        "cooldown_until =", "cooldown_until=",
        "empty_streak =", "empty_streak=",
        "empty_cooldown_until =", "empty_cooldown_until=",
        "rate_429 =", "rate_429=",
    )
    for marker in suspicious_assignments:
        if marker in text:
            result["category"] = "suspicious"
            result["warnings"].append(f"SUSPICIOUS_MARKER:{marker}")
            result["reasons"].append(f"Ответ содержит внутреннее присвоение: {marker!r}")
            return result

    if "🔧 TOOL BRIDGE" in text and "итерация" in text:
        result["category"] = "suspicious"
        result["warnings"].append("SUSPICIOUS_MARKER:TOOL_BRIDGE")
        result["reasons"].append("Ответ содержит debug-блок TOOL BRIDGE")
        return result

    if "📐 Context Manager" in text:
        result["category"] = "suspicious"
        result["warnings"].append("SUSPICIOUS_MARKER:CONTEXT_MANAGER")
        result["reasons"].append("Ответ содержит debug-блок Context Manager")
        return result

    single_suspicious_codes = (
        "EMPTY_STREAK_COOLDOWN",
        "LOCAL_MODEL_IN_COOLDOWN",
        "RATE_LIMIT (429)",
    )
    if is_short:
        for marker in single_suspicious_codes:
            if stripped == marker or stripped == marker + ".":
                result["category"] = "suspicious"
                result["warnings"].append(f"SUSPICIOUS_MARKER:{marker}")
                result["reasons"].append(f"Ответ состоит из внутреннего кода: {marker!r}")
                return result

    # --- 5. VALID ---
    result["ok"] = True
    result["category"] = "valid"
    result["reasons"].append("Ответ прошёл детерминированные проверки")
    return result


_NUMBERED_LINE = re.compile(r"([1-9][0-9]*)\.\s+(.+)")
_NUMBERED_WORD = re.compile(r"[^\W_]+(?:[-’'][^\W_]+)*", re.UNICODE)



_LAYOUT_NUMBER = re.compile(r"([1-9][0-9]{0,2})[.)]\s+(.+)")
_LAYOUT_BOLD_NUMBER = re.compile(r"\*\*([1-9][0-9]{0,2})[.)]\*\*\s+(.+)")
_LAYOUT_HEADERS = {"список:", "ответ:", "предложения:"}
_LAYOUT_WRAP = re.compile(r"[а-яёa-z][\w ,;:()«»„“”’'–—-]*[.!?]?")


def _layout_numbered_row(line):
    """Recognize only plain or explicitly supported Markdown number markers."""
    if line.startswith("**") and line.endswith("**") and line.count("**") == 2:
        line = line[2:-2].strip()
    match = _LAYOUT_BOLD_NUMBER.fullmatch(line) or _LAYOUT_NUMBER.fullmatch(line)
    if not match:
        return None
    body = match[2].strip()
    if body.startswith("**") and body.endswith("**") and body.count("**") == 2:
        body = body[2:-2].strip()
    if not body:
        return None
    return int(match[1]), body


def normalize_numbered_layout(text, start, end):
    """Conservative formatting projection, with numeric layout diagnostics.

    No numbers are invented or reordered, and no arbitrary prose is removed.
    Only exact generic headings, balanced bold markers, ')' numbering, and
    lowercase plain-prose line wraps after unfinished rows can be normalized.
    The ordinary strict verifier must still accept the resulting rows.
    """
    report = {
        "expected_rows": end - start + 1, "actual_lines": 0,
        "numbered_rows": 0, "other_lines": 0, "first_number": 0,
        "last_number": 0, "normalized": False, "header_lines": 0,
        "wrapped_lines": 0,
    }
    original = {"text": text, "layout": report}
    if not isinstance(text, str) or len(text) > 48000:
        return original
    raw = text.splitlines()
    nonblank = [line.strip() for line in raw if line.strip()]
    numbers = [row[0] for line in nonblank
               if (row := _layout_numbered_row(line)) is not None]
    report.update(actual_lines=len(nonblank), numbered_rows=len(numbers),
                  other_lines=len(nonblank) - len(numbers),
                  first_number=numbers[0] if numbers else 0,
                  last_number=numbers[-1] if numbers else 0)
    if (numbers != list(range(start, end + 1))
            or not verify_text_response(text)["ok"]
            or any(not ch.isprintable() and ch not in "\r\n\t" for ch in text)):
        return original

    rows = []
    headers = wraps = 0
    separated = False
    for raw_line in raw:
        line = raw_line.strip()
        if not line:
            separated = True
            continue
        row = _layout_numbered_row(line)
        if row is not None:
            rows.append(row)
        elif not rows and headers == 0 and line.casefold() in _LAYOUT_HEADERS:
            headers += 1
        elif (rows and not separated and not rows[-1][1].endswith((".", "!", "?", "…"))
              and _LAYOUT_WRAP.fullmatch(line)):
            number, body = rows[-1]
            rows[-1] = number, body + " " + line
            wraps += 1
        else:
            return original
        separated = False

    canonical = "\n".join(f"{number}. {body}" for number, body in rows)
    # Do not report whitespace-only changes as a special normalization.
    report.update(normalized=canonical != "\n".join(nonblank),
                  header_lines=headers, wrapped_lines=wraps)
    return {"text": canonical, "layout": report}


def inspect_numbered_segment(text, start, end, minimum_words, previous=()):
    """Inspect strictly numbered rows; keep valid rows only in an unambiguous range.

    The caller may stage accepted rows in RAM. No factual accuracy or semantic
    uniqueness claim is made. Structural ambiguity rejects the entire response.
    """
    def fail(code):
        return {"ok": False, "error": code, "accepted": {}, "diagnostics": [], "repair_sources": {}}

    if (type(start) is not int or type(end) is not int or not 1 <= start <= end <= 100
            or type(minimum_words) is not int or not 1 <= minimum_words <= 20):
        return fail("INVALID_SEGMENT_RANGE")
    if (not isinstance(text, str) or len(text) > 48000 or not verify_text_response(text)["ok"]
            or any(not ch.isprintable() and ch not in "\r\n\t" for ch in text)):
        return fail("INVALID_SEGMENT_TEXT")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) != end - start + 1:
        return fail("SEGMENT_COUNT_MISMATCH")
    matches = [_NUMBERED_LINE.fullmatch(line) for line in lines]
    if any(not m or m[1] != str(index) for index, m in enumerate(matches, start)):
        return fail("SEGMENT_NUMBER_MISMATCH")

    accepted, diagnostics, repair_sources = {}, [], {}
    seen = set(previous)
    for index, (line, match) in enumerate(zip(lines, matches), start):
        sentence = match[2].strip()
        words = _NUMBERED_WORD.findall(sentence)
        key = " ".join(word.casefold() for word in words)
        error = None
        if not re.fullmatch(r"[^.!?…]+[.!?]", sentence):
            error = "SEGMENT_SENTENCE_INCOMPLETE_OR_MULTIPLE"
        elif len(words) < minimum_words:
            error = "SEGMENT_WORD_COUNT_TOO_LOW"
        elif key in seen:
            error = "SEGMENT_DUPLICATE_SENTENCE"
        if error:
            diagnostics.append({"number": index, "error": error,
                                "words": len(words), "minimum_words": minimum_words})
            # Only short, complete, unambiguous prose may become rewrite data.
            # Never include arbitrary malformed output.
            if (error == "SEGMENT_WORD_COUNT_TOO_LOW" and len(sentence) <= 240
                    and re.fullmatch(r"[\w\s,;:()«»„“”’'–—-]+[.!?]", sentence)):
                repair_sources[index] = sentence
        else:
            accepted[index] = {"line": line, "key": key}
            seen.add(key)
    return {"ok": not diagnostics, "error": diagnostics[0]["error"] if diagnostics else None,
            "accepted": accepted, "diagnostics": diagnostics, "repair_sources": repair_sources}


def verify_numbered_segment(text, start, end, minimum_words, previous=()):
    """All-or-nothing structural acceptance used by Planner and final verifier."""
    checked = inspect_numbered_segment(text, start, end, minimum_words, previous)
    if not checked["ok"]:
        return {"ok": False, "error": checked["error"], "lines": [], "keys": [],
                "diagnostics": checked["diagnostics"]}
    rows = list(checked["accepted"].values())
    return {
        "ok": True, "error": None, "lines": [row["line"] for row in rows],
        "keys": [row["key"] for row in rows],
        "criteria": {
            "AC1": {"passed": True, "evidence": f"Exact range {start}–{end}"},
            "AC2": {"passed": True, "evidence": f"Terminal punctuation and >= {minimum_words} lexical words per line"},
            "AC3": {"passed": True, "evidence": "No duplicate normalized word sequences"},
        },
    }
