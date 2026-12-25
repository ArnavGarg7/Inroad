"""Windows notification that opens today's page when clicked."""
import base64
import os
import subprocess
import webbrowser
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

# Windows only shows notifications from a registered app. PowerShell is registered on every PC.
APP = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"


def toast_xml(title: str, lines: list[str], url: str) -> str:
    text = "".join(f"<text>{escape(x)}</text>" for x in [title, *lines[:2]])
    link = quoteattr(url)
    # "reminder" keeps it on screen until it is clicked or dismissed
    return (f'<toast scenario="reminder" activationType="protocol" launch={link}><visual><binding template="ToastGeneric">{text}</binding></visual>'
            f'<actions><action content="Open" activationType="protocol" arguments={link}/>'
            f'<action content="Dismiss" activationType="system" arguments="dismiss"/></actions></toast>')


def script(xml: str) -> str:
    data = base64.b64encode(xml.encode("utf-8")).decode()
    return ("$ErrorActionPreference='Stop';"
            "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]|Out-Null;"
            "[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom,ContentType=WindowsRuntime]|Out-Null;"
            "$x=New-Object Windows.Data.Xml.Dom.XmlDocument;"
            f"$x.LoadXml([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{data}')));"
            f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP}').Show("
            "(New-Object Windows.UI.Notifications.ToastNotification $x))")


def notify(title: str, lines: list[str], page: Path) -> bool:
    """True if a notification was shown. Otherwise the page is opened, so the brief is never missed."""
    url = page.as_uri()
    if os.name == "nt":
        encoded = base64.b64encode(script(toast_xml(title, lines, url)).encode("utf-16-le")).decode()
        try:
            r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], timeout=60,
                               capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0:
                return True
            print("Windows did not show the notification:", r.stderr.decode(errors="replace")[:300])
        except (OSError, subprocess.TimeoutExpired) as exc:
            print("Windows did not show the notification:", exc)
    webbrowser.open(url)
    return False
