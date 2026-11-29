# Personal AI Brain — Product Readiness Register

Baseline audited: `main` at `d1624989a9d88cd87c0f1efd84f0f013b2df9e0c`  
Audit date: 2026-11-28  
Target runtime: Android / Termux on POCO F6; CI matrix: Python 3.11 and 3.14.

## Executive result

**Status: NOT RELEASE-READY — integration and device-validation gates remain.**

The repository contains a substantial working application: model routing, local chat-model support, memory, tools/MCP, planning, task execution, verification, context management and guarded self-improvement. The existence of these modules is not equivalent to a fully integrated, independently validated product.

This register separates code that is present and covered by repository tests from capabilities that still require implementation or on-device proof. Do not describe the project as fully autonomous, fully private or production-ready until all release gates below pass.

## Verified architecture inventory

| Domain | Current repository evidence | Readiness |
|---|---|---|
| Model routing | OpenRouter-compatible routing, model stats, fallback/cooldown logic; latest main CI covers router tests | Implemented; live provider reliability remains external |
| Local chat inference | llama.cpp chat services configured on ports 8085 and 8088 | Code present; target-device smoke test required |
| Memory Core | Persistent fact memory, extraction queue, lifecycle, backup/restore and read-only audit modules | Implemented; recovery drill on device required |
| Semantic memory | Candidate retrieval, fact frames, semantic guardrails, explicit guarded preview/apply boundary and local CLI preview command `память семантика` | Manual preview integrated; automatic provider lifecycle and device validation absent |
| Embeddings | Loopback-only local provider and synthetic contract/integration tests | Adapter implemented; device service unverified |
| Planning and execution | Planner, Task Manager, execution engine, autonomy controller and verifier | API/Gemini agent path present; local model tool-calling is disabled, so strictly local agent execution is incomplete |
| Skills | Validated descriptors selected and injected into model context as untrusted reference data | Runtime integration present; literal matching only |
| Native tools | Registry, tool catalog, bounded execution and permission checks | Implemented; `tool_catalog` now has a deterministic schema/policy-metadata postcondition; full permission matrix audit remains |
| MCP | Local stdio bridge plus disabled declarative server catalog | General external-service runtime incomplete |
| Self-improvement | Feedback persistence, quality report, improvement proposals and solution candidates | Controlled proposal workflow; no autonomous code deployment |
| Mobile dashboard | Read-only CLI dashboard with renderer-level sanitization; merged in PR #117 | Implemented; device CLI smoke test remains |
| Android/Termux | Platform-specific paths and process management in code | CI cannot prove device compatibility or stability |

## Critical release gates

### G1 — Reproducible installation and startup
- `README.md`, `docs/TERMUX_INSTALL.md` and `requirements.txt` document the Termux setup path.
- PR #118 is merged. The mainline includes `scripts/install_termux.sh`, `scripts/doctor_termux.sh`, `scripts/device_acceptance.py` and the safe-removal guide `docs/UNINSTALL.md`.
- Device acceptance passed on POCO F6 after the private-storage migration in PR #121. A full clean-install, upgrade, restart and recovery drill remains outstanding; rerun acceptance on the current `main` head before release.
- Verify fresh install, upgrade, restart and recovery without relying on hidden local state.
- Verify model files and local llama.cpp binary prerequisites with actionable diagnostics.
- Confirm startup does not silently start unwanted services or overwrite user data.

### G2 — Memory durability and privacy
- **Private Termux storage migration is integrated in PR #121:** memory, candidate queue, chats, tasks and module state are stored under `~/.personal_ai_brain/`. The migrator verifies copies before removing legacy copies and fails closed on conflicts, symlinks and unsafe file types. POCO F6 device acceptance after the migration passed, including private memory location/permissions and absence of known legacy shared stores. Full interrupted-migration and recovery drills remain outstanding.
- Exercise save, recall, update, archive, delete, backup and restore using temporary synthetic stores.
- Prove that backup restoration preserves record IDs, provenance and active/archive states.
- **External model privacy guardrails are integrated:** dynamic memory, prior-chat recall and user-authored skill descriptors are included only for an explicit LOCAL route. A second boundary at `controller_execute()` strips these blocks for non-local routes. A failed LOCAL route does not silently fall back to API/Gemini. The local semantic preview is a CLI operation and does not return memory text to a remote model.
- The active request and ordinary in-session conversation history are still part of the request when an external model is selected. This gate protects the separate persisted memory, cross-chat recall and user-authored skill context; it cannot prevent the user from submitting content to a chosen provider.
- Verify memory and prompts are never sent to embedding services outside loopback.
- Verify logs and diagnostics do not expose API keys, personal memory content or other secrets.
- Define and test behavior when memory file is missing, malformed, partially written or inaccessible.

### G3 — End-to-end task execution
- Test the complete path: request → task classification → plan → permission decision → tool execution → postcondition verification → user-facing result.
- Explicitly document and test that LOCAL mode currently disables model tool-calling; do not represent it as a fully offline agent until a bounded local tool path passes POCO F6 acceptance.
- Cover denied, confirmation-required, timeout, malformed tool result, partial completion and rollback cases.
- Prove side-effecting tools are never automatically retried after uncertain outcomes.

### G4 — Model routing and failure recovery
- Test empty choices, empty content, tool-call-only responses, malformed JSON, HTTP 429/5xx, timeout and provider disconnect.
- Verify cooldowns, fallback deduplication, manual model locks and state persistence.
- Ensure failed providers do not corrupt task state or memory.

### G5 — MCP and external services
- Keep unconfigured external servers disabled.
- For every future adapter, require explicit user consent, least-privilege scopes, secret isolation, process/network lifecycle controls, timeout handling and revocation tests.
- Do not mark the general external integration layer complete based only on the declarative catalog.

### G6 — Self-improvement safety
- Keep observation, proposal, review, implementation, tests and activation as distinct states.
- Require a reviewed patch and passing tests before any implementation can be activated.
- Never permit model-generated code to self-register or self-enable tools without the explicit authorization path.
- Test persistence and restart recovery of improvement events and proposals.

### G7 — POCO F6 device acceptance
- Run the clean-start and restart suite on the actual device.
- Verify local model startup, memory location, loopback ports, RAM headroom, CPU load, thermal behavior and long-session stability.
- Validate the dedicated embedding server separately from chat models.
- Confirm no personal data leaves the device except requests explicitly sent to the configured language-model provider.

## CI baseline

At the audited main commit `d1624989a9d88cd87c0f1efd84f0f013b2df9e0c`:
- PR #122 (`Fix slow local Qwen3 context preparation`) passed its Python 3.11/3.14 CI matrix; the reported full suite contained 792 tests with 3 skipped.
- Workflow: `.github/workflows/python-ci.yml`.
- CI compiles enumerated project/test modules, runs isolated unittest modules and runs full unittest discovery.
- CI uses a dummy OpenRouter key; it does not validate real API credentials, network availability, local GGUF files or Android process behavior.

A green CI run is necessary, not sufficient, for release. The latest full device-acceptance run recorded in this audit was after PR #121; repeat it on the current #122 main head.

The privacy-safe CLI dashboard PR #117 was merged into main at `d903e6cccfc8717ba6f89963e6252b2ad21b54b6`. Its pull-request CI run #1272 completed successfully. This confirms repository tests for that PR, not device acceptance.

PR #86 follow-up head `85f071f6c33b59f7c14e2c0cd859c8553d5af2c6` passed GitHub Actions run #832 (pull_request) on Python 3.11 and 3.14. Both jobs passed compilation, isolated unittest modules, targeted empty-response/cooldown checks T1–T8 and full unittest discovery. Regression coverage includes deterministic Goal Verifier checks for the read-only `tool_catalog` output (schema, risk/source/authorization values, confirmation flag, sorted unique names and self-entry), fail-closed handling of malformed policy values, a live Tool Bridge call whose final answer is preserved only after PASS, and structured result-size logging without logging result contents. This is repository CI evidence only, not device validation.

## Definition of done

The product may be called release-ready only when:
1. Every critical gate G1–G7 has recorded evidence.
2. All repository tests and CI checks pass on the release candidate commit.
3. No unresolved critical/high severity security or data-integrity defect remains.
4. The device acceptance suite passes on POCO F6.
5. Installation, configuration, backup/recovery and operator documentation match the actual implementation.
6. The final PR is reviewed and explicitly approved by Roman.

## Working protocol

- `main` remains authoritative.
- Work only in a dedicated branch and submit a PR against `main`.
- Keep changes narrow, evidence-based and test-backed.
- Never merge the PR without Roman's separate instruction.
- Report verified facts, blockers and unverified assumptions separately.


## Mobile browser dashboard candidate

The optional browser panel binds only to 127.0.0.1. The HTML root contains no
private data; the JSON endpoint requires a random session bearer token in the
Authorization header. The token is placed in the URL fragment (not sent in the
HTTP request), removed from the address bar after load, and never written to
server logs. Host, loopback client address, Origin and Fetch Metadata are
checked. API snapshots are re-sanitized before an allowlisted aggregate payload
is serialized. CSP uses a per-response script nonce; no CORS, external assets or
write methods are enabled.

This remains a device-acceptance candidate, not a release-accepted feature.
POCO F6 browser/Termux loopback behavior, Android lifecycle and touch layout
must be tested manually before release.
