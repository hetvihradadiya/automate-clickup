from src.tracker.base import TimeTrackerAdapter, TrackerTask


class MockTimeTrackerAdapter(TimeTrackerAdapter):
    """In-memory simulator; never creates a real TechTime time entry."""
    def __init__(self, user="mock-employee"):
        self.user = user
        self.tasks: list[TrackerTask] = []
        self.running: TrackerTask | None = None
        self.available = True
        self.fail_stop = False
        self.fail_start = False

    def is_available(self): return self.available
    def check_capabilities(self): return {"create": True, "start": True, "stop": True, "read": True, "simulated": True}
    def get_current_user(self): return self.user
    def get_running_task(self): return self.running
    def list_tasks(self): return list(self.tasks)

    def create_task(self, title, url, clickup_id):
        task = TrackerTask(str(len(self.tasks) + 1), title, url, clickup_id)
        self.tasks.append(task)
        return task

    def start_task(self, task):
        if self.fail_start:
            raise RuntimeError("simulated start failure")
        if self.running:
            raise RuntimeError("stop current task first")
        self.running = task

    def stop_task(self, task):
        if self.fail_stop:
            raise RuntimeError("simulated stop failure")
        if self.running and self.running.id == task.id:
            self.running = None
