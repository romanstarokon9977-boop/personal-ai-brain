# Журнал действий Personal AI Brain

## Назначение

`action_audit.py` фиксирует метаданные вызовов инструментов и отдельных операций Brain: название действия, тип события, решение политики автономности/инициатора, источник разрешения, основание решения, итог и длительность.

## Хранение

- По умолчанию: `~/.personal_ai_brain/audit/actions.jsonl`.
- Каталог создаётся с правами `0700`, файл — `0600` (где ОС поддерживает POSIX permissions).
- Каждый компонент пути к каталогу открывается относительно уже проверенного дескриптора каталога с запретом следования симлинкам. Симлинки в родительских каталогах и в самом каталоге журнала отклоняются.
- Целевой файл открывается относительно проверенного дескриптора каталога без следования финальному симлинку. Hard link, FIFO и другие специальные файлы отклоняются.
- Записи добавляются построчно, с `O_APPEND` и `fsync`.
- Журнал находится вне репозитория и не должен попадать в Git.

## Граница данных

Журнал намеренно НЕ сохраняет аргументы инструмента, пользовательские запросы, содержимое файлов, результаты инструментов, память, промпты, API-ключи и другие секреты. Код ошибки нормализуется в ограниченный набор символов и длину.

## Ограничения первой версии

- Сейчас покрыты вызовы Tool Bridge, успешные и неуспешные попытки атомарной записи памяти и хранилища задач, а также операции жизненного цикла задач. Тесты также проверяют режимы доступа, симлинки файлов и каталогов (включая родительские компоненты пути), hard links и неблокирующий отказ от FIFO. Изменения модулей, MCP, обновления, все CLI-команды и операции резервного копирования ещё не покрыты полностью.
- Это локальный append-only журнал на уровне приложения, а не криптографически защищённый tamper-proof ledger.
- Журнал не синхронизируется во внешнее хранилище.
- Ошибка записи журнала не должна превращать успешный вызов инструмента в ложный успех или ломать основной цикл; вызывающий код получает безопасный статус ошибки.
- Ротация, проверяемая цепочка хешей и экспорт с явным согласием — отдельные этапы.
- Шифрование резервных копий ещё не реализовано этим модулем.

## Проверка

`python -m unittest -v test_action_audit` проверяет метаданные, отсутствие содержимого/секретов, защиту файлового пути и корректное добавление нескольких событий.


## Integrity, verification and rotation

Each event now carries a SHA-256 hash over its canonical metadata and a link to
the previous event. Before appending, Brain verifies the retained chain and
refuses to append if it detects a broken link or modified event.

The active file is bounded to 4 MiB. Up to three rotated files are retained.
When older history is pruned, verification reports that the retained history is
truncated; it does not claim to verify events that no longer exist.

Use the CLI command журнал проверить to verify the retained chain. Legacy
metadata-only entries are migrated on the next append; verification reports
them as legacy and unverified until that migration occurs.

Hash chaining is tamper-evident for the retained journal, not a hardware-backed
signature against an attacker who can rewrite both the journal and its local
files. File permissions and directory protections remain part of the security
boundary.



## Lifecycle coverage

Module-state enable/disable/recovery, MCP start/stop and applied or failed
guarded updates emit fixed-category lifecycle events. Module identifiers,
server output, repository URLs, commit identifiers, update paths and tool
arguments are never included. Audit logging is best-effort and does not change
the underlying operation. Guarded update checks that are skipped before an
update attempt (for example, because the worktree is dirty or CI is not ready)
are intentionally not logged, avoiding a journal entry on every normal
startup when no update is applied.
