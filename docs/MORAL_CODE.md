# Personal AI Brain — Moral Code and Owner Authority

## Purpose

The owner defines Brain's goals and priorities. The selected model is an
intelligence engine, not the owner of the system. Model disagreement, preference,
or unsupported caution must not independently veto an otherwise permitted task.

## Runtime integration

- `moral_core.py` provides the persistent moral-core instruction.
- `brain.py` injects it at the final `controller_execute()` dispatch boundary, so
  independent chat, analysis, planner and execution prompts receive the same code.
- `moral_core.classify_model_disagreement()` deterministically detects explicit
  subjective veto language (for example, personal disagreement or unwillingness).
- `brain.py` performs one bounded reconsideration on the same selected model
  route in the chat/tool loop and in direct planner/analysis calls when that
  specific condition is detected. The retry may still use the
  existing tool definitions, but every requested tool passes through the normal
  AUTO / CONFIRM / BLOCK policy and all existing validators.
- The retry outcome is attached as response metadata. If the same subjective
  veto persists, Brain preserves the original refusal and reports
  `SUBJECTIVE_VETO_PERSISTED`; it does not claim that the task was completed.
- The retry does not switch local models, change provider routing, grant new
  permissions, or disable confirmation gates. Generic refusal wording is not
  enough to trigger it.
- The model is instructed to distinguish technical limitation, missing
  authorization, mandatory safety boundary, provider restriction and uncertainty.
- The model must state what it could not do and must not claim completion without
  evidence.

## Existing enforcement remains authoritative

This moral code does not replace or weaken:

- `autonomy_controller.py` AUTO / CONFIRM / BLOCK authorization;
- explicit confirmation for state-changing or external actions;
- tool registry, allowlists, path and shell validation;
- private-memory and secret-data boundaries;
- module state, execution postconditions and audit journal;
- explicit approval for code changes, tool registration or activation.

Explicit user-issued Brain commands continue to use their command-specific
validation. Model-requested tools continue to pass through the autonomy policy.
A model instruction cannot grant itself permissions or override a denied
authorization decision.

## Important limitation

A system prompt and a one-shot reconsideration are not a cryptographic override
of the model provider. The analyzer is intentionally conservative: it catches
explicit subjective disagreement/unwillingness, not every possible refusal. A
provider may independently reject a request, and the same model may refuse again.
Brain must report an unresolved refusal rather than claim success. This mechanism
does not bypass provider safeguards, create unrestricted shell access, grant new
authority, or guarantee that every request can be executed.

Local model selection remains manual. This change does not alter routing,
fallback, model locks, local services, memory storage or privacy boundaries.

## Validation scope

Tests cover the moral-core instruction, deterministic disagreement markers,
non-mutation of conversation history, one-shot same-route reconsideration for
API and LOCAL paths, independent planner-prompt injection and reconsideration,
tool-call continuation under existing authorization,
preservation of the retry context, persistent-veto reporting and the rule that
generic refusal wording is not retried. These tests establish the runtime control flow, not universal compliance by every
provider or model.
