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
  - Findings drafted from evidence, with CVSS 3.1 and 4.0 scoring and rationale.
  - Reviewer approval with separation of duties, duplicate detection and retests.
- **Optional local AI.** Triage, suggestions and narrative drafts run on a local Ollama model only. Every claim is checked against evidence, and the product works rule-only when there is no model. Cloud providers are disabled.
- **Reports.** Immutable snapshots, Markdown and HTML exports, release QA (secrets, placeholders, inconsistent scores), reviewer release and amendments. Idempotent export to a reporting tool (tested against a stand-in).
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
- **Open High issues:** S-1, a CVE in the Python 3.12 base image, and S-3, no human security review. See `SECURITY-REVIEW.md`.
- **Performance** was measured in the development container, not on target hardware. **Model performance was not measured;** no local model has run yet (M4).
- **Nessus and Greenbone importers** have been checked against synthetic exports only.
- **Report export** to SysReptor is tested against an in-memory stand-in only (M6-14).
- **Engagements never become `active`;** there is no activation step. Work is gated by scope approval and stop or close status.
- **No web UI** for closing engagements, deletion requests, legal holds or retention; API only.
- **Web container egress** to the internet is possible through its published network until the real reverse proxy is in place.
- **Database connections** do not require TLS yet (M7-05).
- **Backups:** deleted engagements remain in backups until they expire (30 days by default).
- **Reviews:** all reviews so far were done by an AI reviewer agent.

## Upgrading

Follow `docs/operations/runbooks.md`, section 3. Migration 0060 adds retention. Downgrading it drops legal holds and deletion requests (section 4).
