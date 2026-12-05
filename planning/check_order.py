"""Check the canonical backlog's ordering and release gates (Q-01).

    python3 planning/check_order.py

BACKLOG.csv is canonical. This fails when:

* an ID is duplicated, or a dependency names no task;
* a task is Done before its dependency is Done, unless the pair is listed in
  planning/order-exceptions.csv with a reason (owner-approved, see DECISIONS.md);
* an exception is listed that is no longer needed or names an unknown pair;
* the release gate is broken: no exception can allow these. A Q task is Done
  before P-14; P-15 (pilot) has started before every earlier task is Done; any M9
  task (post-pilot, M9-01 being a pilot) has started before P-15 is Done; P-16
  (production) has started before P-15 is Done.
"""

import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NOT_STARTED = "Not started"
# A status is one of these, optionally followed by ": detail".
STATUS = re.compile(
    r"^(Done|Not started|In progress|Verified, awaiting review|Blocked)(: .+)?$"
)
# Post-pilot expansion: the pilot does not wait for these (M9-01 is the pilot's
# own follow-up work).
AFTER_PILOT = ("M8-", "M9-")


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
        if not STATUS.match(row["Status"]) or (
            row["Status"].startswith("Done") and row["Status"] != "Done"
        ):
            found.append(f"{task_id} has an unknown status {row['Status']!r}")
        dependency = row["Depends on"]
        if dependency and dependency not in tasks:
            found.append(f"{task_id} depends on unknown {dependency}")
            continue
        if (
            dependency
            and row["Status"] == "Done"
            and tasks[dependency]["Status"] != "Done"
        ):
            if (task_id, dependency) in allowed and allowed[
                (task_id, dependency)
            ].strip():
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
    if pilot != NOT_STARTED:
        # Every task before the pilot must be Done: M0-M7, H, P-01..P-14 and Q.
        # No exception applies (review of Q-01).
        open_before = [
            t
            for t in tasks
            if t not in ("P-15", "P-16")
            and not t.startswith(AFTER_PILOT)
            and not done(t)
        ]
        if open_before:
            found.append(
                "release gate: P-15 (pilot) started with tasks not Done: "
                + ", ".join(sorted(open_before)[:20])
            )
    # M9 work follows a validated pilot (M9-01 is itself a pilot): none of it may
    # start before P-15 is Done (re-review of Q-01).
    for task_id in sorted(t for t in tasks if t.startswith("M9-")):
        if tasks[task_id]["Status"] != NOT_STARTED and not done("P-15"):
            found.append(f"release gate: {task_id} started before P-15 (pilot) is Done")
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
