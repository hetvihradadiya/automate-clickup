from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class TrackerTask:
    id: str
    title: str
    url: str
    clickup_id: str


class AmbiguousTask(RuntimeError):
    pass


class TimeTrackerAdapter(ABC):
    @abstractmethod
    def is_available(self) -> bool: ...
    @abstractmethod
    def check_capabilities(self) -> dict: ...
    @abstractmethod
    def get_current_user(self) -> str | None: ...
    @abstractmethod
    def get_running_task(self) -> TrackerTask | None: ...
    @abstractmethod
    def list_tasks(self) -> list[TrackerTask]: ...
    @abstractmethod
    def create_task(self, title: str, url: str, clickup_id: str) -> TrackerTask: ...
    @abstractmethod
    def start_task(self, task: TrackerTask) -> None: ...
    @abstractmethod
    def stop_task(self, task: TrackerTask) -> None: ...

    def find_task_by_clickup_id(self, clickup_id: str) -> TrackerTask | None:
        matches = [t for t in self.list_tasks() if t.clickup_id == clickup_id]
        if len(matches) > 1:
            raise AmbiguousTask(f"multiple tracker rows for ClickUp ID {clickup_id}")
        return matches[0] if matches else None

    def verify_timer_running(self, task: TrackerTask) -> bool:
        current = self.get_running_task()
        return bool(current and current.id == task.id)

    def verify_timer_stopped(self, task: TrackerTask) -> bool:
        current = self.get_running_task()
        return not current or current.id != task.id

    def get_health(self) -> dict:
        return {"available": self.is_available(), "capabilities": self.check_capabilities()}
