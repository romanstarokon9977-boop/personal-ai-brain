# B.4 architecture memory correction

Physical regression on main 24bccaf7: architecture read 1940 template tokens,
budget 1024, fail-closed. A subsequent reference to the nonexistent answer
produced an unrelated unsupported tool/authority claim after two inferences.

The direct terminal list request reads all active arch_rules records without
a model, migration, writes, ranking, or truncation. It labels records rather
than claiming each is an individually approved principle. An immediately
following bounded numbered reference uses only the transient read snapshot.
Exact duplicate extracted passages count as one match; differing passages
or missing numbers fail closed. This affects transient resolution only, never
the stored records or complete list. A manual LOCAL lock may explain
the exact passage with one isolated dispatch; otherwise the source alone is
shown. No result is copied into persisted chat or a remote route. The local
interpretation is not proof of compliance. Other follow-ups retain ordinary
chat handling; general semantic coreference remains out of scope.

Text-only LOCAL reconsideration now requests a textual answer, not tool
checks. Explicit unsupported tool/authorization claims detected by a
bounded lexical guard fail closed. This is not a comprehensive semantic
verifier, and benign text may match; no changes to actual tool authority.

Device acceptance after CI:
1. Start Qwen3; greeting and one-word request retain prior performance.
2. List all approved architecture principles from permanent memory.
   Compare exact stored active records; no LOCAL_CONTEXT or model inference.
3. Explain the second principle from the immediately preceding response.
   Verify exact source passage; if the numbering is ambiguous, require
   clarification. At most one local explanation; no cloud or tools.
4. Repeat the list with API/GEMINI selected: no provider inference.
5. Test an ambiguous reference, corrupt/missing synthetic memory fixture,
   and no-tool claim guard. Never corrupt real owner memory.
6. Verify normal Git read-only pilot and existing approval boundaries.
Full CI and physical acceptance are required before closing B.4.
