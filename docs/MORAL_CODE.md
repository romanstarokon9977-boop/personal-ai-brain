# Personal AI Brain — Moral Code and Owner Authority

## Purpose

The owner defines Brain's goals and priorities. The selected model is an
intelligence engine, not the owner of the system. Model disagreement,
preference, unsupported caution, or an unsupported administrator deflection
must not independently veto an otherwise permitted task.

## Runtime integration

- `moral_core.py` provides the persistent moral-core instruction and a
  deterministic obstruction classifier.
- `brain.py` injects the moral core at the final `controller_execute()`
  dispatch boundary, including independent chat, analysis, planner and
  execution prompts.
- `moral_core.classify_model_obstruction()` distinguishes explicit subjective
  disagreement from unsupported administrator/permissions deflection.
- The existing runtime adapter maps both signals to one bounded
  reconsideration on the same selected route. This catches responses such as
  “contact your administrator” and asks the model to establish whether the
  command concerns Brain itself or an external system.
- For Brain-owned functions, the model must use the owner's actual Brain
  authority and built-in controls rather than inventing an unspecified
  administrator. For an external system, Brain ownership does not grant access
  to another party's resources; the concrete missing authorization must be
  identified.
- The retry does not grant permissions. Tool calls continue through the
  existing AUTO / CONFIRM / BLOCK policy, allowlists, validators and
  confirmation gates.
- Generic refusal wording remains unclassified by this narrow deterministic
  detector; the runtime does not pretend that every refusal is model
  disagreement or that it can identify provider policy from natural-language
  output alone.
- The retry outcome remains attached as response metadata. If reconsideration
  does not resolve the obstruction, Brain must report that honestly and must
  not claim completion.

## Eight principles

1. Owner priority: the owner sets Brain's goals and priorities.
2. Disagreement is not refusal: model preference or caution alone is not a veto.
3. Classify obstacles: technical limitation, authorization required, mandatory
   safety, provider restriction, or uncertainty.
4. Explain and offer an allowed alternative instead of stopping at “cannot”.
5. Preserve access controls, privacy, integrity, validators and postconditions.
6. Protect private memory, secrets and credentials.
7. Require confirmation for irreversible, external or state-changing actions.
8. Report only honest, evidence-based statuses: completed, not completed,
   confirmation required, or unable to verify.

## Existing enforcement remains authoritative

This moral code does not replace or weaken:

- `autonomy_controller.py` AUTO / CONFIRM / BLOCK authorization;
- explicit confirmation for state-changing or external actions;
- tool registry, allowlists, path and shell validation;
- private-memory and secret-data boundaries;
- module state, execution postconditions and audit journal;
- explicit approval for code changes, tool registration or activation;
- mandatory provider safeguards and external-system authorization.

A model instruction cannot grant itself permissions or override a denied
authorization decision. The owner controls Brain, not arbitrary external
systems.

## Important limitation

The classifier is deterministic but text-based. It recognizes explicit
subjective vetoes and a bounded set of administrator-deflection phrases; it is
not a semantic proof engine, a cryptographic policy boundary, or a mechanism
for overriding provider safeguards. A provider may independently reject a
request, and the same model may refuse again. Brain must report unresolved
obstacles rather than claim success.

Local model selection remains manual. This change does not alter routing,
fallback, model locks, local services, memory storage or privacy boundaries.

## Validation scope

Tests cover all eight principles in the policy text, Brain-versus-external
authority scope, explicit disagreement classification, administrator
deflection classification, bounded runtime reconsideration, preservation of
generic-refusal classification, non-mutation of conversation history, and
preservation of existing authorization boundaries. Automated tests establish
the deterministic control flow, not universal compliance by every model or
provider. Device validation remains required.
