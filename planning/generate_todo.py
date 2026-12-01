"""Generate the live checklist from the canonical backlog."""

import argparse
import csv
from pathlib import Path


def render_checklist(backlog: Path) -> str:
    lines = [
        "# Implementation checklist — generated from BACKLOG.csv",
        "",
        "CSV is canonical. Update both via generation; record actual test evidence before completion.",
    ]
    previous_milestone = None
    with backlog.open(encoding="utf-8", newline="") as source:
        for task in csv.DictReader(source):
            milestone = task["Milestone"]
            if milestone != previous_milestone:
                lines.extend(["", f"## {milestone}"])
                previous_milestone = milestone

            status = task["Status"]
            check = "x" if status == "Done" else " "
            dependency = task["Depends on"] or "None"
            lines.extend(
                [
                    "",
                    f"- [{check}] **{task['ID']} — {task['Task']}**",
                    f"  - Dependency: {dependency}",
                    f"  - Acceptance: {task['Acceptance criteria']}",
                ]
            )
            if status not in {"Not started", "Done"}:
                lines.append(f"  - Status: {status}")

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Fail if TODO.md needs regeneration."
    )
    args = parser.parse_args()

    planning = Path(__file__).resolve().parent
    todo = planning / "TODO.md"
    expected = render_checklist(planning / "BACKLOG.csv")
    if args.check:
        if not todo.exists() or todo.read_text(encoding="utf-8") != expected:
            parser.exit(
                1, "TODO.md is out of date. Run python3 planning/generate_todo.py.\n"
            )
        print("PASS: TODO.md matches BACKLOG.csv")
    else:
        todo.write_text(expected, encoding="utf-8")


if __name__ == "__main__":
    main()
