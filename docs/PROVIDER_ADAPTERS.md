# Provider adapter interface

The controller dispatches API, Gemini and local llama.cpp requests through a
shared adapter registry. Each adapter declares immutable capability metadata
and normalizes provider failures into stable categories while preserving the
legacy Brain response fields (answer, model, provider, time and tool_calls).

## Current adapters

| Layer | Adapter | Local | Tools | Images | Streaming |
|---|---|---:|---:|---:|---:|
| API | OpenRouter | No | Yes | Not guaranteed | No |
| GEMINI | Gemini | No | Yes | Not guaranteed | No |
| LOCAL | llama.cpp | Yes | Transport; optional bounded Qwen3 pilot only | No | No |

Capabilities describe adapter transport, not end-to-end product acceptance.
The LOCAL adapter can forward a `tools` schema and normalize returned
`tool_calls` at the adapter boundary. The normal Brain runtime still uses
`run_with_tools()` with LOCAL tools disabled. Stage B adds an **opt-in pilot**
(`enable_local_tool_pilot=True` when calling `run_with_tools()`), restricted to
`layer=LOCAL`, `model=qwen3`, and the existing registered read-only `git_inspect`
tool. Its single native tool call runs through the existing Owner Authority,
Tool Bridge, Verifier, Goal Verifier and Action Audit. The pilot refuses extra
calls, non-JSON-object arguments and unknown operations; limits the displayed
tool output to 1500 characters; and performs at most one final text-only model
request. A failed or unverified tool result may not be presented as verified.
It neither modifies the default LOCAL route nor enables LOCAL multi-step task
execution. On-device latency and functionality acceptance on POCO F6 remain
required before making the feature default. Capabilities do not guarantee that every model exposed by a
provider supports every capability. This layer does not yet define
provider-independent streaming or image transport.

## Normalized errors

- RATE_LIMIT — HTTP 429 or quota/rate-limit response
- TIMEOUT — timeout or HTTP 408
- TRANSIENT — HTTP 5xx
- AUTH — authentication or missing API key
- INVALID_REQUEST — malformed/unsupported request
- EMPTY_RESPONSE — provider returned no answer or tool calls
- PROVIDER_ERROR — unclassified provider failure
- PROVIDER_NOT_REGISTERED — controller layer has no adapter

Only RATE_LIMIT, TIMEOUT and TRANSIENT are marked retryable. The existing
controller fallback policy remains responsible for deciding whether to retry
or switch providers.

## Registry rules

- Provider layer keys are normalized to uppercase.
- Duplicate layer registration is rejected; adapters cannot silently replace
  an existing provider.
- Adapter names, capability metadata and callables are validated at registration.
- Provider calls and malformed adapter responses are converted to stable
  failures without leaking exception text.
- The registry is populated explicitly at startup; there is no dynamic module
  loading, plugin discovery, or arbitrary import execution.

This is a compatibility wrapper around current clients. Provider-specific
request construction remains in the existing ask_* functions.
