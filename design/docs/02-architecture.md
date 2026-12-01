# 02 — Architecture and engineering decisions

## Logical architecture
```mermaid
flowchart TD
 U[Analyst UI / CLI] --> A[FastAPI control plane]
 A --> DB[(PostgreSQL + pgvector)]
 A --> P[Deterministic policy service]
 A --> O[LangGraph coordinator]
 O --> M[Model gateway]
 M --> L[Local Ollama]
 M --> C[Optional approved cloud AI]
 O --> P
 P --> Q[Durable task outbox / queue]
 Q --> W[Isolated evidence and analysis worker]
 W --> S[(Private artifact storage)]
 W --> DB
 DB --> E[Evidence and findings review]
 E --> R[Reporting adapter]
 A --> V[Audit and event stream]
```

## Stack baseline
Python 3.12+ (validate dependency compatibility), FastAPI/Pydantic, SQLAlchemy + Alembic, PostgreSQL + pgvector, LangGraph with durable Postgres checkpoint store, Next.js/TypeScript/Tailwind, Ollama, Docker Compose, pytest, Playwright, OpenTelemetry. Prefer a Postgres job/outbox implementation initially to avoid another dependency; add Valkey/Celery only if measured throughput warrants it. Use an existing OIDC provider; a dev-only identity shim must never be enabled in production. Private filesystem with immutable application-level object names for MVP; S3-compatible object storage with versioning later. No Neo4j initially; model relationships in Postgres.

## Components
- API/control plane: authentication, tenant context, scope, review, approvals, reporting API, SSE, request validation. Never embeds privileged worker credentials in UI.
- Domain services: engagement, inventory, evidence, findings, coverage, audit, cost accounting and policy. Own domain rules; agents cannot bypass them.
- Coordinator: plans work, validates structured proposals, delegates approved tasks, checkpoints, summarizes status. No model-owned execution or unbounded loop.
- Job service: transactional outbox, leases, heartbeats, priority, cancellation, retries and dead letter queue. DB state authoritative; queue is transport.
- Workers: import parsing, normalization, deterministic analysis, rendering, model gateway calls via service. Separate untrusted document parser from reporting/export worker. No target-network routes in MVP.
- Model gateway: typed request and response, data labels, tenant-scoped budgets, provider capability detection, timeout and circuit breaker. AI output is untrusted.
- Artifact storage: immutable raw, derived redacted, normalized output, export snapshots; signed access mediated by API.
- Knowledge service: curated public references and engagement-specific content in separate namespaces with access checks before retrieval.
- Integrations: versioned adapters; importing external exports is default. Reporting export requires human approval and destination allowlist.

## Trust and network boundaries
Browser -> authenticated API; API -> restricted DB identity; coordinator -> gateway/policy only; worker -> internal queue/artifact service using short-lived job identity; model runtime on private network; external AI and integrations only through explicitly configured egress. Parser sandbox denies network, host mounts and secrets. Do not expose Ollama, PostgreSQL, queue or workers publicly. Separate development fixtures from client data physically or logically; separate production credentials and environment.

## Reliability semantics
Persist a job intent and outbox event in one transaction. Consumer acquires lease using atomic state/version check. Stable idempotency key = tenant + engagement + revision + task identity + canonical input hash; unique constraint prevents duplicate logical job. Store attempt IDs separately. On crash, expire lease; retry only safe operations within cap. Uncertain external export outcome is reconciled before retry; never blindly duplicate remote records. Cancellation prevents new leases, revokes job credentials and stops active work where supported. Persist results before acknowledging. Use event sequence cursor for SSE reconnect. Checkpoint agent state separately from side effects; resume after verifying scope, policy, budget and approval revision.

## Proposed repository layout
```
apps/web/                    # Next.js
apps/api/                    # FastAPI
packages/domain/             # business rules and typed models
packages/policy/             # authorization and deterministic policy
packages/agent/              # LangGraph coordinator and agents
packages/model_gateway/      # provider abstraction
packages/adapters/           # import/export adapters
packages/knowledge/          # indexing and retrieval
workers/                     # sandbox parsers and analysis
migrations/                  # Alembic
contracts/                   # shared schemas and API specs
fixtures/                    # synthetic, sanitized samples only
 tests/                      # unit, integration, end-to-end, security
infra/                       # Compose, identity, reverse proxy
 docs/                       # ADRs, runbooks
```

## Scaling plan
Begin as modular monolith and one analysis worker. Measure queue latency, parsing memory, database query time, model throughput and storage growth. Split workers by sensitivity/resource class when needed; scale horizontally with lease and tenant fairness controls. Only adopt graph database, dedicated message broker or distributed orchestration after documented bottleneck. Never use shared worker credentials across customers.
