# 12 — References and implementation verification

Reference date: 2026-12-01. The blueprint is original design guidance; sources provide implementation and methodology background. Pin versions and licenses at build time rather than relying on moving latest pages.

## Verified during planning
- OWASP Top 10 for Agentic Applications 2026: https://genai.owasp.org/top-10-for-agentic-applications-2026/ — agent threat model.
- OWASP prompt injection: https://genai.owasp.org/glossary/prompt-injection/ — untrusted inputs.
- OWASP WSTG: https://wstg.owasp.org/ — versioned web methodology.
- LangGraph interrupts: https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/interrupts.mdx — durable approval pause/resume.
- LangGraph checkpointing: https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/checkpointers.mdx — persistence design; side effects still require idempotency.
- Ollama structured outputs: https://ollama.com/blog/structured-outputs — JSON schema support; benchmark chosen model and runtime.

## Additional implementation references (verify version and compatibility before coding)
- NIST SP 800-115: https://csrc.nist.gov/pubs/sp/800/115/final
- OWASP API security: https://owasp.org/www-project-api-security/
- OWASP mobile application security: https://mas.owasp.org/
- FIRST CVSS: https://www.first.org/cvss/
- MITRE CWE: https://cwe.mitre.org/ ; MITRE ATT&CK: https://attack.mitre.org/
- NVD: https://nvd.nist.gov/ ; CVE: https://www.cve.org/
- PostgreSQL RLS: https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- pgvector: https://github.com/pgvector/pgvector
- FastAPI: https://fastapi.tiangolo.com/ ; Next.js: https://nextjs.org/docs
- SysReptor: https://docs.sysreptor.com/ — verify deployed API/auth and template fields.
- DefectDojo: https://docs.defectdojo.com/
- Ollama API: https://docs.ollama.com/api
- OpenAI API pricing: https://openai.com/api/pricing/ (optional cloud; check at time of use)

## Before dependencies are installed
Record exact package versions, license, supported OS/architecture, known advisories, upstream maintenance, minimum memory, API capabilities, model license and retention policy. Use lockfiles and pinned image digests. The blueprint does not claim these integrations have already been tested or that any paid feature is included free.
