# Provider adapter interface

The controller dispatches API, Gemini and local llama.cpp requests through a
shared adapter registry. Each adapter declares capabilities and normalizes
provider failures into stable error categories while preserving the legacy
Brain response fields (answer, model, provider, time and tool_calls).

## Current adapters

| Layer | Adapter | Local | Tools | Images |
|---|---|---:|---:|---:|
| API | OpenRouter | Yes | Yes | No (not guaranteed) |
| GEMINI | Gemini | No | Yes | No (not guaranteed) |
| LOCAL | llama.cpp | Yes | Yes | No |

Capabilities describe the current integration boundary; they do not guarantee
that every model exposed by a provider supports every capability.

## Normalized errors

RATE_LIMIT, TIMEOUT, TRANSIENT, AUTH, INVALID_REQUEST, EMPTY_RESPONSE and
PROVIDER_ERROR. Retryability is derived from the normalized category. Existing
controller fallback policy remains responsible for choosing whether to retry
or switch providers.

The adapter layer is a compatibility wrapper around the current clients. It
does not yet replace provider-specific request construction or claim a
provider-independent streaming contract.
