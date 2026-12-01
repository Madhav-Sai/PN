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
