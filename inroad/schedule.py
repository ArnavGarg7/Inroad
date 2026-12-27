"""Daily run through Windows Task Scheduler. Catches up if the laptop was off at the set time."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from .config import ROOT

TASK = "InroadDailyBrief"


def task_xml(at: str, python: Path, folder: Path) -> str:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        raise SystemExit("Use a 24-hour time such as 08:00")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers><CalendarTrigger><StartBoundary>2026-01-01T{at}:00</StartBoundary>
    <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>PT45M</ExecutionTimeLimit>
  </Settings>
  <Actions><Exec><Command>{escape(str(python))}</Command>
    <Arguments>-m inroad brief --unattended</Arguments>
    <WorkingDirectory>{escape(str(folder))}</WorkingDirectory></Exec></Actions>
</Task>"""


def install(at: str) -> int:
    quiet = Path(sys.executable).with_name("pythonw.exe")
    xml = task_xml(at, quiet if quiet.exists() else Path(sys.executable), ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "task.xml"
        path.write_text(xml, encoding="utf-16")
        code = subprocess.run(["schtasks", "/Create", "/TN", TASK, "/XML", str(path), "/F"]).returncode
    print(f"Inroad is on. It runs by itself every day at {at} and shows a pop-up when the page is ready." if code == 0 else "Windows refused to create the task.")
    return code


def remove() -> int:
    return subprocess.run(["schtasks", "/Delete", "/TN", TASK, "/F"]).returncode
