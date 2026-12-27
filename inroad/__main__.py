"""Command line: python -m inroad start | brief | posts | popup | schedule"""
import argparse
import json
import os
import sys
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .brief import add_news_and_comments
from .config import ROOT, load_config, load_env, load_profile
from .jobs import add_jobs
from .llm import providers_from_env
from .models import Brief
from .notify import notify
from .posts import find_posts
from .render import to_html
from .resume import build_resume
from .schedule import install, remove
from .sources import HEADERS
from .store import Store


def make_brief(cfg: dict, profile: dict, providers: list, store: Store, out: Path, client: httpx.Client) -> Brief:
    brief = Brief(datetime.now(timezone.utc))
    seen = store.seen()
    brief.earlier_jobs = store.recent_jobs()
    brief.saved_posts = store.saved_posts()
    # Each part stands alone, so a problem in one never costs you the others.
    for name, part in (("news", add_news_and_comments), ("internships", add_jobs)):
        try:
            part(brief, cfg, profile, providers, seen, client, log=print)
        except Exception as exc:  # noqa: BLE001
            brief.notes.append(f"The {name} part stopped early ({type(exc).__name__}: {str(exc)[:120]})")
    if profile.get("email"):  # the example profile has no contact details, so it gets no resumes
        for job in brief.jobs:
            print(f"  Tailoring a resume for {job.company}...")
            try:
                if note := build_resume(job, profile, providers, client, out):
                    brief.notes.append(note)
            except Exception as exc:  # noqa: BLE001
                brief.notes.append(f"No resume for {job.company} ({type(exc).__name__}: {str(exc)[:120]})")
    return brief


def page_path(out: Path, now: datetime) -> Path:
    """One page per day. An extra run on the same day gets the time added, so nothing is overwritten."""
    page = out / f"Inroad-{now:%Y-%m-%d}.html"
    return page if not page.exists() else out / f"Inroad-{now:%Y-%m-%d-%H%M%S}.html"


def run_brief(args) -> int:
    load_env()
    providers = [] if args.no_llm else providers_from_env()
    if not providers and not args.no_llm:
        print("No API key found in .env, so there will be no summaries, comment drafts or job matching.")
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    store = Store(out / "seen.db")
    try:
        with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
            brief = make_brief(load_config(), load_profile(), providers, store, out, client)
        if not (brief.stories or brief.jobs):
            print("Nothing new to report.")
            for note in brief.notes:
                print(f"  - {note}")
            return 1 if brief.sources_ok == 0 else 0
        page = page_path(out, datetime.now())
        page.write_text(to_html(brief), encoding="utf-8")
        store.save(brief)  # only after the page is safely written
    finally:
        store.close()
    counts = f"{len(brief.stories)} news stories, {len(brief.comments)} posts to comment on, {len(brief.jobs)} internships to apply for"
    print(f"\n{counts}\n{page}")
    if getattr(args, "unattended", False):
        notify("Your daily brief is ready", [counts, brief.stories[0].headline if brief.stories else ""], page)
    elif args.open:
        webbrowser.open(page.as_uri())
    return 0


def run_posts() -> int:
    """A check of the LinkedIn post finder. Uses no AI. Saves the raw search results for troubleshooting."""
    load_env()
    cfg, notes, raw = load_config(), [], []
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    store = Store(out / "seen.db")
    job_companies = [j.company for j in store.recent_jobs()]
    store.close()

    def keep(response):
        response.read()
        raw.append(response.text)

    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True, event_hooks={"response": [keep]}) as client:
        found = find_posts(job_companies, cfg, set(), client, notes)
    (out / "posts-check.json").write_text(json.dumps(raw), encoding="utf-8")
    for p in found:
        count = "unknown" if p.comments is None else p.comments
        print(f"\n{p.author} | {p.tie} | {p.age_days} days ago | comments: {count}\n{p.url}\n  {p.text[:140]}...")
    for n in notes:
        print(f"\nNote: {n}")
    return 0 if found else 1


def run_popup() -> int:
    """Shows the pop-up for the newest page, to check that it works on this computer."""
    pages = sorted((ROOT / "output").glob("Inroad-*.html"), key=lambda p: p.stat().st_mtime)
    if not pages:
        print("There is no page yet.")
        return 1
    return 0 if notify("Your daily brief is ready", ["This is a test. The real one appears each morning."], pages[-1]) else 1


def run_unattended(args, attempts=4, wait=300, sleep=time.sleep) -> int:
    """The scheduled run: patient when the internet isn't up yet."""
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
    b = sub.add_parser("brief", help="build today's page")
    b.add_argument("--open", action="store_true", help="open it in the browser")
    b.add_argument("--no-llm", action="store_true", help="rank by rules only, no API key needed")
    b.add_argument("--unattended", action="store_true", help="used by the daily schedule")
    sub.add_parser("posts", help="list the LinkedIn posts it can find right now")
    sub.add_parser("popup", help="test the pop-up")
    st = sub.add_parser("start", help="switch the agent on: schedule it, then make the first brief")
    st.add_argument("--at", default="08:00", help="24-hour time, e.g. 08:00")
    s = sub.add_parser("schedule", help="run the brief every day (Windows)")
    s.add_argument("--at", default="08:00", help="24-hour time, e.g. 08:00")
    s.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    if args.cmd == "brief":
        return run_unattended(args) if args.unattended else run_brief(args)
    if args.cmd == "posts":
        return run_posts()
    if args.cmd == "popup":
        return run_popup()
    if os.name != "nt":
        print(f"On Mac or Linux, add a cron job that runs: cd {Path(ROOT)} && python -m inroad brief")
        return 1
    if args.cmd == "start":
        scheduled = install(args.at)
        first = run_brief(argparse.Namespace(no_llm=False, open=False, unattended=True))
        return scheduled or first
    return remove() if args.remove else install(args.at)


if __name__ == "__main__":
    sys.exit(main())
