"""Where a piece of evidence or a claim came from (P-02).

Reviewers weigh evidence by its source: a parsed scanner record, a file or note an
analyst supplied, a vendor advisory matched to an observed version, or a model's
inference. The label is always computed from stored facts, never supplied by a
caller, so it cannot be upgraded by editing a request.
"""

from enum import StrEnum


class Provenance(StrEnum):
    SCANNER = "scanner_supplied"
    ANALYST = "analyst_supplied"
    VENDOR = "vendor_reference"
    AI = "ai_inference"
    RULE = "deterministic_rule"
    FIXTURE = "synthetic_fixture"


def evidence_provenance(
    artifact_source: str, observation_id: object | None
) -> Provenance:
    """An evidence link's source, from its artifact and whether a parser produced it.

    A cited parser observation is scanner-supplied. A whole uploaded file, a note or
    a redacted copy cited by locator was supplied by an analyst, whatever tool made
    the file. A model never creates artifacts, so evidence is never AI inference.
    """
    if artifact_source == "fixture":
        return Provenance.FIXTURE
    if observation_id is not None:
        return Provenance.SCANNER
    return Provenance.ANALYST


def finding_provenance(origin: str) -> Provenance:
    """Who proposed a finding: an analyst, a deterministic rule or a model."""
    return {
        "analyst": Provenance.ANALYST,
        "rule": Provenance.RULE,
        "model": Provenance.AI,
    }[origin]
