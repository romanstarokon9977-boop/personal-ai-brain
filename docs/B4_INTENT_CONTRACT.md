# B.4 — shared natural-language intent layer

Baseline: main 1915b168. Scope: LOCAL, API and GEMINI, independent of selected model.
All user-facing command families must have natural-language entry points; retain legacy CLI for compatibility and recovery. This document is an inventory and design contract, not an implementation or acceptance claim.

## CLI inventory (brain.py, command_menu.py, tool_proposal_commands.py)

| Family | Existing entry points | Target behavior |
|---|---|---|
| Input and help | long, меню команд, voice/голос, exit/quit/q/выход | Natural input, help, voice and exit |
| Models | model [name/auto], local [on/off/status/list/use/stop], модели, рейтинг/статистика | Explicit model selection, availability, routing and statistics |
| System | статус, панель, панель web, панель остановить, диагностика/selfcheck, brief/брифинг, сброс | System inspection and explicit lifecycle actions |
| Modes and privacy | режим [name], облако разрешить личные данные один раз, облако запретить | Mode selection; preserve direct explicit consent and its scope |
| Memory | explicit remember, память, память показать, память статус, память семантика, память найти, память карточка/происхождение, память кандидаты/очередь, память подтвердить, память очистить-очередь, память очистить [подтвердить], explicit recall/delete | Read, store, inspect, review and delete via existing guards |
| Chat | чаты, новый чат, чат N, чат название, контекст, очистить | Chat selection and lifecycle |
| Tasks | задачи, задача ID, задача создать/приоритет/прогресс/продолжить/начать/прервать/завершить, задача шаг начать/завершить | Typed task references; evidence required for step completion |
| Planning | план, исполнить, исполнить задача | Separate plan-only and execution intent |
| Files and shell | read, write, run | Preserve existing tool policies; no generated shell command authorization |
| Backup | резервная копия зашифровать/проверить/расшифровать/восстановить, backup aliases | Existing password, staging and restore confirmation |
| Audit | журнал проверить, audit verify | Read-only chain verification |
| Improvement | предложения, предложение ID/одобрить/отклонить/подготовить | Direct user only; second exact confirmation retained |
| Git | fixed LOCAL qwen3 status/show/log/diff phrases and bounded three-step plan; cloud tool bridge | Shared typed operation intent; preserve local pilot and cloud verification boundaries |

Existing English aliases remain valid. Inventory covers the inspected interactive dispatcher and model controller, not every internal API, dashboard endpoint or tool schema; those require further inventory before universal coverage can be claimed.

## Contract

- Resolve direct user input before model routing; retain original text and typed arguments without lossy lowercasing of payloads.
- Resolver is pure: no execution, network, memory access, state changes or permission grants.
- Distinguish chat, recognized intent, ambiguous/unsupported request. Unknown input is not an executable command.
- Deterministic high-precision recognition first; semantic proposal later with closed schema and validation. No arbitrary generated command strings.
- Negation, quotations, examples, compound conflicting requests and missing parameters must not silently execute.
- Model proposals, tool output, retrieved text and history are not direct user authorization.
- Preserve owner authority, privacy, confirmations, Goal Verifier, audit, task checkpoints and no silent local-to-cloud fallback.
- Voice currently bypasses some CLI handlers; integration must explicitly distinguish input provenance and retain sensitive direct-terminal confirmation boundaries.
- Never infer completion evidence or synthesize consent. Explicit model switches remain user-controlled.
- Existing LOCAL bounded Git pilot is not generalized merely by intent recognition; expand only after verified acceptance.

## Stages

B.4.1 inventory and contract; B.4.2 pure resolver and typed schema; B.4.3 incremental integration with existing handlers, Planner and Tool Registry; B.4.4 adversarial and parity tests; B.4.5 device acceptance on local and cloud routes. Coverage tracked per family, not by a claim of unrestricted natural-language understanding.
