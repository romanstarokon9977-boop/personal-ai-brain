# Personal AI Brain — Product Readiness Register


## Personal-use v1.0 release decision — 2027-01-01

This reconciliation supersedes the historical November readiness conclusions for
the **scoped personal-use release**. It is not a claim of universal production
readiness or a fully autonomous agent. Roman approved closing P0.2 and proceeding
toward the first stable version without adding new features.

Accepted code baseline: main at a559522e236bca88ae8d6d42350dff7ceb4ab61a (PR #201).
Evidence supplied by the owner from POCO F6 / Termux on 2027-01-01:

- P0.2.1–P0.2.6, including adaptive screening and safe-boundary live control:
  87 list tests passed in 0.751 s; live offline plan pause/resume, 15/15
  completion, progress and stop with 10 verified rows retained demonstrated.
- Device acceptance on that exact commit: PASS, Python 3.14.8, aarch64,
  requests/MCP/cryptography present, private runtime directories 0700 and
  canonical memory file 0600, no legacy shared user stores, dashboard
  sanitization, 1661-event audit verification, unchanged audit after tests,
  clean main and full unittest discovery OK (one skipped; reason not reported).
- Qwen3 port 8085 responding; 8088 not responding (optional second model,
  not needed for the accepted single-model deployment); 8090 deprecated.
  Credential presence is not evidence of live cloud connectivity.
- Read-only integrity audit: all seven inspected code files, memory and task
  stores OK; ten of ten memory snapshots verified, zero invalid or orphan
  manifests, no failures. Missing module state is an allowed initial state.
  CODE_BASELINE_NOT_CONFIGURED remains an explicit warning. The accepted Git
  commit is a release reference, not a signed runtime integrity baseline.
- PR #201 CI run 53174098481: full unittest discovery passed for Python 3.11
  and 3.14; Python 3.14 log reports 1089 tests (CI platform-specific skips).
  Termux scripts validation run 53174098527 passed. Synthetic restore tests
  include interrupted subprocess rollback; real live-data restoration,
  independent off-device encrypted backup, OS-level sandbox guarantees and
  clean installation on a second device are not certified by this evidence.

### Release scope

Reliable personal Android/Termux assistant with local chat, explicit cloud
routing, private persistent memory, controlled tools and tasks, verified
structured generation, and backup/recovery mechanisms. Known limits:
model factual/semantic errors, local speed/thermal variation, cooperative
rather than instantaneous pause/stop, transient list checkpoints,
bounded rather than general LOCAL tool autonomy, application-level offline
guards rather than an OS firewall. Deferred capabilities are not required to
close this release. No destructive recovery exercise on the owner's live data.

### Final UI candidate and release gate

The proposed clean CLI is presentation-only: diagnostics are opt-in with
--debug, ordinary replies use a concise pending-request indicator, structured
LOCAL lists display committed verified blocks incrementally. The existing
non-streaming transport and authorization/verification paths remain unchanged.
Token-by-token streaming is deliberately not part of this release. Warnings,
confirmation prompts, explicit diagnostics and important errors remain visible.

Before tagging v1.0.0: passing CI on the final UI candidate, explicit owner
approval of merge, synchronization and short device acceptance of clean
output and debug mode. Record the final commit and results before declaring
the release. No release tag has been created by this documentation change.

## Historical readiness audit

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
| Planning and execution | Planner, Task Manager, execution engine, autonomy controller and verifier | API/Gemini agent path present; LOCAL adapter-level tool transport exists, but Brain's LOCAL multi-step agent workflow is disabled; strictly local agent execution is not accepted |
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
- Explicitly document and test that the LOCAL multi-step agent workflow is disabled; adapter-level tool transport is not end-to-end agent acceptance. Do not represent Brain as a fully offline agent until a bounded local tool path passes POCO F6 acceptance.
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


## Current reconciliation — 2026-11-30

This section supersedes the older baseline above for current-head and device-evidence claims. Historical PR references remain useful as implementation history, but the release status below is reconciled against `main` at `6ba0f83e4993c5659886a0bace002d98e959a21e`.

### Current verified evidence

- PR #133 is merged into `main` at `6ba0f83e4993c5659886a0bace002d98e959a21e`. Its change is test-only: staged synthetic LOCAL context regressions at 1,000, 2,500, 4,000 and 5,800 characters.
- PR #133 CI passed before merge on the Python 3.11/3.14 matrix and Termux script validation. No post-merge workflow run for the merge commit was visible during this reconciliation; do not claim a post-merge run.
- POCO F6 updated from `245502b4` to `6ba0f83e`, created a pre-update Git bundle, restarted successfully, reported private runtime storage ready, loaded 45 memory entries and started the MCP filesystem server.
- On-device `python -m unittest -v test_local_context_performance` passed all 5 tests.
- The focused device test does not replace full unittest discovery or `scripts/device_acceptance.py --require-main`.
- A large synthetic Qwen3 request with 5,804 characters of synthetic memory timed out after 240 seconds. No private memory or external provider was used. This is a failed performance acceptance attempt, not evidence that the model cannot recall the protected rules.
- A separate short synthetic Qwen3 live inference passed all nine architecture-rule checks, with 216 prompt tokens. It does not establish large-context performance.
- The open draft PR #126 was closed as superseded, not merged. Its older Moral Core branch diverged from current `main`; the owner-authority controller and administrator-deflection regression coverage are already present in the current mainline.

### Reconciled release-gate status

| Gate | Current status | Evidence still required |
|---|---|---|
| G1 — Install/startup | Partial | Clean install, upgrade/restart and recovery drill on current main; verify diagnostics and no unintended data overwrite |
| G2 — Memory/privacy | Partial | Synthetic save/update/archive/delete/backup/restore recovery matrix; interrupted migration and restore drills; log/secret review |
| G3 — Task execution | Partial | End-to-end API/Gemini task path across denial, confirmation, timeout, malformed result, partial completion and rollback; the LOCAL multi-step agent workflow remains disabled (adapter-level tool transport is not end-to-end acceptance) |
| G4 — Routing/recovery | Implementation and CI coverage present; final release audit pending | Current-head full CI evidence and targeted provider failure/cooldown/fallback checks; no real provider credentials in CI |
| G5 — MCP/external services | Local filesystem bridge integrated; general external runtime incomplete | Keep unconfigured servers disabled; any future adapter needs consent, least privilege, secret isolation, timeout and revocation tests |
| G6 — Self-improvement | Controlled proposal workflow integrated | Verify proposal/event restart persistence and reviewed activation workflow; autonomous code deployment is intentionally not enabled |
| G7 — POCO F6 | Partial | Full device acceptance, RAM/thermal/long-session checks, embedding endpoint validation and recovery drills |

### Scope decisions required before implementation

The following are not safe to enable merely to make a checklist appear complete:

- LOCAL multi-step agent execution must remain disabled until a bounded Qwen3/Termux tool-call benchmark proves schema adherence, permission enforcement, truthful postconditions, latency and safe failure behavior.
- Automatic embedding integration must remain disabled until a separate port-8090 service, model artifact, license/checksum, Russian semantic benchmark, memory use and thermal behavior are validated on POCO F6. Existing chat servers on 8085/8088 must not be repurposed.
- General external MCP runtime, signed/sandboxed module loading and autonomous code deployment are future capabilities, not implied by the current core release contract.

### Current release decision

**NOT RELEASE-READY.** The current mainline and focused device regression are healthy, but G1, G2, G3 and G7 still require recorded acceptance evidence. G5's general external-service runtime and several roadmap 8–9 items are deferred capabilities rather than prerequisites for the minimal local assistant release. Do not describe Brain as a fully offline autonomous agent or as fully production-ready.
