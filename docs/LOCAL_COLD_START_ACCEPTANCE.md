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
