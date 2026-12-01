import hashlib
import hmac
from dataclasses import replace
import pytest
import requests
from src.config import Config
from src.models import Task, Transition
from src.storage.database import Store
from src.tracker.mock import MockTimeTrackerAdapter
from src.automation.orchestrator import Orchestrator
from src.clickup.webhook import verify_signature, parse_events, minimal_payload, create_app
from src.clickup.client import ClickUpClient, ClickUpError
from src.clickup.poller import cycle
from src.main import main
from src.tracker.desktop import LinuxDesktopTimeTrackerAdapter


def task(id, status="to do", user="7", title=None, assignees=None):
    raw = {"id": id, "name": title or id, "url": f"https://app.clickup.com/t/{id}",
           "status": {"status": status}, "assignees": [{"id": x} for x in (assignees if assignees is not None else [user])],
           "list": {"id": "list"}}
    return Task.from_api(raw)


@pytest.fixture
def setup(tmp_path):
    config = Config(token="test", workspace_id="w", user_id="7", dry_run=False, live_ack=True,
                    database_path=tmp_path / "state.db")
    store = Store(config.database_path, config.user_id, config.workspace_id)
    tracker = MockTimeTrackerAdapter()
    yield config, store, tracker, Orchestrator(config, store, tracker)
    store.close()


def apply(orch, tasks):
    orch.observe(tasks)
    orch.process_pending(tasks)


def test_baseline_and_latest_wins(setup):
    c, s, t, o = setup
    a, b, d = task("a"), task("b"), task("d")
    apply(o, {x.id: x for x in (a, b, d)})
    assert t.running is None
    a = task("a", "in progress")
    apply(o, {x.id: x for x in (a, b, d)})
    assert t.running.clickup_id == "a"
    b = task("b", "in progress")
    apply(o, {x.id: x for x in (a, b, d)})
    assert t.running.clickup_id == "b"
    a = task("a", "in progress", title="edited")
    apply(o, {x.id: x for x in (a, b, d)})
    assert t.running.clickup_id == "b"
    a = task("a", "done")
    apply(o, {x.id: x for x in (a, b, d)})
    a = task("a", "in progress")
    apply(o, {x.id: x for x in (a, b, d)})
    assert t.running.clickup_id == "a"
    assert len(t.tasks) == 2


def test_active_exit_stops_without_fallback(setup):
    c, s, t, o = setup
    a, b = task("a"), task("b")
    apply(o, {"a": a, "b": b})
    a = task("a", "in progress")
    apply(o, {"a": a, "b": b})
    b = task("b", "in progress")
    apply(o, {"a": a, "b": b})
    b = task("b", "done")
    apply(o, {"a": a, "b": b})
    assert t.running is None
    assert s.state("mode") == "IDLE"


def test_optional_resume_previous_on_exit(setup):
    c, s, t, _ = setup
    o = Orchestrator(replace(c, auto_resume_previous=True), s, t)
    a, b = task("a"), task("b")
    apply(o, {"a": a, "b": b})
    a = task("a", "in progress")
    apply(o, {"a": a, "b": b})
    b = task("b", "in progress")
    apply(o, {"a": a, "b": b})
    b = task("b", "done")
    apply(o, {"a": a, "b": b})
    assert t.running.clickup_id == "a"


def test_stop_failure_blocks_start(setup):
    c, s, t, o = setup
    a, b = task("a"), task("b")
    apply(o, {"a": a, "b": b})
    a = task("a", "in progress")
    apply(o, {"a": a, "b": b})
    t.fail_stop = True
    b = task("b", "in progress")
    apply(o, {"a": a, "b": b})
    assert t.running.clickup_id == "a"
    assert len(t.tasks) == 1
    assert s.state("mode") == "ERROR"


def test_pause_and_manual_stop(setup):
    c, s, t, o = setup
    a = task("a")
    apply(o, {"a": a})
    s.set_state("mode", "PAUSED")
    a = task("a", "in progress")
    apply(o, {"a": a})
    assert t.running is None
    s.set_state("mode", "PENDING_RECONCILIATION")
    class Client:
        def all_tasks(self): return {"a": a}
    cycle(c, Client(), s, o)
    assert t.running.clickup_id == "a"
    t.running = None
    o.process_pending({"a": a})
    assert s.state("mode") == "MANUAL_OVERRIDE"


def test_ownership_and_no_false_deletion(setup):
    c, s, t, o = setup
    apply(o, {"a": task("a")})
    apply(o, {"a": task("a", "in progress", assignees=["7", "8"])})
    assert t.running is None
    apply(o, {})  # disappearance does not prove deletion or completion
    assert t.running is None


def test_webhook_signature_and_parsing():
    body = b'{"event":"taskStatusUpdated"}'
    sig = hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    assert verify_signature("secret", body, sig)
    assert not verify_signature("secret", body + b"x", sig)
    c = Config(token="", workspace_id="w", user_id="7", event_source="webhook", webhook_secret="secret", webhook_id="wh")
    payload = {"webhook_id": "wh", "task_id": "a", "event": "taskStatusUpdated",
               "history_items": [{"id": "h1", "field": "status", "date": "1642734631523", "user": {"id": 7},
                                  "before": {"status": "to do"}, "after": {"status": "in progress"}}]}
    parsed = parse_events(payload, c)
    assert parsed[0][0] == "wh:h1"
    assert parsed[0][1].entered and parsed[0][1].actor_id == "7"


def test_strict_actor_requires_webhook():
    with pytest.raises(ValueError, match="actor"):
        Config(token="", workspace_id="w", user_id="7", require_actor_match=True)


class Response:
    def __init__(self, code, data, headers=None):
        self.status_code, self.data, self.headers = code, data, headers or {}
    def json(self): return self.data


class Session:
    def __init__(self, responses): self.responses = iter(responses); self.calls = []
    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers, timeout))
        return next(self.responses)


def test_pagination_and_rate_limit():
    c = Config(token="fake", workspace_id="w", user_id="7", max_pages=3)
    sess = Session([Response(429, {}, {"X-RateLimit-Reset": "0"}),
                    Response(200, {"tasks": [task(str(i)).raw for i in range(100)]}),
                    Response(200, {"tasks": [task("last").raw]})])
    client = ClickUpClient(c, sess, sleep=lambda _: None)
    tasks = client.all_tasks()
    assert len(tasks) == 101
    assert sess.calls[0][2]["Authorization"] == "fake"


def test_incomplete_page_never_commits_snapshot(setup):
    c, s, t, o = setup
    sess = Session([Response(200, {"wrong": []})])
    with pytest.raises(ClickUpError):
        o.observe(ClickUpClient(c, sess).all_tasks())
    assert s.state("baseline_complete") is None


def test_duplicate_webhook_and_out_of_order_entry(setup):
    c, s, t, o = setup
    payload = {"event": "taskStatusUpdated", "task_id": "a", "webhook_id": "wh"}
    assert s.ingest("wh:h1", "wh", "a", payload)
    assert not s.ingest("wh:h1", "wh", "a", payload)
    tasks = {"a": task("a", "in progress"), "b": task("b", "in progress")}
    s.add_transition(Transition("b", True, "2026-01-01T11:00:00+00:00", "2026-01-01T11:00:00+00:00", "7", "wh:new"))
    s.add_transition(Transition("a", True, "2026-01-01T12:00:00+00:00", "2026-01-01T10:00:00+00:00", "7", "wh:old"))
    assert s.latest_entry(tasks, c)["task_id"] == "b"
    s.queue("switch", "a")
    o.process_pending(tasks)
    assert t.running is None


def test_manual_recording_is_preserved(setup):
    c, s, t, o = setup
    manual = t.create_task("manual", "", "other")
    t.start_task(manual)
    o.process_pending({})
    assert s.state("mode") == "MANUAL_OVERRIDE"
    assert t.running == manual


def test_recovery_searches_tracker_before_creation(setup):
    c, s, t, o = setup
    a = task("a", "in progress")
    existing = t.create_task(a.title, a.url, a.id)
    s.add_transition(Transition("a", True, "2026-01-01T11:00:00+00:00"))
    s.queue("switch", "a")
    o.process_pending({"a": a})
    assert t.running == existing
    assert len(t.tasks) == 1


def test_employee_state_isolation(tmp_path):
    path = tmp_path / "state.db"
    a = Store(path, "employee-a", "w", lock=False)
    b = Store(path, "employee-b", "w", lock=False)
    a.set_state("mode", "PAUSED")
    assert b.state("mode") is None
    a.close(); b.close()


def test_webhook_delete_and_tag():
    c = Config(token="", workspace_id="w", user_id="7", event_source="webhook", webhook_secret="secret", webhook_id="wh")
    deleted = parse_events({"event": "taskDeleted", "webhook_id": "wh", "task_id": "a"}, c)
    assert deleted[0][2]
    tag_config = replace(c, trigger_mode="tag", tag="working")
    payload = {"event": "taskTagUpdated", "webhook_id": "wh", "task_id": "a", "history_items": [
        {"id": "h", "field": "tag", "date": "1642734631523", "before": None,
         "after": [{"name": "working"}], "user": {"id": 7}}]}
    assert parse_events(payload, tag_config)[0][1].entered


def test_webhook_storage_discards_private_fields():
    payload = {"webhook_id": "wh", "task_id": "a", "event": "taskStatusUpdated", "private": "secret"}
    item = {"id": "h", "field": "status", "date": "1642734631523", "user": {"id": 7, "email": "private@example.com"},
            "before": {"status": "to do", "private": "secret"}, "after": {"status": "in progress"}}
    clean = minimal_payload(payload, item)
    assert "secret" not in str(clean)
    assert "private@example.com" not in str(clean)


def test_task_snapshot_keeps_only_timer_fields():
    raw = task("a").raw
    raw["description"] = "private project notes"
    raw["assignees"][0]["email"] = "private@example.com"
    clean = Task.from_api(raw).raw
    assert "description" not in clean
    assert "email" not in clean["assignees"][0]


def test_signed_webhook_ingestion_deduplicates(setup):
    from fastapi.testclient import TestClient
    import json
    c, s, t, o = setup
    wc = replace(c, event_source="webhook", webhook_secret="secret", webhook_id="wh")
    app = create_app(wc, lambda lock=False: Store(c.database_path, c.user_id, c.workspace_id, lock=lock))
    body = json.dumps({"webhook_id": "wh", "task_id": "a", "event": "taskStatusUpdated", "history_items": [
        {"id": "h", "field": "status", "date": "1642734631523", "user": {"id": 7, "email": "private@example.com"},
         "before": {"status": "to do"}, "after": {"status": "in progress"}}]}).encode()
    with TestClient(app) as client:
        assert client.post("/clickup/webhook", content=body, headers={"X-Signature": "bad"}).status_code == 401
        sig = hmac.new(b"secret", body, hashlib.sha256).hexdigest()
        assert client.post("/clickup/webhook", content=body, headers={"X-Signature": sig}).status_code == 200
        assert client.post("/clickup/webhook", content=body, headers={"X-Signature": sig}).status_code == 200
    rows = s.unprocessed_events()
    assert len(rows) == 1
    assert "private@example.com" not in rows[0]["payload"]


def test_pause_stops_timer_and_resume_selects_latest(setup):
    c, s, t, o = setup
    a = task("a")
    apply(o, {"a": a})
    a = task("a", "in progress")
    apply(o, {"a": a})
    assert t.running.clickup_id == "a"
    s.set_state("mode", "PAUSED")
    s.queue("stop", "a")
    o.process_pending({"a": a})
    assert t.running is None
    assert s.state("mode") == "PAUSED"
    s.set_state("mode", "PENDING_RECONCILIATION")
    class Client:
        def all_tasks(self): return {"a": a}
    cycle(c, Client(), s, o)
    assert t.running.clickup_id == "a"


def test_transition_during_pause_preserves_pending_stop(setup):
    c, s, t, o = setup
    a, b = task("a"), task("b")
    apply(o, {"a": a, "b": b})
    a = task("a", "in progress")
    apply(o, {"a": a, "b": b})
    s.set_state("mode", "PAUSED")
    s.queue("stop", "a")
    b = task("b", "in progress")
    o.observe({"a": a, "b": b})
    assert s.pending()[0]["kind"] == "stop"
    o.process_pending({"a": a, "b": b})
    assert t.running is None
    assert s.state("mode") == "PAUSED"


def test_pause_request_stops_timer_even_if_mode_was_overwritten(setup):
    c, s, t, o = setup
    a = task("a")
    apply(o, {"a": a})
    a = task("a", "in progress")
    apply(o, {"a": a})
    assert t.running.clickup_id == "a"
    s.set_state("pause_requested", True)
    o.process_pending({"a": a})
    assert t.running is None
    assert s.state("mode") == "PAUSED"


def test_webhook_cycle_starts_and_deletion_stops(setup):
    c, s, t, _ = setup
    wc = replace(c, event_source="webhook", webhook_secret="secret", webhook_id="wh", require_actor_match=True)
    o = Orchestrator(wc, s, t)
    a = task("a", "in progress")
    class Client:
        def __init__(self): self.tasks = {"a": a}
        def all_tasks(self): return self.tasks
    client = Client()
    entry = {"webhook_id": "wh", "task_id": "a", "event": "taskStatusUpdated", "history_items": [
        {"id": "entry", "field": "status", "date": "1642734631523", "user": {"id": 7},
         "before": {"status": "to do"}, "after": {"status": "in progress"}}]}
    assert s.ingest("wh:entry", "wh", "a", entry)
    cycle(wc, client, s, o)
    assert t.running.clickup_id == "a"
    assert not s.unprocessed_events()
    assert not s.ingest("wh:entry", "wh", "a", entry)
    deletion = {"webhook_id": "wh", "task_id": "a", "event": "taskDeleted"}
    assert s.ingest("wh:delete:a", "wh", "a", deletion)
    client.tasks = {}
    cycle(wc, client, s, o)
    assert t.running is None


def test_webhook_actor_policy_rejects_manager(setup):
    c, s, t, _ = setup
    wc = replace(c, event_source="webhook", webhook_secret="secret", webhook_id="wh", require_actor_match=True)
    o = Orchestrator(wc, s, t)
    payload = {"webhook_id": "wh", "task_id": "a", "event": "taskStatusUpdated", "history_items": [
        {"id": "h", "field": "status", "date": "1642734631523", "user": {"id": 8},
         "before": {"status": "to do"}, "after": {"status": "in progress"}}]}
    s.ingest("wh:h", "wh", "a", payload)
    class Client:
        def all_tasks(self): return {"a": task("a", "in progress")}
    cycle(wc, Client(), s, o)
    assert t.running is None


def test_cli_pause_resume_and_status(tmp_path, monkeypatch, capsys):
    path = tmp_path / "state.db"
    monkeypatch.setenv("CLICKUP_USER_ID", "7")
    monkeypatch.setenv("CLICKUP_WORKSPACE_ID", "w")
    monkeypatch.setenv("DATABASE_PATH", str(path))
    store = Store(path, "7", "w")
    store.set_state("running_task_id", "a")
    store.close()
    assert main(["pause"]) == 0
    store = Store(path, "7", "w")
    assert store.state("mode") == "PAUSED"
    assert store.pending()[0]["kind"] == "stop"
    store.close()
    assert main(["status"]) == 0
    assert '"PAUSED"' in capsys.readouterr().out
    assert main(["resume"]) == 0
    store = Store(path, "7", "w")
    assert store.state("mode") == "PENDING_RECONCILIATION"
    store.close()


def test_desktop_adapter_fails_closed(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr("src.tracker.desktop.subprocess.run", lambda *a, **kw: SimpleNamespace(returncode=1))
    adapter = LinuxDesktopTimeTrackerAdapter()
    assert not adapter.is_available()
    assert adapter.check_capabilities()["start"] is False
    with pytest.raises(RuntimeError, match="not been verified"):
        adapter.start_task(None)


def test_client_handles_auth_and_network_timeout():
    c = Config(token="fake", workspace_id="w", user_id="7")
    auth = ClickUpClient(c, Session([Response(401, {})]))
    with pytest.raises(ClickUpError, match="authorization"):
        auth.user()
    class Flaky:
        def __init__(self): self.n = 0
        def get(self, *args, **kwargs):
            self.n += 1
            if self.n == 1: raise requests.Timeout()
            return Response(200, {"user": {"id": 7}})
    assert ClickUpClient(c, Flaky(), sleep=lambda _: None).user()["id"] == 7


def test_cli_doctor_and_explicit_dry_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "absent.db"))
    monkeypatch.setenv("CLICKUP_USER_ID", "7")
    monkeypatch.setenv("CLICKUP_WORKSPACE_ID", "w")
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("LIVE_MODE_ACK", "false")
    monkeypatch.setattr("src.main._atspi", lambda: False)
    monkeypatch.setattr("src.main.LinuxDesktopTimeTrackerAdapter.is_available", lambda self: False)
    assert main(["doctor", "--dry-run"]) == 0
    assert "TechTime process: not found" in capsys.readouterr().out
    assert main(["status", "--dry-run"]) == 0
    assert "No local state yet" in capsys.readouterr().out
    assert main(["test-clickup", "--dry-run"]) == 2
    assert "CLICKUP_API_TOKEN is missing" in capsys.readouterr().err
