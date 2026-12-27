"""Tells you the page is ready, with a pop-up that stays until you answer it."""
import json
import subprocess
import sys
import webbrowser
from pathlib import Path

POPUP = Path(__file__).with_name("popup.py")


def _python() -> str:
    """The main Python install without a console. The pop-up needs nothing from the project's own packages."""
    base = Path(getattr(sys, "_base_executable", None) or sys.executable)
    quiet = base.with_name("pythonw.exe")
    return str(quiet if quiet.exists() else base)


def notify(title: str, lines: list[str], page: Path) -> bool:
    """True if the pop-up is showing. Otherwise the page itself is opened, so the brief is never missed."""
    url = page.as_uri()
    command = [_python(), str(POPUP), json.dumps({"title": title, "lines": lines, "url": url})]
    detached = getattr(subprocess, "DETACHED_PROCESS", 0)
    breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
    # Leaving the scheduler's group lets the pop-up outlive the task. Some setups forbid that, so try without it too.
    for flags in dict.fromkeys((detached | breakaway, detached)):
        try:
            popup = subprocess.Popen(command, creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        except OSError as exc:
            print("Pop-up not started:", exc)
            continue
        try:
            popup.wait(timeout=4)  # a healthy pop-up is still open after 4 seconds
        except subprocess.TimeoutExpired:
            print("Pop-up is showing.")
            return True
        if popup.returncode == 0:
            print("Pop-up was answered.")
            return True
        print("Pop-up failed:", (popup.stderr.read() or b"").decode(errors="replace")[-300:])
        break
    print("Opening the page in the browser instead.")
    webbrowser.open(url)
    return False
