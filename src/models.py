from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    url: str
    status: str
    assignees: tuple[str, ...]
    list_id: str = ""
    tags: tuple[str, ...] = ()
    archived: bool = False
    raw: dict[str, Any] | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "Task":
        kept = {key: data.get(key) for key in ("id", "name", "url", "status", "archived", "date_created")}
        kept["assignees"] = [{"id": a["id"]} for a in data.get("assignees", []) if "id" in a]
        kept["list"] = {"id": (data.get("list") or {}).get("id")}
        kept["tags"] = [{"name": t.get("name")} for t in data.get("tags", [])]
        return cls(
            id=str(data["id"]), title=str(data.get("name") or ""), url=str(data.get("url") or ""),
            status=str((data.get("status") or {}).get("status") or ""),
            assignees=tuple(str(a["id"]) for a in data.get("assignees", []) if "id" in a),
            list_id=str((data.get("list") or {}).get("id") or ""),
            tags=tuple(str(t.get("name", "")) for t in data.get("tags", [])),
            archived=bool(data.get("archived", False)), raw=kept,
        )

    def eligible(self, config) -> bool:
        match = (self.status.casefold() == config.status.casefold() if config.trigger_mode == "status"
                 else config.tag.casefold() in {t.casefold() for t in self.tags})
        return (match and not self.archived and config.user_id in self.assignees and
                (config.allow_multiple_assignees or len(self.assignees) == 1))


@dataclass(frozen=True)
class Transition:
    task_id: str
    entered: bool
    observed_at: str
    source_at: str | None = None
    actor_id: str | None = None
    event_key: str | None = None
