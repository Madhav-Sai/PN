"""Check the canonical backlog's ordering and release gates (Q-01).

    python3 planning/check_order.py

BACKLOG.csv is canonical. This fails when:

* an ID is duplicated, or a dependency names no task;
* a task is Done before its dependency is Done, unless the pair is listed in
  planning/order-exceptions.csv with a reason (owner-approved, see DECISIONS.md);
* an exception is listed that is no longer needed or names an unknown pair;
* the release gate is broken: no exception can allow these. A Q task is Done
  before P-14; P-15 (pilot) has started before every Q task and H-15 are Done;
  P-16 (production) has started before P-15 is Done.
"""

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NOT_STARTED = "Not started"


def problems(backlog: Path, exceptions: Path) -> list[str]:
    with backlog.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    found: list[str] = []
    tasks: dict[str, dict[str, str]] = {}
    for row in rows:
        if row["ID"] in tasks:
            found.append(f"duplicate ID {row['ID']}")
        tasks[row["ID"]] = row
    allowed: dict[tuple[str, str], str] = {}
    if exceptions.exists():
        with exceptions.open(encoding="utf-8", newline="") as source:
            for row in csv.DictReader(source):
                allowed[(row["ID"], row["Depends on"])] = row["Reason"]
    used = set()
    for task_id, row in tasks.items():
        dependency = row["Depends on"]
        if dependency and dependency not in tasks:
            found.append(f"{task_id} depends on unknown {dependency}")
            continue
        if (
            dependency
            and row["Status"] == "Done"
            and tasks[dependency]["Status"] != "Done"
        ):
            if (task_id, dependency) in allowed and allowed[(task_id, dependency)]:
                used.add((task_id, dependency))
            else:
                found.append(f"{task_id} is Done before its dependency {dependency}")
    for pair in sorted(set(allowed) - used):
        found.append(f"unneeded or unknown order exception {pair[0]} -> {pair[1]}")

    def done(task_id: str) -> bool:
        return task_id in tasks and tasks[task_id]["Status"] == "Done"

    q_tasks = sorted(t for t in tasks if t.startswith("Q-"))
    for task_id in q_tasks:
        if done(task_id) and not done("P-14"):
            found.append(f"release gate: {task_id} is Done before P-14")
    pilot = tasks.get("P-15", {}).get("Status", NOT_STARTED)
    if pilot != NOT_STARTED and not (all(done(t) for t in q_tasks) and done("H-15")):
        found.append("release gate: P-15 (pilot) started before the Q gate and H-15")
    production = tasks.get("P-16", {}).get("Status", NOT_STARTED)
    if production != NOT_STARTED and not done("P-15"):
        found.append("release gate: P-16 (production) started before P-15 is Done")
    return found


def main() -> int:
    found = problems(ROOT / "BACKLOG.csv", ROOT / "order-exceptions.csv")
    for problem in found:
        print(f"FAIL: {problem}")
    if not found:
        print("PASS: backlog order and release gates")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
