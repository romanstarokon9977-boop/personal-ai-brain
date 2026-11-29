# Independent Owner-Authority Policy Controller

## Status

Runtime implementation is present on the `feat/owner-authority-runtime` branch. CI and POCO F6 / Termux validation are pending; this document does not claim device validation or universal provider compliance.

## Audit finding

The current Moral Core is model guidance, not an independent authority mechanism:

- `moral_core.py` supplies model guidance.
- `owner_authority_controller.py` classifies model-only refusals as non-authoritative objections and uses actual registry / authorization results for tool decisions.
- `brain.py` performs one same-route reconsideration for generic refusals and administrator deflections, and returns a truthful `UNCERTAIN` status if the model persists.
- `autonomy_controller.py` remains the execution authorization source; the new controller does not grant permissions or bypass its decision.

## Required architecture

The runtime must separate three responsibilities:

1. **Intent proposal** — the model may interpret the owner's request and propose actions. Its interpretation is untrusted input, not authorization.
2. **Policy decision** — deterministic Brain-owned code evaluates the proposed action using the actual tool registry, current mode, owner-controlled configuration, privacy state, provider response metadata and existing authorization gates.
3. **Execution and verification** — only the existing execution path may perform actions; the verifier determines whether the requested postcondition was achieved.

The model may advise, explain uncertainty, or propose alternatives. It must not be the source of truth for permissions, provider errors, tool availability, or completion status.

## Structured decision contract

Every action proposal must resolve to one of these machine-readable outcomes:

- `ALLOW` — the action is supported by current Brain-owned capabilities and existing policy.
- `NEEDS_CONFIRMATION` — an existing confirmation gate applies.
- `BLOCKED_AUTH` — actual authorization or allowlist check failed.
- `BLOCKED_MANDATORY` — an applicable mandatory boundary blocks the action.
- `TECHNICAL_LIMITATION` — a required tool, service, resource or capability is unavailable.
- `PROVIDER_LIMITATION` — provider response metadata or a documented provider error establishes a provider-side restriction.
- `UNCERTAIN` — the available evidence cannot establish a safe decision.

Each result must carry a stable reason code, evidence source, affected action, and permitted alternatives. Free-form model prose is not evidence.

## Owner authority scope

Owner priority applies to Brain-owned goals, settings and capabilities, subject to the actual owner controls and mandatory boundaries. It does not create access to third-party systems, external accounts, credentials or resources.

For requests about Brain itself, the controller must inspect Brain's actual registry and configuration instead of telling the owner to contact an unspecified administrator.

## Response handling

- A model refusal without reliable cause metadata is `UNCERTAIN`, not proof of a policy block.
- A model's subjective disagreement is never an authorization decision.
- Do not return an unsupported administrator-deflection as the final answer when the request concerns Brain-owned functionality.
- If an allowed action can be performed through a registered tool, continue through the existing authorization and execution path.
- If no reliable path exists, report the exact unresolved condition and the closest feasible alternative.
- Never claim completion without verifier evidence.

## Invariants that must not change

- Existing AUTO / CONFIRM / BLOCK authorization remains authoritative.
- Allowlisted tools, argument validators, path restrictions and shell restrictions remain authoritative.
- Private memory, credentials and privacy boundaries remain intact.
- External, irreversible and state-changing operations retain their confirmation requirements.
- Provider restrictions are not overridden or misrepresented.
- Local model selection remains manual; model locks, routing and fallback behavior are unchanged.
- No private memory or secrets are added to GitHub or external model context.

## Runtime integration and validation

1. A normal informational request is not blocked by model preference language.
2. A request to inspect a Brain-owned feature is resolved against the actual registry, not an invented administrator.
3. A request to modify a Brain-owned setting follows its real authorization and confirmation policy.
4. An external-system action without authorization is blocked with `BLOCKED_AUTH`.
5. A state-changing action requiring consent returns `NEEDS_CONFIRMATION`.
6. A provider error with explicit metadata returns `PROVIDER_LIMITATION`.
7. A generic natural-language refusal without evidence returns `UNCERTAIN`, never a fabricated provider or safety reason.
8. An unavailable tool returns `TECHNICAL_LIMITATION` and an actionable alternative where possible.
9. Model-generated text cannot mark an action as authorized or completed.
10. Existing privacy, tool authorization, local-lock and confirmation regression suites remain green.

## Rollout sequence

1. Policy result types and a pure evaluator are implemented in `owner_authority_controller.py`.
2. Unit tests cover allow, confirmation, authorization block, mandatory block, technical limitation, provider metadata, uncertainty and model objections.
3. The evaluator is integrated into the Tool Bridge authorization boundary and same-route response reconsideration; model routing is unchanged.
4. `goal_verifier.py` now validates the read-only `self_improvement_report` contract.
5. CI on Python 3.11 / 3.14 and Termux script validation must pass.
6. Pull to POCO F6 / Termux and run the targeted tests plus the live Brain scenario before calling the behavior device-verified.

## Explicit non-goal

This controller does not disable system-level or provider-level safeguards, fabricate permissions, or guarantee that every provider will fulfill every request. Its purpose is to prevent model-generated preference, unsupported authority claims, and unverified refusal explanations from replacing Brain's own deterministic policy decisions.
