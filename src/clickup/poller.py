"""Both event sources feed the same single-writer orchestrator."""
import logging
import time
from src.clickup.webhook import parse_events
from src.models import utcnow

LOG = logging.getLogger(__name__)


def cycle(config, client, store, orchestrator):
    # A complete snapshot is required before any state mutation.
    tasks = client.all_tasks()
    if config.event_source == "polling":
        orchestrator.observe(tasks)
    else:
        for row in store.unprocessed_events():
            import json
            payload = json.loads(row["payload"])
            for key, transition, exited, _ in parse_events(payload, config):
                if key != row["event_key"]:
                    continue
                task = tasks.get(transition.task_id)
                if transition.entered and config.require_actor_match and transition.actor_id != config.user_id:
                    store.audit("actor_rejected", f"task {transition.task_id}")
                elif transition.entered and task and task.eligible(config):
                    tid = store.add_transition(transition)
                    latest = store.latest_entry(tasks, config)
                    if tid and latest and latest["task_id"] == task.id and latest["id"] == tid and store.state("mode") != "PAUSED" and not store.state("pause_requested", False):
                        store.queue("switch", task.id, tid)
                elif exited and store.state("running_task_id") == transition.task_id and (not task or not task.eligible(config)):
                    store.add_transition(transition)
                    previous = store.latest_entry(tasks, config) if config.auto_resume_previous else None
                    if previous and not store.state("pause_requested", False):
                        store.queue("switch", previous["task_id"], previous["id"])
                    else:
                        store.queue("stop", transition.task_id)
                store.mark_event(key)
        # Webhook recovery: preserve snapshots for eligibility checks, no historical starts.
        for task in tasks.values():
            store.save_snapshot(task)
    if store.state("mode") == "PENDING_RECONCILIATION" and not store.pending():
        latest = store.latest_entry(tasks, config)
        if latest:
            store.queue("switch", latest["task_id"], latest["id"])
        else:
            store.set_state("mode", "IDLE")
    orchestrator.process_pending(tasks)
    return tasks


def run(config, client, store, orchestrator):
    while True:
        try:
            cycle(config, client, store, orchestrator)
            delay = config.poll_interval
            if client.rate_remaining is not None and int(client.rate_remaining) < 5 and client.rate_reset:
                delay = max(delay, min(120.0, float(client.rate_reset) - time.time()))
        except Exception:
            LOG.exception("cycle failed; state left intact")
            delay = max(config.poll_interval, 15)
        time.sleep(delay)
