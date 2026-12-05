# PN Sentinel MVP release candidate 0.7.0-rc.1 (not approved)

**Status: a candidate, blocked at the G7 gate (`G7-CHECKLIST.md`).** It must not be used with client data. It has been run only on synthetic data, in a development container and a local staging rehearsal.

## What it does

PN Sentinel helps an analyst-led team turn evidence they already have into a reviewed assessment report. It never scans or touches a target network.

- **Engagements and scope.** Leads create engagements, record the written authorization and an approved, time-bounded scope with exclusions, and can stop or close an engagement.
- **Evidence import:**
  - Nmap XML;
  - ScanRunner 1.7.3 result bundles;
  - Nessus v2 and Greenbone XML (synthetic fixtures only so far);
  - a synthetic JSON format;
  - notes.

  Imports pass through an isolated parser container with no network. Every original is hashed and kept immutable, and assets are classified against the approved scope.
- **Review.**
  - A methodology checklist with coverage.
  - Findings drafted from evidence, with CVSS 3.1 scoring and rationale.
  - Reviewer approval with separation of duties, duplicate detection and retests.
- **Optional local AI.** Triage, suggestions and narrative drafts run on a local Ollama model only. Every claim is checked against evidence, and the product works rule-only when there is no model. Cloud providers are disabled.
- **Reports.** Immutable snapshots; a Markdown report plus remediation and coverage CSV files; release QA (secrets, placeholders, inconsistent scores), reviewer release and amendments. Idempotent export to a reporting tool (tested against a stand-in).
- **Redaction.** Previews and exports are redacted, and uncertain content is withheld.
- **Operations:**
  - tenant isolation by database row security;
  - a hash-chained audit trail;
  - emergency stop;
  - structured logs that keep secrets out;
  - metrics and alerts;
  - signed, encrypted backups with a restore drill;
  - retention, legal holds and two-person deletion;
  - runbooks.

## Known limitations

- **Not deployed** to a real server; only a local rehearsal. The HTTPS, identity provider and TLS set-up there is for development.
- **Open High issue:** S-3, no human security review yet. S-1 is fixed (Python 3.13) and S-2 is accepted. See `SECURITY-REVIEW.md`.
- **Performance** was measured in the development container, not on target hardware (P-14: up to 5,000 assets; a 5,000-asset import is one request of 1.5–2 minutes). **Model performance was not measured;** no local model has run yet (M4, H-10).
- **Real-world accuracy** is not measured. It needs consented, de-identified client data (P-12, P-13); the checks for such a dataset are ready.
- **Nessus and Greenbone importers** have been checked against synthetic exports only.
- **Report export** to SysReptor is tested against an in-memory stand-in only (M6-14).
- **Engagements never become `active`;** there is no activation step. Work is gated by scope approval and stop or close status.
- **No web UI** for closing engagements, deletion requests, legal holds or retention; API only.
- **Web container egress** to the internet is possible through its published network until the real reverse proxy is in place.
- **Database connections** do not require TLS yet (M7-05).
- **Backups:** deleted engagements remain in backups until they expire (30 days by default).
- **Reviews:** all reviews so far were done by an AI reviewer agent. The Q gate (Q-01..Q-12) is verified locally but cannot pass before the hardware run (P-14); see `Q-GATE.md`.
- **Redaction:** the preview withholds anything flagged, but the redacted copy keeps values that the redactor flagged without masking. The two known misses of S-12 are now masked; other unknown forms may remain.
- **Deletion:** a retention purge locks every tenant's engagement tables while it runs, so schedule it in a maintenance window. Audit events keep referring to purged engagements by ID.
- **Greenbone:** an import counts as complete only when the export's result counts match; export unfiltered.
- **Home deployment:** reachable only through Tailscale, with Tailscale's certificate for the `.ts.net` name. A custom domain needs a public certificate first.

## Upgrading

Follow `docs/operations/runbooks.md`, section 3. Migration 0060 adds retention. Its downgrade refuses to run while any legal hold or pending deletion request exists (section 4).
