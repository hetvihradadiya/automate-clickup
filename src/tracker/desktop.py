"""Read-only discovery adapter. Live controls require verified TechTime semantics."""
import shutil
import subprocess
from src.tracker.base import TimeTrackerAdapter


class LinuxDesktopTimeTrackerAdapter(TimeTrackerAdapter):
    def is_available(self):
        result = subprocess.run(["pgrep", "-afi", "techtime"], capture_output=True, text=True, check=False)
        return result.returncode == 0

    def check_capabilities(self):
        return {"window_inspection": bool(shutil.which("xprop")), "timer_read": False, "create": False, "start": False,
                "stop": False, "verified_selectors": False}

    def get_current_user(self): return None
    def get_running_task(self): return None
    def list_tasks(self): return []

    def create_task(self, title, url, clickup_id):
        raise RuntimeError("TechTime create control has not been verified")

    def start_task(self, task):
        raise RuntimeError("TechTime start control has not been verified")

    def stop_task(self, task):
        raise RuntimeError("TechTime stop control has not been verified")
