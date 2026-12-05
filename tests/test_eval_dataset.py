"""P-12: the evaluation dataset checks refuse each way a dataset can be unsound."""

import copy
import json
from pathlib import Path

import pytest

from packages.ai.dataset import check, kappa

EXAMPLE = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "fixtures/eval-dataset/example-v1/manifest.json"
    ).read_text()
)


def test_the_synthetic_example_passes_and_reports_strata_and_agreement():
    result = check(EXAMPLE)
    assert result["passed"], result["problems"]
    assert result["items"] == {"development": 3, "test": 3}
    assert result["synthetic"] is True  # Always shown: it waives client_terms.
    assert result["labeller_agreement_kappa"] is not None


def broken(change):
    manifest = copy.deepcopy(EXAMPLE)
    change(manifest)
    return check(manifest)["problems"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda m: m["consent"].clear(), "no consent"),
        (
            lambda m: m["consent"][0].update(expires_at="2020-01-01T00:00:00+00:00"),
            "has expired",
        ),
        (lambda m: m["items"][0].update(deidentified=False), "de-identified"),
        (
            lambda m: m["items"][0].update(excerpt="password=Sup3rS3cret!x for admin"),
            "still contains",
        ),
        (lambda m: m["items"][0]["labels"].pop(), "two labels"),
        (
            lambda m: m["items"][0]["labels"][0].update(labeller="analyst-a"),
            "its own author",
        ),
        (
            lambda m: m["items"][3].update(
                content_sha256=m["items"][0]["content_sha256"]
            ),
            "overlap by content",
        ),
        (
            lambda m: m["items"][3].update(family=m["items"][0]["family"]),
            "overlap by family",
        ),
        (lambda m: m["items"][3].update(platform="linux-other"), "test split lacks"),
    ],
)
def test_each_unsound_dataset_is_refused(change, expected):
    problems = broken(change)
    assert any(expected in p for p in problems), problems


def test_kappa():
    assert kappa([("a", "a"), ("b", "b")]) == 1.0
    assert kappa([]) is None
    assert kappa([("a", "b"), ("b", "a")]) == -1.0


def test_accuracy_report_states_denominators_abstentions_and_its_limits():
    """P-13 on the synthetic example: the shape of the real report."""
    from packages.ai.accuracy import CAVEAT, report

    # ex-4 is a finding the model missed; ex-5 the labellers disagree on;
    # ex-6 is not a finding but the model abstained.
    predictions = {"ex-4": "not_finding", "ex-5": "finding", "ex-6": "abstain"}
    result = report(EXAMPLE, predictions)
    overall = result["groups"]["all"]
    assert result["caveat"] == CAVEAT and "this dataset only" in CAVEAT
    assert overall["items"] == 3
    assert overall["labeller_disagreement"] == 1  # ex-5 is not scored.
    assert overall["abstained"] == 1  # Never a success.
    assert overall["scored"] == 1
    assert (overall["tp"], overall["fp"], overall["fn"]) == (0, 0, 1)
    assert overall["recall"] == {
        "value": 0.0,
        "n": 1,
        "ci95": overall["recall"]["ci95"],
    }
    assert overall["precision"]["value"] is None and overall["precision"]["n"] == 0
    assert overall["coverage"] == round(1 / 3, 3)
    assert result["groups"]["platform=windows"]["labeller_disagreement"] == 1


def test_accuracy_report_refuses_unsound_inputs():
    from packages.ai.accuracy import Unsound, report

    with pytest.raises(Unsound, match="predictions"):
        report(EXAMPLE, {"ex-4": "Finding"})
    broken = copy.deepcopy(EXAMPLE)
    broken["items"][3]["labels"].pop()
    with pytest.raises(Unsound, match="dataset fails"):
        report(broken, {})


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda m: m["items"].clear(), "no items"),
        (lambda m: m["items"][0].update(excerpt="ssh on 10.1.2.3"), "IP address"),
        (
            lambda m: m["items"][0].update(excerpt="dc01.acme-corp.local open"),
            "host name",
        ),
        (lambda m: m["items"][0].update(family="jane.doe@acme.com"), "email"),
        (lambda m: m["items"][0].update(excerpt="logon ACME\\jdoe"), "domain account"),
        (lambda m: m.update(client_terms=["SSH"]), "client name"),
        (
            lambda m: m["items"][0]["labels"][0].update(labeller="Analyst-A "),
            "own author",
        ),
        (lambda m: m["items"][0].pop("authored_by"), "no author"),
        (lambda m: m["items"][0].update(authored_by=" Labeller-B"), "own author"),
        (
            lambda m: m["items"][0]["labels"][0].update(labeller="jane@acme.com"),
            "email",
        ),
        (lambda m: m["items"][0].update(notes={"host": "dc01.acme.com"}), "host name"),
        (lambda m: m["consent"][0].update(client_ref="10.0.0.5"), "IP address"),
        (
            lambda m: m["consent"][0].update(scope="not for evaluation"),
            "does not cover",
        ),
        (lambda m: m.pop("synthetic"), "client_terms"),
        (
            lambda m: m["items"][0].update(excerpt=m["items"][0]["excerpt"] + " "),
            "does not match",
        ),
        (
            lambda m: m["items"][0]["labels"][0].update(label="maybe"),
            "finding or not_finding",
        ),
        (lambda m: m["items"][0].pop("platform"), "missing stratum"),
        (
            lambda m: m["consent"][0].update(scope="marketing"),
            "does not cover evaluation",
        ),
        (
            lambda m: m["consent"][0].update(expires_at="2099-01-01T00:00:00"),
            "with a zone",
        ),
    ],
)
def test_review_cases_are_refused(change, expected):
    """Review of P-12: each unsound dataset the reviewer found is refused."""
    problems = broken(change)
    assert any(expected in p for p in problems), problems


def test_near_duplicate_text_across_splits_is_overlap():
    import hashlib

    manifest = copy.deepcopy(EXAMPLE)
    text = manifest["items"][0]["excerpt"].upper() + "  "
    manifest["items"][3].update(
        excerpt=text, content_sha256=hashlib.sha256(text.encode()).hexdigest()
    )
    assert any("near-duplicate" in p for p in check(manifest)["problems"])


def test_kappa_is_per_labeller_pair_and_ignores_repeat_labels():
    manifest = copy.deepcopy(EXAMPLE)
    manifest["items"][0]["labels"].insert(
        1, {"labeller": "labeller-b", "label": "not_finding"}
    )
    result = check(manifest)
    assert list(result["labeller_agreement_kappa"]) == ["labeller-b / labeller-c"]


def test_common_file_names_and_loopback_are_not_identifiers():
    from packages.ai.dataset import _identifiers

    text = (
        "smb.conf web.config index.html Node.js ASP.NET java.lang.Runtime "
        "127.0.0.1 0.0.0.0 ::1"
    )
    assert _identifiers(text, []) == []


def test_predictions_for_unknown_items_are_refused():
    from packages.ai.accuracy import Unsound, report

    with pytest.raises(Unsound, match="not in the test split"):
        report(EXAMPLE, {"ex-1": "finding"})
