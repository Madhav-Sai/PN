# 10 — Deployment, operations and budget

## Home lab layout
MacBook Pro M5: coding and optional local Ollama inference. Dell home server: Linux host, Compose control plane, PostgreSQL, web UI and isolated analysis worker. Kali VM: separate analyst environment for manual authorized testing, not an agent-owned shell. Access via private VPN or private LAN; no public database or model ports. Start all-in-one on one machine with fixtures if Dell resources insufficient. Exact CPU/RAM/storage not verified.

## Infrastructure preparation
Inventory CPU architecture, available RAM, SSD capacity, OS, Docker support, network/VPN and power reliability. Record baseline resource usage. Use separate dev and production configs, private subnets, encrypted disk, least-privilege service accounts, firewall and TLS proxy. Confirm backups before migrating data. Never expose the control plane to the public internet before independent review; no production client data on home server without explicit authorization and approved security requirements.

## Compose design (specification only)
Services: reverse proxy (only private ingress), web, api, postgres+pgvector, coordinator, isolated parser/analysis worker, optional local Ollama or authenticated private gateway to Mac, backup job and optional observability collector. Separate control/data/worker networks; deny target-network access. Configure healthchecks, restart policy, resource limits, non-root containers, read-only root where possible, named volumes, versioned images and secrets mounted from restricted files. Do not mount Docker socket or host root into workers. Migrations run as distinct limited service identity. No default passwords.

## Environment contract
`APP_ENV`, `PUBLIC_BASE_URL`, `DATABASE_URL` (secret), `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` (secret), `ARTIFACT_ROOT`, `MODEL_PROVIDER=mock|ollama`, `MODEL_BASE_URL` (trusted admin config), `MODEL_NAME`, `CLOUD_ENABLED=false`, `MONTHLY_BUDGET_INR=0`, `MAX_RUN_STEPS=25`, `MAX_WORKER_CONCURRENCY=3`, `MAX_ARTIFACT_BYTES`, `RETENTION_DAYS`, `AUDIT_SINK`, `SYSREPTOR_URL` (optional allowlisted), `SYSREPTOR_TOKEN` (secret). Validate all required fields; production refuses unsafe dev settings. Never commit actual secrets.

## Operational runbooks
- Start: validate configs and secrets; verify DB migrations; readiness probes; run synthetic health scenario; ensure no target egress; confirm audit and budget defaults.
- Stop: set durable global stop, reject new work, cancel/expire active leases, capture status and verify workers stopped. Restore only after operator approval and scope review.
- Upgrade: snapshot and backup; test migration on sanitized copy; pin new versions; staged deployment; run regression gates; roll back app if compatible, or restore database under approved recovery procedure.
- Backup: encrypted DB snapshot plus artifacts and manifest; separate encrypted destination and keys; document RPO/RTO. Initial proposed RPO 24 hours, RTO 4 hours, validate by restore drills. Check evidence hashes after restoration. Backups are not a substitute for immutable originals.
- Incident: freeze new runs, revoke service keys, preserve minimal forensic logs, isolate compromised service, notify owner, assess affected tenants, rotate keys, recover clean environment and review authorization. Do not overwrite evidence.
- Power outage: existing Dell battery reportedly damaged; prioritize UPS and graceful shutdown. Verify auto-start recovery and fail-closed jobs after abrupt power loss. Do not assume runtime duration without hardware/power measurements.

## Observability
Structured logs with correlation IDs and safe metadata; metrics: job queue depth/age, leases expired, parser failures, run duration, policy denials, evidence integrity failures, model latency/tokens/cost, database/storage usage, auth failures, export errors, backup freshness. Alerts for stuck jobs, disk >80% (proposed), failed backups, budget anomalies, integrity failure and unauthorized action attempts. Avoid raw target content in logs and traces. Audit logging is separate from debug logs.

## Cost and scale
Software subscriptions not mandatory for local edition; verify licenses for model and third-party integrations before commercial use. Electricity, storage, internet, UPS and hardware excluded from zero-subscription claim. Cloud API opt-in with zero default cap, separate from ChatGPT Plus. Track monthly energy from actual measured watts and local tariff, storage growth by artifact size, optional provider token cost. Start with no cloud and mock fixtures; measure local model before buying hardware. Scale worker concurrency only after resource, privacy and safety benchmarks.
