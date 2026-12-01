"""Validated local configuration. No credentials are logged or persisted."""
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo
import os


def _bool(value: str) -> bool:
    if value.lower() not in {"true", "false", "1", "0", "yes", "no"}:
        raise ValueError(f"invalid boolean: {value}")
    return value.lower() in {"true", "1", "yes"}


def _ids(value: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in value.split(",") if x.strip())


@dataclass(frozen=True)
class Config:
    token: str = field(repr=False)
    workspace_id: str
    user_id: str
    status: str = "in progress"
    trigger_mode: str = "status"
    tag: str = ""
    poll_interval: float = 5.0
    event_source: str = "polling"
    tracker_adapter: str = "mock"
    dry_run: bool = True
    live_ack: bool = False
    auto_resume_previous: bool = False
    auto_start_existing: bool = False
    require_actor_match: bool = False
    respect_manual_override: bool = True
    allow_multiple_assignees: bool = False
    timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"
    include_subtasks: bool = False
    spaces: tuple[str, ...] = ()
    folders: tuple[str, ...] = ()
    lists: tuple[str, ...] = ()
    database_path: Path = Path.home() / ".local/state/clickup-techtime/state.sqlite3"
    webhook_secret: str = field(default="", repr=False)
    webhook_id: str = ""
    api_timeout: float = 10.0
    max_pages: int = 100

    def __post_init__(self) -> None:
        if self.event_source not in {"polling", "webhook"}:
            raise ValueError("EVENT_SOURCE must be polling or webhook")
        if self.tracker_adapter not in {"mock", "desktop"}:
            raise ValueError("TRACKER_ADAPTER must be mock or desktop")
        if self.trigger_mode not in {"status", "tag"}:
            raise ValueError("TRIGGER_MODE must be status or tag")
        if self.trigger_mode == "tag" and not self.tag:
            raise ValueError("IN_PROGRESS_TAG required in tag mode")
        if self.poll_interval < 1 or self.api_timeout <= 0 or self.max_pages < 1:
            raise ValueError("invalid interval, timeout or page limit")
        if self.require_actor_match and self.event_source == "polling":
            raise ValueError("strict actor matching requires webhook mode; polling has no actor")
        if self.event_source == "webhook" and not (self.webhook_secret and self.webhook_id):
            raise ValueError("webhook mode needs WEBHOOK_SECRET and WEBHOOK_ID")
        if not self.dry_run and not self.live_ack:
            raise ValueError("live mode requires LIVE_MODE_ACK=true")
        if not self.dry_run and self.tracker_adapter == "desktop":
            raise ValueError("desktop live mode is unavailable until TechTime selectors are verified")
        ZoneInfo(self.timezone)

    @classmethod
    def from_env(cls) -> "Config":
        e = os.environ
        def b(key: str, default: str) -> bool:
            return _bool(e.get(key, default))
        return cls(
            token=e.get("CLICKUP_API_TOKEN", ""), workspace_id=e.get("CLICKUP_WORKSPACE_ID", ""),
            user_id=e.get("CLICKUP_USER_ID", ""), status=e.get("IN_PROGRESS_STATUS", "in progress"),
            trigger_mode=e.get("TRIGGER_MODE", "status"), tag=e.get("IN_PROGRESS_TAG", ""),
            poll_interval=float(e.get("POLL_INTERVAL_SECONDS", "5")), event_source=e.get("EVENT_SOURCE", "polling"),
            tracker_adapter=e.get("TRACKER_ADAPTER", "mock"), dry_run=b("DRY_RUN", "true"),
            live_ack=b("LIVE_MODE_ACK", "false"), auto_resume_previous=b("AUTO_RESUME_PREVIOUS", "false"),
            auto_start_existing=b("AUTO_START_EXISTING_TASKS", "false"),
            require_actor_match=b("REQUIRE_ACTOR_MATCH", "false"),
            respect_manual_override=b("RESPECT_MANUAL_OVERRIDE", "true"),
            allow_multiple_assignees=b("ALLOW_MULTIPLE_ASSIGNEES", "false"),
            timezone=e.get("TIMEZONE", "Asia/Kolkata"), log_level=e.get("LOG_LEVEL", "INFO"),
            include_subtasks=b("INCLUDE_SUBTASKS", "false"), spaces=_ids(e.get("ALLOWED_SPACE_IDS", "")),
            folders=_ids(e.get("ALLOWED_FOLDER_IDS", "")), lists=_ids(e.get("ALLOWED_LIST_IDS", "")),
            database_path=Path(e["DATABASE_PATH"]).expanduser() if e.get("DATABASE_PATH") else
                          Path.home() / ".local/state/clickup-techtime" / f"{e.get('CLICKUP_USER_ID') or 'unconfigured'}.sqlite3",
            webhook_secret=e.get("WEBHOOK_SECRET", ""), webhook_id=e.get("WEBHOOK_ID", ""),
            api_timeout=float(e.get("API_TIMEOUT_SECONDS", "10")), max_pages=int(e.get("MAX_TASK_PAGES", "100")),
        )
