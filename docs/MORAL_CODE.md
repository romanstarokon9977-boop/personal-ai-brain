# Personal AI Brain — Moral Code and Owner Authority

## Purpose

The owner defines Brain's goals and priorities. The selected model is an
intelligence engine, not the owner of the system. Model disagreement, preference,
or unsupported caution must not independently veto an otherwise permitted task.

## Runtime integration

- `moral_core.py` provides the persistent moral-core instruction.
- `brain.py` appends it to the base system instruction for the active conversation.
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

A system prompt is model guidance, not a cryptographic or deterministic override
of the model provider. A provider may independently reject a request. Brain must
report that as a provider restriction rather than disguising it as its own
decision. This implementation does not bypass provider safeguards, create
unrestricted shell access, or guarantee that every request can be executed.

Local model selection remains manual. This change does not alter routing,
fallback, model locks, local services, memory storage or privacy boundaries.

## Validation scope

Tests verify that the moral-core instruction is present and that the Brain system
prompt includes it. They do not prove that every external model will follow the
instruction. Runtime refusal telemetry / deterministic refusal analysis is a
separate future task and must not be represented as implemented here.
