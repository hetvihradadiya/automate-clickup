"""Read-only X11 and AT-SPI diagnostic. Does not click, type, or capture screens."""
import os
import subprocess


def inspect():
    print("session:", os.environ.get("XDG_SESSION_TYPE", "unknown"))
    print("display:", os.environ.get("DISPLAY", "unset"))
    for cmd in (["pgrep", "-afi", "[t]echtime"], ["xprop", "-root", "_NET_CLIENT_LIST"]):
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
            print(cmd[0], result.stdout.strip()[:1000] or "none")
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(cmd[0], type(exc).__name__)
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
        desktop = Atspi.get_desktop(0)
        for index in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(index)
            if "techtime" in (app.get_name() or "").lower():
                print("AT-SPI app:", app.get_name(), "children:", app.get_child_count())
                for child_index in range(min(app.get_child_count(), 40)):
                    child = app.get_child_at_index(child_index)
                    print("  ", child.get_role_name(), repr(child.get_name()))
    except Exception as exc:
        print("AT-SPI unavailable:", type(exc).__name__)


if __name__ == "__main__":
    inspect()
