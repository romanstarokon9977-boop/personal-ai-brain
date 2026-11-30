# Roadmap audit — sections 7–9

Audit baseline: `main` commit `d1624989a9d88cd87c0f1efd84f0f013b2df9e0c`  
Audit date: 2026-11-28  
Target runtime: POCO F6 / Android / Termux

This register reflects the current mainline implementation, not the original stale feature branches. A merged PR proves integration into GitHub `main`; it does not prove POCO F6 runtime acceptance. A roadmap item is not release-complete until its automated and device evidence exists.

## 7. Reliability and security

| Item | Integrated mainline evidence | Current status | Remaining release work |
|---|---|---|---|
| 7.1 Protected backups | PR #110: AES-256-GCM portable export, password verification, decrypt-to-staging, explicit-confirmation transactional restore and rollback journal; PR #98 hardens backup directory and snapshot race handling | Implementation integrated | Perform wrong-password, tamper, interrupted-restore and full restore drills on POCO F6; existing automatic local snapshots remain a separate plaintext store; transfer an independent encrypted copy off-device |
| 7.2 Integrity control | PR #90: read-only integrity inventory and backup checksum/schema checks; PR #98: backup symlink and replacement-race protection | Implementation integrated | Record a trusted code/config baseline; exercise malformed, missing, inaccessible and interrupted stores on device; SHA-256 sidecars are not an attacker-proof signature |
| 7.3 Confidentiality | PR #105: data classification, secret scanning and final external-dispatch guard; PR #115: one-request personal-data consent, ContextVar isolation and secret precedence | Core guardrails integrated | Pattern scanning is not exhaustive; review all logs, exports and future connectors; current user input and ordinary active-chat history may still be sent to a provider the user selects |
| 7.4 Action journal | PR #89 and #100: metadata-only hash-chained journal, bounded rotation and legacy migration; PR #108: Android HOME-anchored directory access; PR #109: module, MCP and guarded-update lifecycle events | Core journal integrated | Extend coverage to backup/restore and remaining CLI lifecycle events; run hardlink, symlink, tamper, rotation and migration acceptance on POCO F6; journal is tamper-evident for retained history, not hardware-backed |
| 7.5 Disaster recovery | PR #110: durable restore journal, private rollback copies, atomic per-file replacement and startup recovery before memory/MCP initialization | Transactional restore implementation integrated | Run power-loss/process-kill drills at each transaction phase on device; validate version compatibility and recoverability of all stores |

## 8. User interface and interaction

| Item | Integrated mainline evidence | Current status | Remaining work |
|---|---|---|---|
| 8.1 Unified dashboard | PR #117: compact read-only Termux dashboard with renderer-level sanitization and aggregate-only output | CLI dashboard integrated | Verify display and commands on POCO F6; graphical refresh/approval queue is not part of the current CLI feature |
| 8.2 Task management | PR #111: priority levels, priority-first ordering and audited persistence; existing task pause/resume and verification flows | Core task controls integrated | Plan editing, deadlines, consolidated approvals and cancellation/stop verification |
| 8.3 Memory visualization | PR #112: local read-only single-record provenance cards; existing explicit candidate review and memory lifecycle | Provenance inspection integrated | Searchable lifecycle UI, proposed-change diff/approval view, archive and expiry controls |
| 8.4 Operating modes | PR #114: session-scoped modes with filtered tool allowlists and final Tool Bridge enforcement | Mode enforcement integrated | Persist per-chat profiles; validate every mode and tool class on device; mode selection does not grant authorization |
| 8.5 Mobile optimization | PR #117: compact Termux interface designed for narrow screens | CLI optimization integrated | POCO F6 usability/accessibility acceptance; touch-first graphical dashboard is deferred, not a release prerequisite |

## 9. Future direction

| Item | Integrated mainline evidence | Current status | Remaining work |
|---|---|---|---|
| 9.1 Modular ecosystem | PR #113: strict declaration-only versioned module manifest and dependency contract | Contract foundation integrated | Sandboxed loader, signed packages, lifecycle hooks, install/uninstall and compatibility testing |
| 9.2 Portability | PR #110: encrypted bundle for memory, tasks and optional module state; authenticated verify and staging decrypt | Core data export integrated | Settings/history completeness, path remapping, migration and second-device import/restore |
| 9.3 Local/cloud intelligence | Existing LOCAL/API/Gemini/llama.cpp routes; PR #105/#115 privacy gates and explicit one-request consent | Guarded routing integrated | Explicit task/privacy/cost/latency policy; the LOCAL adapter can transport tool schemas, but Brain's LOCAL multi-step agent workflow remains disabled pending end-to-end Qwen3/POCO F6 acceptance; local chat is not a fully offline agent |
| 9.4 Provider independence | PR #116: typed adapter registry, normalized error taxonomy and controller-level routing through adapters | Adapter foundation integrated | Expand provider conformance and real-provider failure tests; external service reliability remains outside repository CI |
| 9.5 Standalone product | PR #118 merged: README, install guide, installer, diagnostics, safe-removal guide and device acceptance script integrated | Mainline installation/diagnostics path integrated; POCO F6 acceptance passed after PR #121 | Repeat acceptance on current #122 head; complete clean-install, upgrade, restart and recovery drills on POCO F6 |

## Mainline integration map

The following replacement PRs are merged into `main`:

- #89 — privacy-preserving action journal
- #90 — read-only integrity audit
- #98 — backup-directory and restore-verification hardening
- #100 — hash-chained bounded action journal
- #105 — privacy classification and external-dispatch guardrails
- #108 — Android audit-directory access fix
- #109 — module/MCP/update lifecycle audit coverage
- #110 — encrypted backups and transactional recovery
- #111 — audited task priority controls
- #112 — local read-only memory provenance cards
- #113 — strict versioned module contract
- #114 — enforced session operating modes
- #115 — one-request cloud consent
- #116 — provider adapter registry and normalized failures
- #117 — privacy-safe compact mobile dashboard

Superseded historical branches must not be merged: #91–#97, #101–#103. PR #104 was closed as an optional browser-dashboard feature outside the current core release scope; the compact CLI dashboard is already integrated in #117. PR #106 was closed as superseded by the clean mainline installer candidate #118.

## Remaining release sequence

1. Run `python scripts/device_acceptance.py --require-main` on POCO F6 at current `main` commit `d1624989a9d88cd87c0f1efd84f0f013b2df9e0c`; review every warning and failure.
2. Complete clean-install, upgrade, restart and interrupted-startup/recovery drills using a safe test setup that does not overwrite live memory or backups.
3. Exercise encrypted backup verification, wrong-password rejection, tamper detection and interrupted restore/rollback with synthetic test data.
4. Complete targeted device checks for memory lifecycle, audit journal, task/mode permissions and provider failure handling.
5. Establish and verify the trusted code/config integrity baseline; `CODE_BASELINE_NOT_CONFIGURED` remains an explicit warning until a baseline is configured and checked.
6. Keep the retired `multilingual-e5-small` embedding service on port 8090 outside active acceptance; any replacement requires a separate benchmark and explicit approval.
7. Update this register with exact commit, CI evidence, device results and remaining blockers. Do not mark the product release-ready while any critical gate is unverified.

## Acceptance and safety rules

- GitHub `main` is authoritative; rebuild work from current `main`, never merge stale stacked branches.
- Never commit memory, prompts, tool arguments/results, credentials, local exports or private logs.
- Module manifest validation does not execute entrypoints or grant permissions.
- Operating modes do not bypass the existing authorization/confirmation policy.
- Encrypted restore must not overwrite live stores without a separate reviewed transaction and explicit confirmation.
- The pre-migration canonical memory path under Android shared storage was not equivalent to Termux-private storage. PR #121 moved active stores into `~/.personal_ai_brain`; POCO F6 acceptance after that migration reported private memory storage and no known legacy shared stores. Repeat the check at the current release candidate and retain the rule that no private memory, prompts, credentials or logs enter GitHub.
- CI is necessary but does not replace runtime, backup, recovery and privacy acceptance on POCO F6.
- Report verified facts, warnings and unverified assumptions separately.


## Current reconciliation — 2026-11-30

This section supersedes the older commit baseline and device-evidence claims above. Current `main` is `6ba0f83e4993c5659886a0bace002d98e959a21e`.

### Current device evidence

- POCO F6 synchronized to current `main` (`6ba0f83e`) from `245502b4`; pre-update Git bundle created; Brain restarted; private runtime storage reported ready; 45 memory records loaded; MCP filesystem server started.
- `python -m unittest -v test_local_context_performance` passed 5/5 on the phone.
- This is a focused test only. Full device acceptance and full-suite execution on current `main` remain outstanding.
- Large synthetic Qwen3 context stress timed out at 240 seconds. The request used synthetic data only; no private memory or external provider. A short separate synthetic inference passed all nine architecture-rule checks, but does not validate large-context performance.

### Updated interpretation of sections 7–9

| Area | Current interpretation | Remaining acceptance / scope |
|---|---|---|
| 7.1 Protected backups | AES-256-GCM export and transactional restore are integrated | Wrong-password, tamper, interrupted restore and full recovery drills on POCO F6; keep independent encrypted copy off-device |
| 7.2 Integrity control | Read-only inventory and checksum/schema checks are integrated | Trusted code/config baseline and device tamper/missing/corrupt-store tests; SHA-256 sidecars are not signatures |
| 7.3 Confidentiality | Core external-dispatch and one-request consent guards are integrated | Review logs/exports/connectors; current user input and ordinary active-chat history may still be sent to a provider explicitly selected by the user |
| 7.4 Action journal | Hash-chained metadata journal and lifecycle events are integrated | Backup/restore event coverage plus hardlink, symlink, tamper, rotation and migration tests on device |
| 7.5 Disaster recovery | Transactional restore and subprocess-interruption regressions exist in CI | Actual Android process-kill/power-loss drills and version-compatibility recovery remain |
| 8.1 Dashboard | Read-only CLI dashboard integrated | POCO F6 display and command smoke test; graphical approval queue remains optional/deferred |
| 8.2 Task management | Priority, pause/resume, checkpoint and verification foundations integrated | Plan editing, deadlines, consolidated approvals, cancellation and stop verification |
| 8.3 Memory visualization | Read-only provenance inspection integrated | Searchable lifecycle UI and proposed-change diff/approval view |
| 8.4 Operating modes | Session-scoped modes and final Tool Bridge allowlists integrated | Per-chat persistence and device validation for every mode/tool class |
| 8.5 Mobile optimization | Compact Termux dashboard integrated | Accessibility/usability acceptance; touch-first browser UI remains deferred |
| 9.1 Modular ecosystem | Strict declaration-only module contract integrated | Sandboxed loader, signed packages, lifecycle hooks and compatibility testing are future work |
| 9.2 Portability | Encrypted export of memory/tasks/optional module state integrated | Settings/history completeness, path remapping and second-device import are future work |
| 9.3 Local/cloud intelligence | Privacy-guarded LOCAL/API/Gemini routing integrated | LOCAL tool-calling disabled pending Qwen3 device acceptance; legacy `multilingual-e5-small` embedding provider deprecated and excluded from active runtime; explicit task/privacy/cost/latency policy remains |
| 9.4 Provider independence | Typed adapter registry and normalized failures integrated | Broader provider conformance and live-provider tests remain external to CI |
| 9.5 Standalone product | Installer, diagnostics, uninstall guide and acceptance script integrated | Repeat full acceptance on current main; clean install/upgrade/restart/recovery drill remains |

### Superseded work

PR #126 was closed without merging because its older Moral Core branch diverged from current `main`. The current owner-authority controller already classifies administrator deflection and has dedicated runtime tests. Do not revive or merge the old branch.

### Release scope boundary

The minimal release target is a reliable, privacy-guarded Termux assistant with local chat, cloud routing by explicit choice, controlled tools, persistent memory and verified backup/recovery. It is not a fully offline autonomous agent. Generic external MCP services, signed/sandboxed module loading, automatic semantic-memory lifecycle and autonomous code deployment are future capabilities unless separately specified and accepted.

No feature should be enabled on the live phone solely to make a roadmap row read “complete”. Device validation must use synthetic data and preserve existing model services and private memory.
