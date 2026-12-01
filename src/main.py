"""Local agent CLI. No live desktop control is enabled until verified."""
import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sqlite3
import sys
from src.config import Config
from src.clickup.client import ClickUpClient, ClickUpError
from src.clickup.poller import cycle, run
from src.storage.database import Store
from src.tracker.mock import MockTimeTrackerAdapter
from src.tracker.desktop import LinuxDesktopTimeTrackerAdapter
from src.automation.orchestrator import Orchestrator


def setup_logging(config):
    os.umask(0o077)
    path = config.database_path.parent / "agent.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger()
    logger.setLevel(config.log_level.upper())
    logger.addHandler(RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3))
    os.chmod(path, 0o600)
    logger.addHandler(logging.StreamHandler())


def doctor(config):
    import platform
    import shutil
    print("OS:", platform.platform())
    print("Python:", platform.python_version())
    print("Display server:", os.environ.get("XDG_SESSION_TYPE", "unknown"))
    print("AT-SPI:", "available" if _atspi() else "unavailable")
    print("X11 inspection:", "available" if shutil.which("xprop") else "unavailable")
    print("ClickUp token:", "configured" if config.token else "missing")
    print("Workspace ID:", "configured" if config.workspace_id else "missing")
    print("Employee ID:", "configured" if config.user_id else "missing; use test-clickup to discover")
    tracker = LinuxDesktopTimeTrackerAdapter()
    print("TechTime process:", "found" if tracker.is_available() else "not found")
    print("Desktop live controls: unverified and disabled")
    print("Adapter:", config.tracker_adapter, "dry run:", config.dry_run)


def _atspi():
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
        return bool(Atspi.get_desktop(0))
    except Exception:
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description="ClickUp to TechTime local agent")
    parser.add_argument("command", choices=["doctor", "test-clickup", "inspect-tracker", "run", "status", "pause", "resume", "reconcile", "webhook-server"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.dry_run:
            os.environ["DRY_RUN"] = "true"
        config = Config.from_env()
        if args.command == "doctor":
            doctor(config)
            return 0
        if args.command == "inspect-tracker":
            from scripts.inspect_desktop import inspect
            inspect()
            return 0
        if args.command == "test-clickup":
            client = ClickUpClient(config)
            user = client.user()
            teams = client.teams()
            print("ClickUp user ID:", user["id"])
            print("Available workspace IDs:", ", ".join(str(t["id"]) for t in teams))
            return 0
        if not config.user_id or not config.workspace_id:
            raise ValueError("CLICKUP_USER_ID and CLICKUP_WORKSPACE_ID are required")
        if args.command == "status":
            if not config.database_path.exists():
                print("No local state yet")
                return 0
            db = sqlite3.connect(config.database_path)
            rows = db.execute("SELECT key,value FROM application_state WHERE employee_id=?", (config.user_id,)).fetchall()
            print(json.dumps({k: json.loads(v) for k, v in rows}, indent=2))
            db.close()
            return 0
        if args.command in {"pause", "resume"}:
            store = Store(config.database_path, config.user_id, config.workspace_id, lock=False)
            if args.command == "pause":
                active = store.state("running_task_id")
                store.set_state("pause_requested", True)
                store.set_state("mode", "PAUSED")
                if active:
                    store.queue("stop", active)
            else:
                store.set_state("pause_requested", False)
                store.set_state("mode", "PENDING_RECONCILIATION")
            store.audit(args.command, "requested by employee")
            store.close()
            print(args.command, "recorded; agent observes it on its next cycle")
            return 0
        if args.command == "webhook-server":
            if config.event_source != "webhook":
                raise ValueError("EVENT_SOURCE=webhook required")
            from src.clickup.webhook import create_app
            import uvicorn
            app = create_app(config, lambda lock=False: Store(config.database_path, config.user_id, config.workspace_id, lock=lock))
            uvicorn.run(app, host="127.0.0.1", port=8765)
            return 0
        if args.command == "run" and not config.dry_run and not config.token:
            raise ValueError("ClickUp token required for live mode")
        if args.command == "run" and not config.dry_run and config.tracker_adapter != "mock":
            raise ValueError("TechTime live controls have not been verified")
        setup_logging(config)
        store = Store(config.database_path, config.user_id, config.workspace_id)
        try:
            client = ClickUpClient(config)
            tracker = MockTimeTrackerAdapter() if config.tracker_adapter == "mock" else LinuxDesktopTimeTrackerAdapter()
            orchestrator = Orchestrator(config, store, tracker)
            if args.command == "reconcile":
                cycle(config, client, store, orchestrator)
            else:
                run(config, client, store, orchestrator)
        finally:
            store.close()
        return 0
    except (ValueError, ClickUpError, RuntimeError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
