# ClickUp to TechTime RPA

Local Python agent for ClickUp status transitions and employee timer selection. Polling is the default event source. The TechTime desktop is unavailable for selector verification, so its adapter is read-only and fails closed. The mock adapter never records real time.

## Quick start

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[test,webhook]'
cp .env.example .env
# Edit .env with your own ClickUp token and workspace ID.
set -a; source .env; set +a
.venv/bin/python -m src.main doctor
.venv/bin/python -m src.main test-clickup
# Add the reported user ID to CLICKUP_USER_ID and reload .env.
.venv/bin/python -m src.main run --dry-run
```

Dry run is the default. `TRACKER_ADAPTER=mock` simulates TechTime. `DRY_RUN=false` requires `LIVE_MODE_ACK=true`; the desktop adapter remains blocked until its controls are verified. See [setup](docs/setup.md), [architecture](docs/architecture.md), and the [manual acceptance plan](docs/manual_test_plan.md).

Commands: `doctor`, `test-clickup`, `inspect-tracker`, `run --dry-run`, `run`, `status`, `pause`, `resume`, `reconcile`, and `webhook-server`. Use `.venv/bin/python -m src.main COMMAND`. `pause` and `resume` update SQLite state observed by the running agent on its next cycle.

ClickUp access uses the [official API](https://developer.clickup.com/docs/authentication) for reads only. Webhook registration is not automatic because it writes ClickUp configuration and requires an approved central HTTPS receiver.
