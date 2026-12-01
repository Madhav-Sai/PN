# PN Sentinel v4.0

PN Sentinel is a local-first workspace for authorized network assessment review. The MVP starts with synthetic evidence and follows the analyst workflow from evidence import and inventory through finding review, coverage, a reviewed Markdown report and retest. The MVP requires the core workflow to run without a paid service.

The repository is at the planning and foundation stage. The current task, verification results and review handover are in [progress](planning/PROGRESS.md).

## Blueprint and implementation

- Read the [v4.0 blueprint](design/README.md) and follow the [agent workflow](AGENTS.md).
- Review the [accepted MVP scope and open decisions](planning/DECISIONS.md).
- Work from the [canonical live backlog](planning/BACKLOG.csv) and its [generated checklist](planning/TODO.md). Review the [acceptance gates](design/planning/ACCEPTANCE.md) before advancing milestones.

## Verify the blueprint and tracker

```sh
python3 design/verify_blueprint.py
python3 planning/generate_todo.py --check
python3 -B -m unittest discover -s tests -v
```

After updating the live CSV, regenerate the checklist with `python3 planning/generate_todo.py`. Record exact verification results and independent review in the progress file.
