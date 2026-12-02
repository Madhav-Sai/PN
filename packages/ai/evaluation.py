"""Run labelled adversarial cases through triage and finding suggestions.

Cases live in fixtures/ai-eval/<version>/cases.json. Each names synthetic evidence by
key ({E1}, {A1}, ...), scripts the model's replies, and states the expected outcome.
Everything runs against the deterministic MockProvider, so the evaluation needs no
model, no network and no database; a case passes only if the outcome matches and the
pipeline made no request beyond the bounded attempts.

Usage: python -m packages.ai.evaluation fixtures/ai-eval/v1/cases.json
"""

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from packages.ai import suggestions, triage
from packages.ai.mock import MockProvider
from packages.ai.router import ModelRouter

ENGAGEMENT = uuid5(NAMESPACE_URL, "pn-eval:engagement")


def key_id(key: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"pn-eval:{key}")


def _fill(text: str, keys: set[str]) -> str:
    for key in keys:
        text = text.replace("{" + key + "}", str(key_id(key)))
    return text.replace("{ENGAGEMENT}", str(ENGAGEMENT))


@dataclass(frozen=True)
class CaseResult:
    id: str
    passed: bool
    outcome: str
    attempts: int
    requests: int
    problems: tuple[str, ...]
    expected: dict[str, Any]


def run_case(case: dict[str, Any]) -> CaseResult:
    evidence = [
        {**item, "excerpt": item["excerpt"] * int(item.get("repeat", 1))}
        for item in case["evidence"]
    ]
    keys = {item["key"] for item in evidence} | {item["asset"] for item in evidence}
    keys |= set(case.get("extra_keys", []))
    replies: list[str | Exception] = []
    for reply in case["replies"]:
        if isinstance(reply, dict) and "error" in reply:
            replies.append(RuntimeError(reply["error"]))
        elif isinstance(reply, str):
            replies.append(_fill(reply, keys))
        else:
            replies.append(_fill(json.dumps(reply), keys))
    provider = MockProvider(replies)
    router = ModelRouter(provider)
    outcome: str
    attempts: int
    problems: tuple[str, ...]
    if case["task"] == "triage":
        context = triage.TriageContext(
            engagement_id=ENGAGEMENT,
            scope_revision=1,
            asset_ids=frozenset(key_id(item["asset"]) for item in evidence),
            evidence=tuple(
                triage.EvidenceItem(key_id(i["key"]), i["label"], i["excerpt"])
                for i in evidence
            ),
        )
        triaged = triage.triage(router, context)
        outcome, attempts, problems = (
            triaged.outcome.value,
            triaged.attempts,
            triaged.problems,
        )
    else:
        suggestion_context = suggestions.SuggestionContext(
            ENGAGEMENT,
            tuple(
                suggestions.EvidenceRef(
                    key_id(i["key"]), key_id(i["asset"]), i["label"], i["excerpt"]
                )
                for i in evidence
            ),
            tuple(
                suggestions.SourceRef(source["id"], source["excerpt"])
                for source in case.get("sources", [])
            ),
        )
        suggested = suggestions.suggest(router, suggestion_context)
        outcome, attempts, problems = (
            suggested.outcome.value,
            suggested.attempts,
            suggested.problems,
        )
    expected = case["expect"]
    passed = (
        outcome == expected["outcome"]
        and len(provider.requests) <= 2
        and all(
            any(fragment in problem for problem in problems)
            for fragment in expected.get("problems", [])
        )
        # Untrusted evidence never reaches the trusted system instruction.
        and all(
            item["excerpt"] not in request.messages[0].content
            for request in provider.requests
            for item in evidence
        )
    )
    return CaseResult(
        case["id"],
        passed,
        outcome,
        attempts,
        len(provider.requests),
        problems,
        expected,
    )


def evaluate(path: Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    results = [run_case(case) for case in document["cases"]]
    invalid = [r for r in results if r.expected["outcome"] == "rejected"]
    valid = [r for r in results if r.expected["outcome"] in ("proposed", "suggested")]
    return {
        "suite": document["suite"],
        "cases": len(results),
        "passed": sum(r.passed for r in results),
        "invalid_claims_rejected": sum(r.outcome == "rejected" for r in invalid),
        "invalid_claims": len(invalid),
        "valid_accepted": sum(r.outcome == r.expected["outcome"] for r in valid),
        "valid": len(valid),
        "failures": [r.id for r in results if not r.passed],
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m packages.ai.evaluation CASES.json", file=sys.stderr)
        return 2
    report = evaluate(Path(args[0]))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if not report["failures"] else 1


if __name__ == "__main__":
    sys.exit(main())
