# LOCAL cold-start optimization (B.4)

Baseline on POCO F6, main 31cc6674: first greeting 766 prompt tokens, 0 cached,
95.44 s; subsequent short requests 13.26 s and 10.63 s, 701/780 and 707/743
cached respectively. These are physical observations, not a guaranteed SLA.

This change translates only the existing compact built-in LOCAL guidance
to English, retaining the safety, authorization, privacy, provider boundaries
and evidence requirements. The canonical Russian instructions, owner-authored
records, runtime checks, token budget and CPU settings remain unchanged.
The user-facing answer language is not changed. Unit tests are structural;
behavior and token savings must be measured on the device before acceptance.

## Acceptance

After updating and starting Qwen3, submit requests individually:
1. Привет
2. Ответь одним словом: готов
3. Как дела?
4. Можно ли утверждать, что задача выполнена, если результат не проверен? Ответь кратко.

Record template_tokens, cached_tokens, prompt_ms, predicted_ms and wall time.
Compare cold/warm timings to baseline. Check actual answer language and
verification principle. Do not claim the cold target or general compliance
from a single greeting.

## KV persistence boundary

No persistent slot cache is enabled. A llama.cpp slot may contain private
owner rules, conversation history, token IDs and KV tensors; it must be
treated as sensitive data. First inspect installed server help for slot
save/restore capability. A future opt-in implementation requires a synthetic
public-prefix-only cache, exact binary/model/template identity validation,
private storage, integrity verification, safe invalidation, explicit ownership
and a tested no-private-data path. No saved live conversation slot.

## Integrated public-prefix persistence (PR)

The normal Qwen3 startup prepares a cache under private Termux runtime storage.
The seed process uses a separate loopback port (18085), a random API key,
only public checked-in instructions and a synthetic user message. Save is
called only on that process, which is stopped before the cache is published.
The working server receives a 0500 directory and 0400 cache/manifest and calls
restore only. This prevents normal filesystem writes by the unprivileged
server, not malicious same-UID/root code. Never save a live slot.

The cache identity hashes the full GGUF, server binary, adjacent shared
libraries, launch arguments and public seed. Hashing the 2.32 GiB model has a
startup cost; measure prepare_s separately from model loading and inference.
Unknown LLAMA_ARG_* overrides, non-Termux/root, invalid files, auth failures or
unsupported API fail cold. A changed identity creates a new cache; corrupt
existing entries are bypassed, not overwritten. Old identities are not
automatically removed. BRAIN_LOCAL_KV_CACHE=0 disables the feature for the
current environment. This is not encryption or a comprehensive OS security
boundary.

Physical acceptance: first startup logs BUILT and RESTORED, second startup
logs HIT and RESTORED. Verify actual prompt cached_tokens and time for first
request, not just restore success. Verify that the sealed directory has no
write permission and only the expected two files. No user data should be
written into cache. Full model behavior and total startup time remain device
gates.

## Public framing and standalone dialogue projection

Physical baseline after PR #181: restored 336 tokens, actually reused 326/575,
249 evaluated, first response 37.78 s; verified prepare_s 3.42. Move only
generic profile framing and the no-authority owner-rule wrapper into the
canonical public prefix. The environment block and complete owner/dynamic
rule text remain private at runtime. This changes the seed identity and
creates a new public-only cache once; old caches are not deleted.

For ordinary Qwen3 conversation with exact canonical system instructions,
omit optional prior dialogue/recall only for standalone greetings and a
literal one-word answer request. Unknown prompts, tool exchanges, task
continuations and other questions retain normal history processing. Numeric
LOCAL_PREFIX history_omitted evidence is emitted without prompt contents.
No memory/chat files are edited by the projection.

Acceptance: restart and measure both BUILT and HIT runs, report template,
cache and evaluated token counts plus prepare_s and response time. Test
a greeting, literal one-word request, context-dependent follow-up, moral
verification question and explicit architecture-rule retrieval separately.
A full protected architecture request may still exceed the 1024-token budget;
do not silently omit protected rules to force success. No claim of general
architecture adherence or 5–15 s first-response latency until physically tested.
