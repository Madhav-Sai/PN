import csv
import tempfile
import unittest
from pathlib import Path

from planning.generate_todo import render_checklist

ROOT = Path(__file__).resolve().parents[1]


class ChecklistTests(unittest.TestCase):
    def test_generator_reproduces_original_blueprint(self):
        planning = ROOT / "design" / "planning"

        self.assertEqual(
            render_checklist(planning / "BACKLOG.csv"),
            (planning / "TODO.md").read_text(encoding="utf-8"),
        )

    def test_review_pending_task_stays_unchecked(self):
        with tempfile.TemporaryDirectory() as directory:
            backlog = Path(directory) / "BACKLOG.csv"
            with backlog.open("w", encoding="utf-8", newline="") as output:
                writer = csv.writer(output)
                writer.writerow(
                    [
                        "ID",
                        "Milestone",
                        "Depends on",
                        "Task",
                        "Acceptance criteria",
                        "Status",
                    ]
                )
                writer.writerow(
                    ["M0-01", "M0", "", "Record scope", "Scope documented", "Done"]
                )
                writer.writerow(
                    [
                        "M0-02",
                        "M0",
                        "M0-01",
                        "Inventory hardware",
                        "Measurements recorded",
                        "Verified, awaiting review",
                    ]
                )
                writer.writerow(
                    [
                        "M0-03",
                        "M0",
                        "M0-02",
                        "Configure repository",
                        "Private",
                        "Not started",
                    ]
                )

            checklist = render_checklist(backlog)

        self.assertIn("- [x] **M0-01 — Record scope**", checklist)
        self.assertIn(
            "- [ ] **M0-02 — Inventory hardware**\n"
            "  - Dependency: M0-01\n"
            "  - Acceptance: Measurements recorded\n"
            "  - Status: Verified, awaiting review\n",
            checklist,
        )
        self.assertIn("- [ ] **M0-03 — Configure repository**", checklist)

    def test_live_checklist_matches_canonical_backlog(self):
        planning = ROOT / "planning"

        self.assertEqual(
            render_checklist(planning / "BACKLOG.csv"),
            (planning / "TODO.md").read_text(encoding="utf-8"),
        )


def _backlog(directory, rows, exceptions=()):
    from pathlib import Path as _Path

    path = _Path(directory) / "BACKLOG.csv"
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["ID", "Depends on", "Status"])
        writer.writerows(rows)
    allowed = _Path(directory) / "order-exceptions.csv"
    with allowed.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["ID", "Depends on", "Reason"])
        writer.writerows(exceptions)
    return path, allowed


def _problems(rows, exceptions=()):
    from planning.check_order import problems

    with tempfile.TemporaryDirectory() as directory:
        return problems(*_backlog(directory, rows, exceptions))


GATE = [
    ["P-14", "", "Done"],
    ["Q-01", "P-14", "Done"],
    ["Q-12", "Q-01", "Done"],
    ["H-15", "", "Done"],
    ["P-15", "Q-12", "Not started"],
    ["P-16", "P-15", "Not started"],
]


class OrderTests(unittest.TestCase):
    """Q-01: the canonical backlog's order and the release gate are enforced."""

    def test_live_backlog_passes(self):
        from planning.check_order import problems

        planning = ROOT / "planning"
        self.assertEqual(
            problems(planning / "BACKLOG.csv", planning / "order-exceptions.csv"), []
        )

    def test_a_consistent_backlog_passes(self):
        self.assertEqual(_problems(GATE), [])

    def test_done_before_its_dependency_needs_a_recorded_exception(self):
        rows = [["A", "", "Blocked"], ["B", "A", "Done"]]
        self.assertIn("B is Done before its dependency A", _problems(rows))
        self.assertEqual(_problems(rows, [["B", "A", "Owner approved"]]), [])
        self.assertIn(
            "unneeded or unknown order exception C -> A",
            _problems(rows, [["B", "A", "ok"], ["C", "A", "stale"]]),
        )

    def test_duplicates_and_unknown_dependencies_fail(self):
        found = _problems([["A", "", "Done"], ["A", "", "Done"], ["B", "Z", "Done"]])
        self.assertIn("duplicate ID A", found)
        self.assertIn("B depends on unknown Z", found)

    def test_the_release_gate_admits_no_exception(self):
        early_q = [list(r) for r in GATE]
        early_q[0][2] = "Blocked"
        found = _problems(early_q, [["Q-01", "P-14", "please"]])
        self.assertIn("release gate: Q-01 is Done before P-14", found)

        pilot = [list(r) for r in GATE]
        pilot[2][2] = "In progress"
        pilot[4][2] = "In progress"
        self.assertTrue(any("P-15 (pilot) started" in p for p in _problems(pilot)))

        # An exception cannot let the pilot start with earlier work unfinished.
        unfinished = [list(r) for r in GATE] + [["P-13", "", "Blocked"]]
        unfinished[4][2] = "In progress"
        found = _problems(unfinished, [["P-14", "P-13", "owner ok"]])
        self.assertTrue(
            any("P-15 (pilot) started with tasks not Done: P-13" in p for p in found)
        )

        no_review = [list(r) for r in GATE]
        no_review[3][2] = "Not started"
        no_review[4][2] = "In progress"
        self.assertTrue(any("P-15 (pilot) started" in p for p in _problems(no_review)))

        production = [list(r) for r in GATE]
        production[5][2] = "In progress"
        self.assertIn(
            "release gate: P-16 (production) started before P-15 is Done",
            _problems(production),
        )

    def test_statuses_are_validated_and_reasons_required(self):
        self.assertTrue(
            any("unknown status" in p for p in _problems([["A", "", "Done: accepted"]]))
        )
        self.assertTrue(
            any("unknown status" in p for p in _problems([["A", "", "done"]]))
        )
        rows = [["A", "", "Blocked"], ["B", "A", "Done"]]
        self.assertIn(
            "B is Done before its dependency A", _problems(rows, [["B", "A", " "]])
        )

    def test_no_m9_work_before_the_pilot_is_done(self):
        rows = [list(r) for r in GATE] + [["M9-01", "", "In progress"]]
        self.assertIn(
            "release gate: M9-01 started before P-15 (pilot) is Done",
            _problems(rows, [["M9-01", "", "owner ok"]]),
        )
