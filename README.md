# PN Sentinel v4.0

PN Sentinel is a local-first workspace for authorized network assessment review. The MVP starts with synthetic evidence and follows the analyst workflow from evidence import and inventory through finding review, coverage, a reviewed Markdown report and retest. The MVP requires the core workflow to run without a paid service.

The repository includes a development web shell, API health endpoint and private PostgreSQL service. The current task, verification results and review handover are in [progress](planning/PROGRESS.md).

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

## Run the development stack

See [developer setup](docs/DEVELOPMENT.md) for locked installs, verification commands and the managed build proxy configuration.

```sh
(umask 077; mkdir -p local-data; test -f local-data/postgres-password || openssl rand -hex 32 > local-data/postgres-password)
docker compose up --build --detach --wait
scripts/check-compose.sh
```

Open `http://127.0.0.1:3000` on the Docker host. Use `PN_WEB_PORT` if the default port is occupied. The API and database stay on an internal network. `docker compose down` stops the stack and retains the local database volume.
