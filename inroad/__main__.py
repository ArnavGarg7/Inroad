"""Command line: python -m inroad start | brief | schedule"""
import argparse
import os
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from .brief import build
from .config import ROOT, load_config, load_env, load_profile
from .llm import providers_from_env
from .render import to_html, to_markdown
from .schedule import install, remove
from .store import Store


def run_brief(args) -> int:
    load_env()
    providers = [] if args.no_llm else providers_from_env()
    if not providers and not args.no_llm:
        print("No API key found in .env, so this brief is ranked by rules, without AI summaries.")
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    store = Store(out / "seen.db")
    try:
        brief = build(load_config(), load_profile(), providers, store, log=print)
        if not brief.stories:
            print("Nothing new to report.")
            for note in brief.notes:
                print(f"  - {note}")
            return 1 if brief.sources_ok == 0 else 0
        stem = out / f"brief-{datetime.now():%Y-%m-%d}"
        page = stem.with_suffix(".html")
        if page.exists():  # a second run today must not erase the first brief
            stem = out / f"brief-{datetime.now():%Y-%m-%d-%H%M%S}"
            page = stem.with_suffix(".html")
        page.write_text(to_html(brief), encoding="utf-8")
        stem.with_suffix(".md").write_text(to_markdown(brief), encoding="utf-8")
        store.mark(brief.stories)  # only after the files are safely written
    finally:
        store.close()
    print(f"\n{len(brief.stories)} stories -> {page}")
    if args.open:
        webbrowser.open(page.as_uri())
    return 0


def run_unattended(args, attempts=4, wait=300, sleep=time.sleep) -> int:
    """The scheduled run: once a day, and patient when the internet isn't up yet."""
    if (ROOT / "output" / f"brief-{datetime.now():%Y-%m-%d}.html").exists():
        print("Today's brief is already done.")
        return 0
    code = 1
    for n in range(attempts):
        code = run_brief(args)
        if code == 0:
            break
        if n < attempts - 1:
            print("No source could be reached. Trying again shortly.")
            sleep(wait)
    return code


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    # pythonw (used by the daily schedule) has no console to print to
    if sys.stdout is None:
        (ROOT / "output").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(ROOT / "output" / "last-run.log", "w", encoding="utf-8", buffering=1)
    parser = argparse.ArgumentParser(prog="inroad")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("brief", help="build today's AI brief")
    b.add_argument("--open", action="store_true", help="open it in the browser")
    b.add_argument("--no-llm", action="store_true", help="rank by rules only, no API key needed")
    b.add_argument("--unattended", action="store_true", help="used by the daily schedule")
    st = sub.add_parser("start", help="switch the agent on: schedule it, then make the first brief")
    st.add_argument("--at", default="08:00", help="24-hour time, e.g. 08:00")
    s = sub.add_parser("schedule", help="run the brief every day (Windows)")
    s.add_argument("--at", default="08:00", help="24-hour time, e.g. 08:00")
    s.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    if args.cmd == "brief":
        return run_unattended(args) if args.unattended else run_brief(args)
    if os.name != "nt":
        print(f"On Mac or Linux, add a cron job that runs: cd {Path(ROOT)} && python -m inroad brief")
        return 1
    if args.cmd == "start":
        scheduled = install(args.at)
        first = run_brief(argparse.Namespace(no_llm=False, open=True))
        return scheduled or first
    return remove() if args.remove else install(args.at)


if __name__ == "__main__":
    sys.exit(main())
