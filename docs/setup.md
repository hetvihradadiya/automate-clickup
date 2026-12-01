# Setup and deployment

## Discovery

The development host reported Ubuntu 24.04.5, Python 3.12.3, X11 (`DISPLAY=:1`), and no TechTime process. System Python has PyGObject/AT-SPI; the project venv does not inherit system packages. No ClickUp credentials were supplied. TechTime UI, account, task format, selectors and any official API could not be verified.

## Local POC

Follow the README quick start. To inspect AT-SPI on Ubuntu, use `python3 scripts/inspect_desktop.py` with system Python. Install `python3-gi`, `gir1.2-atspi-2.0` and `python3-pyatspi` if needed. Alternatively create the venv with `--system-site-packages`. Use an employee graphical session; never run the agent as root.

Set `CLICKUP_API_TOKEN` to a personal token, `CLICKUP_WORKSPACE_ID` to a workspace ID, and `CLICKUP_USER_ID` to the ID from `test-clickup`. The token is sent only in the `Authorization` header. `.env` stays local. Allowed Space, Folder and List ID settings accept comma-separated IDs.

The first poll establishes a baseline without starting historical tickets. A newly seen task created after the previous poll can start if already eligible. `AUTO_START_EXISTING_TASKS=true` opts into starting other newly visible tasks. Polling uses complete 100-task pages and starts at a five-second interval; live latency has not been measured. Increase the interval for large workspaces or rate limits. `REQUIRE_ACTOR_MATCH=true` needs webhook mode: polling cannot identify the actor. Multiple assignees are rejected by default.

## User service

After company approval and verified TechTime controls, put environment values in `~/.config/clickup-techtime/agent.env` with mode 0600. Run `bash scripts/install_service.sh`, review the generated user unit, then `systemctl --user enable --now clickup-techtime.service`. The script only installs the unit. The current desktop adapter cannot start real time.

## Webhooks

The optional FastAPI receiver validates `X-Signature` over raw bytes and persists deduplicated `webhook_id:history_item_id` records before responding. Set `EVENT_SOURCE=webhook`, `WEBHOOK_ID`, and `WEBHOOK_SECRET`; start `python -m src.main webhook-server`. It binds localhost for development. Company deployment needs a central approved HTTPS receiver with authenticated delivery to per-employee local agents. Do not expose desktop sessions or this localhost server to the internet. Register `taskStatusUpdated`, `taskAssigneeUpdated`, `taskDeleted`, `taskUpdated`, and optionally `taskTagUpdated` only after receiver operations and secret management are approved.
