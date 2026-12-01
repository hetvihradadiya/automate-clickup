"""Read-only ClickUp API client with bounded retries and complete pagination."""
import logging
import random
import time
import requests
from src.models import Task

LOG = logging.getLogger(__name__)


class ClickUpError(RuntimeError):
    pass


class ClickUpClient:
    base = "https://api.clickup.com/api/v2"

    def __init__(self, config, session=None, sleep=time.sleep):
        self.config = config
        self.session = session or requests.Session()
        self.sleep = sleep
        self.rate_remaining = None
        self.rate_reset = None

    def get(self, path, params=None):
        if not self.config.token:
            raise ClickUpError("CLICKUP_API_TOKEN is missing")
        for attempt in range(5):
            try:
                response = self.session.get(self.base + path, params=params,
                    headers={"Authorization": self.config.token, "Accept": "application/json"},
                    timeout=self.config.api_timeout)
            except requests.RequestException as exc:
                if attempt == 4:
                    raise ClickUpError(f"ClickUp network error: {type(exc).__name__}") from exc
                self.sleep(min(30, 2 ** attempt + random.random()))
                continue
            self.rate_remaining = response.headers.get("X-RateLimit-Remaining")
            self.rate_reset = response.headers.get("X-RateLimit-Reset")
            if response.status_code in (401, 403):
                raise ClickUpError(f"ClickUp authorization error ({response.status_code})")
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 4:
                    raise ClickUpError(f"ClickUp HTTP {response.status_code} after retries")
                delay = min(60.0, 2 ** attempt + random.random())
                if response.status_code == 429 and self.rate_reset:
                    try:
                        delay = max(delay, min(120.0, float(self.rate_reset) - time.time()))
                    except ValueError:
                        pass
                self.sleep(delay)
                continue
            if response.status_code >= 400:
                raise ClickUpError(f"ClickUp HTTP {response.status_code}")
            try:
                return response.json()
            except ValueError as exc:
                raise ClickUpError("ClickUp returned invalid JSON") from exc
        raise AssertionError("unreachable")

    def user(self):
        return self.get("/user")["user"]

    def teams(self):
        return self.get("/team")["teams"]

    def task(self, task_id):
        return Task.from_api(self.get(f"/task/{task_id}"))

    def all_tasks(self):
        c = self.config
        params = {"subtasks": str(c.include_subtasks).lower(), "include_closed": "true"}
        for key, values in (("space_ids[]", c.spaces), ("project_ids[]", c.folders), ("list_ids[]", c.lists)):
            if values:
                params[key] = list(values)
        tasks = {}
        for page in range(c.max_pages):
            payload = self.get(f"/team/{c.workspace_id}/task", {**params, "page": page})
            batch = payload.get("tasks")
            if not isinstance(batch, list):
                raise ClickUpError("Incomplete task page: tasks array missing")
            for raw in batch:
                task = Task.from_api(raw)
                tasks[task.id] = task
            # ClickUp pages contain at most 100 tasks. A short page completes the snapshot.
            if len(batch) < 100:
                return tasks
        raise ClickUpError("Task page cap reached; snapshot incomplete")
