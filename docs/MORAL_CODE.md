# Personal AI Brain — Moral Code and Owner Authority

## Purpose

The owner defines Brain's goals and priorities. The selected model is an
intelligence engine, not the owner of the system. Model disagreement, preference,
or unsupported caution must not independently veto an otherwise permitted task.

## Runtime integration

- `moral_core.py` provides the persistent moral-core instruction.
- `brain.py` injects it at the final `controller_execute()` dispatch boundary, so
  independent chat, analysis, planner and execution prompts receive the same code.
- `owner_authority_controller.py` is the deterministic runtime policy layer.
  It maps actual tool-registry and `autonomy_controller.py` decisions into
  `ALLOW`, `NEEDS_CONFIRMATION`, `BLOCKED_AUTH`, `BLOCKED_MANDATORY`,
  `TECHNICAL_LIMITATION`, `PROVIDER_LIMITATION` and `UNCERTAIN` outcomes.
- Model-generated generic refusals, subjective objections and administrator
  deflections are classified as `MODEL_OBJECTION`, not as proof of a real
  restriction. Brain performs exactly one reconsideration on the same selected
  model route. The retry uses the same tool definitions and all requested tools
  still pass through the existing AUTO / CONFIRM / BLOCK authorization path.
- If the model repeats the objection, Brain reports `UNCERTAIN` / `НЕ УДАЛОСЬ
  ПРОВЕРИТЬ` and does not invent an authorization, safety or provider block.
- A provider limitation is recognized only from explicit provider metadata;
  model prose that says "policy" or "not allowed" is not provider evidence.
- The controller is also used at the tool authorization boundary. It does not
  grant permissions: the existing autonomy controller remains the source of
  execution decisions. Tool failures and unverified postconditions produce
  explicit truthful statuses and cannot be presented as successful completion.
- The retry does not switch local models, change provider routing, grant new
  permissions, disable confirmation gates or bypass provider safeguards.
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
