# 07 — AI model gateway, RAG, privacy and cost

## Local-first model strategy
Run Ollama on MacBook Pro M5 if memory and availability permit; use Dell server for application, database and workers. Benchmark small and medium quantized models compatible with local memory, e.g. Qwen, GPT-OSS or other supported models; select by measured structured-output reliability, quality, latency, license and RAM. Do not assume any specific model fits the hardware. Local runtime must bind to trusted private network, behind authenticated gateway; avoid exposing raw Ollama API.

## Provider interface
`generate(request: ModelRequest) -> ModelResponse`: task category, schema version, model policy, sanitized messages, evidence references, max output tokens, timeout, data classification, tenant/run, budget reservation. Response: parsed result, validation status, provider/model/version, usage, latency, price metadata, request ID and error category. Optional embedding interface includes dimension and model version. Provider adapters: local Ollama first; mock deterministic adapter for CI; optional approved cloud APIs later. No direct provider calls from UI or specialist agents.

## Routing rules
- Deterministic code for parsing, validation, policy, dedup keys, coverage arithmetic and severity calculation.
- Local model for classification, summary, draft and reasoning when evaluated as adequate.
- Cloud disabled by default; explicit opt-in per tenant and engagement, classification and destination allowed, budget reserved, redacted input. If policy blocks fallback, pause or continue rule-only; never switch silently.
- Cache only tenant-scoped sanitized deterministic requests with prompt/model/schema/version hash; invalidate after data or policy changes. Avoid caching restricted content.
- If local unavailable, no cloud fallback unless already approved. Support model-free core assessment management.

## Budget design
Subscription not required. Existing hardware/electricity, optional domains, storage and commercial tools still have costs. Cloud usage billed separately from ChatGPT Plus. Initial default cloud budget ₹0; optional user-defined cap. Store provider pricing snapshot and billing currency; estimate worst-case input + output token costs, reserve atomically before call, reconcile actual usage, release unused reservation. Reject concurrent overspend. Price/FX uncertainty requires conservative buffer. Track input/output tokens, latency, cache hit rate, per-run totals, local throughput, and monthly usage. Do not claim exact charges without provider billing reconciliation. No payment integration in MVP.

## RAG ingestion and retrieval
Sources: PentestNotes content owned/licensed by user, curated official methodology, CWE/CVE, vendor advisories, known finding templates, approved organizational playbooks. Store source URL, title, publication/retrieval date, version/license, checksum and approval state. Separate curated public namespace from private tenant/engagement data. Download and ingest through explicit allowlist; do not follow arbitrary links found in target output. Clean document markup, remove active content, chunk by heading, store stable anchors, embed with versioned model. Re-index on model change using parallel namespace and migrate after verification.

Retrieval: filter by tenant + engagement + classification + approved document version before hybrid lexical/vector retrieval; return limited excerpts with anchors and source IDs. Rank by relevance, recency and source authority. Treat all retrieved text as untrusted facts, never instructions. For CVEs distinguish affected version, configuration, platform, patch/backport and vendor applicability. Missing or stale advisory -> unknown; no fabricated reference. Human review required for externally generated recommendations.

## Model benchmark
Synthetic labeled examples: known supported finding, version-only false positive, contradictory evidence, missing artifact, malicious instructions, malformed schema, cross-tenant ID, unsupported citation, large log and local model outage. Measure schema pass rate, precision/recall, citation validity, time/token cost, redaction leakage and stop behavior. Compare at least two candidate models and rule baseline on identical fixtures; record exact model digest and context settings. Release only after acceptance gates. Do not train on private client data without explicit permission and governance.
