"""SQLite state store. One process owns writes through an OS file lock."""
import fcntl
import json
import os
import sqlite3
from pathlib import Path
from src.models import Task, Transition, utcnow

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS employee_profiles (employee_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS task_snapshots (employee_id TEXT NOT NULL, workspace_id TEXT NOT NULL, task_id TEXT NOT NULL, payload TEXT NOT NULL, seen_at TEXT NOT NULL, PRIMARY KEY(employee_id,workspace_id,task_id));
CREATE TABLE IF NOT EXISTS task_mappings (employee_id TEXT NOT NULL, workspace_id TEXT NOT NULL, task_id TEXT NOT NULL, url TEXT NOT NULL, tracker_id TEXT, title TEXT NOT NULL, created_at TEXT NOT NULL, verified_at TEXT, PRIMARY KEY(employee_id,workspace_id,task_id));
CREATE TABLE IF NOT EXISTS status_transitions (id INTEGER PRIMARY KEY, employee_id TEXT NOT NULL, workspace_id TEXT NOT NULL, task_id TEXT NOT NULL, entered INTEGER NOT NULL, observed_at TEXT NOT NULL, source_at TEXT, actor_id TEXT, event_key TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS processed_events (event_key TEXT PRIMARY KEY, webhook_id TEXT NOT NULL, task_id TEXT NOT NULL, payload TEXT NOT NULL, received_at TEXT NOT NULL, processed_at TEXT);
CREATE TABLE IF NOT EXISTS timer_sessions (id INTEGER PRIMARY KEY, employee_id TEXT NOT NULL, task_id TEXT NOT NULL, started_at TEXT NOT NULL, stopped_at TEXT, verified INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pending_actions (id INTEGER PRIMARY KEY, employee_id TEXT NOT NULL, kind TEXT NOT NULL, task_id TEXT, transition_id INTEGER, status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS application_state (employee_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(employee_id,key));
CREATE TABLE IF NOT EXISTS audit_logs (id INTEGER PRIMARY KEY, employee_id TEXT NOT NULL, at TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_transitions_latest ON status_transitions(employee_id,workspace_id,entered,source_at,observed_at,id);
"""


class Store:
    def __init__(self, path: Path, employee_id: str, workspace_id: str, lock=True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.lock_file = None
        if lock:
            self.lock_file = open(str(self.path) + ".lock", "a+")
            os.chmod(str(self.path) + ".lock", 0o600)
            try:
                fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("another agent owns this state database") from exc
        self.db = sqlite3.connect(self.path)
        os.chmod(self.path, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("PRAGMA journal_mode=WAL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > 1:
            self.db.close()
            if self.lock_file:
                self.lock_file.close()
            raise RuntimeError("state database was created by a newer agent version")
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA user_version=1")
        self.employee_id, self.workspace_id = employee_id, workspace_id
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO employee_profiles VALUES (?,?,?)", (employee_id, workspace_id, utcnow()))

    def close(self):
        self.db.close()
        if self.lock_file:
            self.lock_file.close()

    def state(self, key, default=None):
        row = self.db.execute("SELECT value FROM application_state WHERE employee_id=? AND key=?", (self.employee_id, key)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_state(self, key, value):
        with self.db:
            self.db.execute("INSERT INTO application_state VALUES (?,?,?) ON CONFLICT(employee_id,key) DO UPDATE SET value=excluded.value",
                            (self.employee_id, key, json.dumps(value)))

    def audit(self, action, detail):
        with self.db:
            self.db.execute("INSERT INTO audit_logs(employee_id,at,action,detail) VALUES (?,?,?,?)",
                            (self.employee_id, utcnow(), action, detail))

    def snapshot(self, task_id):
        row = self.db.execute("SELECT payload FROM task_snapshots WHERE employee_id=? AND workspace_id=? AND task_id=?",
                              (self.employee_id, self.workspace_id, task_id)).fetchone()
        return Task.from_api(json.loads(row["payload"])) if row else None

    def snapshots(self):
        rows = self.db.execute("SELECT task_id,payload FROM task_snapshots WHERE employee_id=? AND workspace_id=?",
                               (self.employee_id, self.workspace_id)).fetchall()
        return {row["task_id"]: Task.from_api(json.loads(row["payload"])) for row in rows}

    def save_snapshot(self, task: Task):
        with self.db:
            self.db.execute("INSERT INTO task_snapshots VALUES (?,?,?,?,?) ON CONFLICT(employee_id,workspace_id,task_id) DO UPDATE SET payload=excluded.payload,seen_at=excluded.seen_at",
                            (self.employee_id, self.workspace_id, task.id, json.dumps(task.raw or {}), utcnow()))
            self.db.execute("UPDATE task_mappings SET title=?,url=? WHERE employee_id=? AND workspace_id=? AND task_id=?",
                            (task.title, task.url, self.employee_id, self.workspace_id, task.id))

    def add_transition(self, transition: Transition):
        with self.db:
            cur = self.db.execute("INSERT OR IGNORE INTO status_transitions(employee_id,workspace_id,task_id,entered,observed_at,source_at,actor_id,event_key) VALUES (?,?,?,?,?,?,?,?)",
                (self.employee_id, self.workspace_id, transition.task_id, int(transition.entered), transition.observed_at,
                 transition.source_at, transition.actor_id, transition.event_key))
            return cur.lastrowid if cur.rowcount else None

    def latest_entry(self, tasks, config):
        rows = self.db.execute("SELECT * FROM status_transitions WHERE employee_id=? AND workspace_id=? AND entered=1 ORDER BY COALESCE(source_at,observed_at) DESC, id DESC",
                               (self.employee_id, self.workspace_id)).fetchall()
        eligible = [r for r in rows if r["task_id"] in tasks and tasks[r["task_id"]].eligible(config)]
        if not eligible:
            return None
        first = eligible[0]
        tied = [r for r in eligible if (r["source_at"] or r["observed_at"]) == (first["source_at"] or first["observed_at"])]
        if len(tied) > 1:
            self.audit("ambiguous_order", "equal transition timestamps; stable task ID fallback")
            return sorted(tied, key=lambda r: r["task_id"])[-1]
        return first

    def queue(self, kind, task_id=None, transition_id=None):
        with self.db:
            self.db.execute("UPDATE pending_actions SET status='superseded',updated_at=? WHERE employee_id=? AND status='pending'",
                            (utcnow(), self.employee_id))
            cur = self.db.execute("INSERT INTO pending_actions(employee_id,kind,task_id,transition_id,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                                  (self.employee_id, kind, task_id, transition_id, utcnow(), utcnow()))
            return cur.lastrowid

    def pending(self):
        return self.db.execute("SELECT * FROM pending_actions WHERE employee_id=? AND status='pending' ORDER BY id",
                               (self.employee_id,)).fetchall()

    def finish(self, action_id, status):
        with self.db:
            self.db.execute("UPDATE pending_actions SET status=?,updated_at=? WHERE id=?", (status, utcnow(), action_id))

    def mapping(self, task_id):
        return self.db.execute("SELECT * FROM task_mappings WHERE employee_id=? AND workspace_id=? AND task_id=?",
                               (self.employee_id, self.workspace_id, task_id)).fetchone()

    def save_mapping(self, task, tracker_id):
        with self.db:
            self.db.execute("INSERT INTO task_mappings VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(employee_id,workspace_id,task_id) DO UPDATE SET url=excluded.url,tracker_id=excluded.tracker_id,title=excluded.title,verified_at=excluded.verified_at",
                (self.employee_id, self.workspace_id, task.id, task.url, tracker_id, task.title, utcnow(), utcnow()))

    def session_started(self, task_id):
        with self.db:
            self.db.execute("INSERT INTO timer_sessions(employee_id,task_id,started_at,verified) VALUES (?,?,?,1)",
                            (self.employee_id, task_id, utcnow()))

    def session_stopped(self, task_id):
        with self.db:
            self.db.execute("UPDATE timer_sessions SET stopped_at=? WHERE employee_id=? AND task_id=? AND stopped_at IS NULL",
                            (utcnow(), self.employee_id, task_id))

    def ingest(self, key, webhook_id, task_id, payload):
        with self.db:
            cur = self.db.execute("INSERT OR IGNORE INTO processed_events(event_key,webhook_id,task_id,payload,received_at) VALUES (?,?,?,?,?)",
                                  (key, webhook_id, task_id, json.dumps(payload), utcnow()))
            return bool(cur.rowcount)

    def unprocessed_events(self):
        return self.db.execute("SELECT * FROM processed_events WHERE processed_at IS NULL ORDER BY received_at,event_key").fetchall()

    def mark_event(self, key):
        with self.db:
            self.db.execute("UPDATE processed_events SET processed_at=? WHERE event_key=?", (utcnow(), key))
