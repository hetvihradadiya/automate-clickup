"""Transition detection and one-timer orchestration. External actions are queued first."""
import logging
from datetime import datetime, timezone
from src.models import Transition, utcnow

LOG = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self, config, store, tracker):
        self.config, self.store, self.tracker = config, store, tracker

    def observe(self, tasks: dict):
        """Consume a complete polling snapshot. Absence is never interpreted as deletion."""
        old = self.store.snapshots()
        baseline = not self.store.state("baseline_complete", False)
        previous_poll = self.store.state("last_poll_at")
        observed_at = utcnow()
        entered, active_exited = [], False
        current_id = self.store.state("running_task_id")
        for task_id, task in tasks.items():
            prior = old.get(task_id)
            before = bool(prior and prior.eligible(self.config))
            after = task.eligible(self.config)
            if not baseline and prior is not None and before != after:
                tr = Transition(task_id, after, observed_at)
                transition_id = self.store.add_transition(tr)
                if after:
                    entered.append((task_id, transition_id))
                elif task_id == current_id:
                    active_exited = True
            elif not baseline and prior is None and after:
                # Only a confirmed recent creation or explicit opt-in starts a newly seen task.
                created = (task.raw or {}).get("date_created")
                recent = False
                if previous_poll and created:
                    try:
                        recent = datetime.fromtimestamp(int(created) / 1000, timezone.utc) >= datetime.fromisoformat(previous_poll)
                    except (ValueError, OverflowError):
                        pass
                if recent or self.config.auto_start_existing:
                    transition_id = self.store.add_transition(Transition(task_id, True, observed_at))
                    entered.append((task_id, transition_id))
            self.store.save_snapshot(task)
        self.store.set_state("last_poll_at", observed_at)
        if baseline:
            self.store.set_state("baseline_complete", True)
            self.store.audit("baseline", f"stored {len(tasks)} tasks without starting timers")
            return
        if len(entered) > 1:
            self.store.audit("ambiguous_order", "multiple polling entries in one cycle; stable task ID fallback")
            entered.sort(key=lambda item: item[0])
        if entered:
            target, transition_id = entered[-1]
            if self.store.state("mode") != "PAUSED" and not self.store.state("pause_requested", False):
                self.store.queue("switch", target, transition_id)
        elif active_exited:
            previous = self.store.latest_entry(tasks, self.config) if self.config.auto_resume_previous else None
            if previous and not self.store.state("pause_requested", False):
                self.store.queue("switch", previous["task_id"], previous["id"])
            else:
                self.store.queue("stop", current_id)

    def process_pending(self, tasks: dict):
        current = self.tracker.get_running_task() if self.tracker.is_available() else None
        expected = self.store.state("running_task_id")
        resuming = self.store.state("mode") == "PENDING_RECONCILIATION"
        if current and not expected and not resuming:
            self.store.set_state("mode", "MANUAL_OVERRIDE")
            self.store.audit("manual_override", "existing manual timer detected")
            return
        if current and expected and current.clickup_id != expected and not resuming:
            self.store.set_state("mode", "MANUAL_OVERRIDE")
            self.store.audit("manual_override", "timer changed outside automation")
            return
        if expected and not current and self.store.state("mode") == "RUNNING":
            self.store.set_state("mode", "MANUAL_OVERRIDE")
            self.store.audit("manual_override", "timer stopped outside automation")
            return
        if self.store.state("pause_requested", False) and current and current.clickup_id == expected:
            if not any(a["kind"] == "stop" and a["task_id"] == expected for a in self.store.pending()):
                self.store.queue("stop", expected)
        for action in self.store.pending():
            task_id, kind = action["task_id"], action["kind"]
            if kind == "switch":
                target = tasks.get(task_id)
                latest = self.store.latest_entry(tasks, self.config)
                if not target or not target.eligible(self.config) or not latest or latest["task_id"] != task_id:
                    self.store.finish(action["id"], "stale")
                    continue
            if self.config.respect_manual_override and (self.store.state("mode") in ("PAUSED", "MANUAL_OVERRIDE") or self.store.state("pause_requested", False)) and kind != "stop":
                continue
            if self.config.dry_run:
                self.store.audit("dry_run", f"would {kind} task {task_id}")
                continue
            if not self.tracker.is_available():
                self.store.set_state("mode", "PENDING_RECONCILIATION")
                continue
            try:
                self._execute(action, tasks)
                self.store.finish(action["id"], "done")
            except Exception as exc:
                self.store.set_state("mode", "ERROR")
                self.store.audit("action_error", f"{kind} failed: {type(exc).__name__}")
                LOG.exception("tracker action failed")
                break

    def _execute(self, action, tasks):
        kind, task_id = action["kind"], action["task_id"]
        was_paused = self.store.state("mode") == "PAUSED" or self.store.state("pause_requested", False)
        current = self.tracker.get_running_task()
        if kind == "stop":
            if current and current.clickup_id == task_id:
                self.store.set_state("mode", "STOPPING")
                self.tracker.stop_task(current)
                if not self.tracker.verify_timer_stopped(current):
                    raise RuntimeError("stop could not be verified")
                self.store.session_stopped(task_id)
            self.store.set_state("running_task_id", None)
            self.store.set_state("mode", "PAUSED" if was_paused else "IDLE")
            self.store.audit("stopped", f"task {task_id}")
            return
        task = tasks[task_id]
        if not task.url.startswith("https://app.clickup.com/t/"):
            raise ValueError("missing or invalid ClickUp task URL")
        if current and current.clickup_id == task_id:
            if not self.tracker.verify_timer_running(current):
                raise RuntimeError("running timer not verified")
            self.store.set_state("running_task_id", task_id)
            self.store.set_state("mode", "RUNNING")
            return
        if current:
            self.store.set_state("mode", "STOPPING")
            self.tracker.stop_task(current)
            if not self.tracker.verify_timer_stopped(current):
                raise RuntimeError("previous timer did not stop")
            self.store.session_stopped(current.clickup_id)
            self.store.set_state("running_task_id", None)
        self.store.set_state("mode", "STARTING")
        # Search first: creation may have succeeded before a previous crash.
        existing = self.tracker.find_task_by_clickup_id(task_id)
        if existing is None:
            existing = self.tracker.create_task(task.title, task.url, task.id)
        self.store.save_mapping(task, existing.id)
        if not self.tracker.verify_timer_running(existing):
            self.tracker.start_task(existing)
        if not self.tracker.verify_timer_running(existing):
            raise RuntimeError("new timer did not start")
        self.store.session_started(task_id)
        self.store.set_state("running_task_id", task_id)
        self.store.set_state("mode", "RUNNING")
        self.store.audit("started", f"task {task_id}")
