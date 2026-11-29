# Установка Personal AI Brain в Termux

Эта инструкция фиксирует prerequisites и путь установки из текущего репозитория. Она не заменяет runtime-приёмку на POCO F6.

## 1. Подготовить Termux

Обновить пакеты и установить базовые инструменты:

```bash
pkg update && pkg upgrade
pkg install python git nodejs
```

Убедиться, что доступны Python, Git и Node.js:

```bash
python --version
git --version
node --version
npm --version
```

CI проекта проверяет Python 3.11 и 3.14. Python 3.14 соответствует версии среды Termux, зафиксированной при аудите; различия Android/Termux всё равно требуют отдельной проверки на устройстве.

## 2. Получить репозиторий

Репозиторий приватный. Клонирование требует доступа к GitHub:

```bash
cd ~
git clone https://github.com/romanstarokon9977-boop/personal-ai-brain.git personal_ai_brain
cd ~/personal_ai_brain
git switch main
```

Если репозиторий уже существует:

```bash
cd ~/personal_ai_brain
git status --short --branch
git pull --ff-only
```

Не выполняйте pull при незакоммиченных изменениях. Не используйте reset/clean для обхода конфликтов.

## 3. Установить Python- и MCP-зависимости

Основная обязательная Python-зависимость, используемая CI:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Для необязательного шифрования резервных копий в Termux используется системный пакет python-cryptography; не устанавливайте cryptography через pip на Android.

Дополнительные библиотеки для чтения документов:

```bash
python -m pip install pypdf python-docx
```

Установить зафиксированные зависимости MCP filesystem server из lock-файла:

```bash
npm ci --prefix mcp_servers/filesystem
```

Путь после установки должен существовать:

```bash
test -f mcp_servers/filesystem/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js && echo "MCP filesystem server: OK"
```

## 4. Настроить API-ключ

Brain требует переменную окружения `OPENROUTER_API_KEY` при импорте `brain.py`.

Для текущей сессии введите ключ без отображения:

```bash
read -s -p "OpenRouter API key: " OPENROUTER_API_KEY
echo
export OPENROUTER_API_KEY
```

Не помещайте ключ в Git, README, сообщения об ошибках или логи. Для постоянной настройки добавьте экспорт переменной в приватный shell startup-файл Termux, а не в файлы репозитория.

Gemini fallback использует отдельную необязательную переменную `GEMINI_API_KEY`.

## 5. Приватное хранилище пользовательских данных

Рабочие данные Brain находятся внутри приватного каталога Termux:

```text
~/.personal_ai_brain/
├── memory/brain_memory.json
├── memory/brain_memory_candidates.json
├── chats/
├── tasks.json
├── module_state.json
├── audit/
└── restore_transactions/
```

Android shared storage не используется для активной памяти, чатов, очереди кандидатов, задач или состояния модулей. Это принципиальная граница приватности: приложения вне Termux не получают обычный доступ к его приватному каталогу.

При первом запуске обновлённого Brain выполняется идемпотентная миграция известных старых хранилищ:
- память и очередь кандидатов из `Documents/AI_Brain/`;
- история чатов из `Documents/AI_Brain/chats/`;
- задачи и состояние модулей из корня проекта.

Каждый файл копируется в приватный каталог, проверяется по SHA-256, и только после успешной проверки удаляется прежняя копия. Если целевой файл уже существует и отличается, обнаружен симлинк или специальный файл, миграция останавливается без перезаписи источника. Повторный запуск безопасен после прерывания. Исходные данные не удаляются до проверки целевой копии.

Не запускайте старую версию Brain параллельно с миграцией. Не удаляйте вручную файлы в `~/.personal_ai_brain/`.

Общий каталог `/storage/emulated/0/Documents/AI_Brain/` больше не является рабочим хранилищем. Используйте его только для файлов, которые вы явно экспортировали или хотите передать на другое устройство.

## 6. Зашифрованный переносимый экспорт и восстановление

Эта возможность необязательна. Для неё установите системный пакет Termux
(не используйте pip для сборки cryptography на Android):

```bash
pkg install python-cryptography
python -c "from cryptography.hazmat.primitives.ciphers.aead import AESGCM; print('AES-GCM: OK')"
```


Команда `резервная копия зашифровать` создаёт файл `.pabenc` с памятью, задачами и состоянием модулей. Используется AES-256-GCM и scrypt. Парольная фраза вводится скрыто, не записывается в файл или журнал. Существующий файл экспорта не перезаписывается.

Команды `резервная копия проверить` и `резервная копия расшифровать` проверяют аутентичность и расшифровывают данные только в новый staging-каталог. Они не изменяют рабочие хранилища.

Команда `резервная копия восстановить` отдельно требует точного подтверждения `ВОССТАНОВИТЬ` и парольной фразы. Перед заменой проверяется весь архив; rollback-копии и журнал хранятся в приватном каталоге `~/.personal_ai_brain/restore_transactions`. При обнаружении незавершённой транзакции Brain выполняет восстановление до загрузки памяти и запуска MCP. Если безопасный откат невозможен, Brain останавливается и сохраняет rollback-материалы для проверки.

Зашифрованный экспорт не удаляет и не шифрует существующие локальные снимки в `backups_memory/`. Для независимой копии перенесите `.pabenc` на отдельный носитель. Храните парольную фразу отдельно от файла. Не удаляйте старые резервные копии до отдельной миграции и проверки.

Расшифрованный staging-каталог содержит приватные данные; не размещайте его в публичном общем каталоге и не копируйте поверх действующих хранилищ вручную.

## 7. Запустить Brain

```bash
cd ~/personal_ai_brain
python brain.py
```

Если запуск сообщает, что `OPENROUTER_API_KEY` отсутствует, проверьте:

```bash
printf '%s' "${OPENROUTER_API_KEY:+SET}"
```

Не выводите само значение ключа на экран.

## 8. Локальные модели — отдельная настройка

Локальный inference не устанавливается этой инструкцией автоматически. Для него отдельно требуются:
- совместимая сборка `llama-server`;
- GGUF-файлы моделей в ожидаемом кодом каталоге shared storage;
- проверка портов и параметров запуска на самом устройстве.

Текущие chat services в коде используют порты 8085 и 8088. Embedding provider отдельно ожидает loopback endpoint на 8090; его фактическая работа на POCO F6 ещё должна быть подтверждена. Не подменяйте chat server embedding server. После ручного запуска embedding server доступна команда `память семантика`: она показывает guarded-кандидаты в локальном терминале, не запускает сервер и не изменяет память.

## 9. Запустить тесты

```bash
OPENROUTER_API_KEY=test-only-placeholder python -m unittest discover -v
```

GitHub Actions CI выполняет компиляцию перечисленных модулей, отдельные unittest-модули и полный unittest discovery на Python 3.11 и 3.14. Локальный запуск тестов на Android не заменяет проверку производительности и стабильности самого устройства.

## 10. Диагностика перед использованием

Проверьте:
- `git status --short --branch` — рабочее дерево чистое;
- `python --version` — версия Python;
- MCP filesystem server — файл запуска существует;
- доступ к каталогу памяти — Termux storage permission выдано;
- секреты — ключ не находится в репозитории;
- локальные сервисы — только те процессы, которые пользователь намеренно запустил.

Устройство-специфичные проверки, резервное копирование и критерии выпуска описаны в [Product Readiness Register](PRODUCT_READINESS.md).


## 11. Installer, diagnostics and device acceptance

From the repository root:

```bash
bash scripts/install_termux.sh
```

For optional AES-GCM encrypted backup support:

```bash
bash scripts/install_termux.sh --with-crypto
```

The installer installs Termux packages and the required Python dependencies,
installs the locked MCP filesystem server from its npm lockfile, creates
private runtime directories with restrictive permissions, rejects symlinked
runtime paths, and compiles the current project entry points. It does
not pull Git changes, overwrite configuration, create or modify memory files,
download local models, or display API-key values.

Run the read-only diagnostics:

```bash
bash scripts/doctor_termux.sh
```

After updating to the reviewed release commit, run the on-device acceptance
suite:

```bash
python scripts/device_acceptance.py --require-main
```

The acceptance suite runs the complete unittest discovery unless
`--skip-tests` is supplied. It checks the dashboard privacy renderer, audit
journal integrity, runtime permissions, configured memory-file accessibility,
local loopback ports and Git checkout state. Warnings such as shared Android
storage or stopped optional services require review; they are not silently
reported as successful isolation.

Safe source removal guidance: [UNINSTALL.md](UNINSTALL.md).
