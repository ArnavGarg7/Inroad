"""Everything here runs offline: a fake web serves the feeds, articles and AI replies."""
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest

from inroad.brief import build, unsupported_numbers
from inroad.config import reader_summary
from inroad.llm import LLMError, Provider, ask
from inroad.models import Item, Picks
from inroad.rank import balance, clean_url, merge, shortlist
from inroad.render import to_html
from inroad.sources import shorten
from inroad.schedule import task_xml
from inroad.store import Store

NOW = datetime.now(timezone.utc)
CFG = {"stories": 3, "window_hours": 48, "shortlist": 20, "per_source_cap": 9, "sources": [
    {"name": "Lab", "type": "rss", "weight": 3, "url": "https://lab.test/rss"},
    {"name": "HN", "type": "hackernews", "weight": 2, "ai_only": True, "url": "https://hn.test/api"},
    {"name": "Papers", "type": "hf_papers", "weight": 2, "url": "https://papers.test/api"},
    {"name": "GitHub", "type": "github", "weight": 1, "url": "https://gh.test/search"},
    {"name": "Broken", "type": "rss", "weight": 1, "url": "https://broken.test/rss"}]}
PROFILE = {"name": "Secret Name", "email": "secret@example.com", "phone": "12345", "headline": "Student builder",
           "interests": ["RAG"], "projects": [{"name": "Demo", "summary": "Cited search"}]}
P1, P2 = Provider("One", "https://one.test", "m1", "k"), Provider("Two", "https://two.test", "m2", "k")


def rss(*rows):
    items = "".join(f"<item><title>{t}</title><link>{u}</link><pubDate>{format_datetime(d)}</pubDate>"
                    f"<description>{s}</description></item>" for t, u, d, s in rows)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{items}</channel></rss>'


class Web:
    """Answers requests and records what was sent to the AI."""

    def __init__(self, picks=None, written=None, llm_status=200):
        self.picks, self.written, self.llm_status, self.prompts = picks, written, llm_status, []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        host = req.url.host
        if host == "lab.test":
            if req.url.path == "/rss":
                return httpx.Response(200, text=rss(
                    ("Lab releases Orbit 2 open model for agents", "https://lab.test/orbit", NOW - timedelta(hours=3), "Orbit 2 is out."),
                    ("Ancient history", "https://lab.test/old", NOW - timedelta(days=9), "Old.")))
            return httpx.Response(200, headers={"content-type": "text/html"}, text="<article>" + "".join(
                f"<p>Orbit 2 scores 71 percent on the agent benchmark, says paragraph {'x' * 60}.</p>" for _ in range(6)) + "</article>")
        if host == "hn.test":
            row = lambda i, t, u: {"objectID": i, "title": t, "url": u, "points": 400, "created_at": NOW.isoformat()}  # noqa: E731
            return httpx.Response(200, json={"hits": [
                row("1", "Lab releases Orbit 2 open model for agents", "https://news.test/orbit"),
                row("2", "A history of bridges", "https://news.test/bridges"),
                row("3", "Running an LLM on a watch", "https://news.test/watch")]})
        if host == "papers.test":
            return httpx.Response(200, json=[{"title": "Looped models", "publishedAt": NOW.isoformat(),
                                              "paper": {"id": "2612.1", "title": "Looped models", "summary": "Saves tokens.", "upvotes": 9}}])
        if host == "gh.test":
            return httpx.Response(200, json={"items": [{"full_name": "a/b", "name": "b", "created_at": NOW.isoformat(), "description": "Tool", "html_url": "https://github.com/a/b", "stargazers_count": 50}]})
        if host in ("one.test", "two.test"):
            body = json.loads(req.content)
            self.prompts.append(json.dumps(body))
            if self.llm_status != 200:
                return httpx.Response(self.llm_status)
            reply = self.picks if "You edit" in body["messages"][0]["content"] else self.written
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reply)}}]})
        return httpx.Response(404)


def run(web, providers, tmp_path):
    store = Store(tmp_path / "s.db")
    client = httpx.Client(transport=httpx.MockTransport(web))
    return build(CFG, PROFILE, providers, store, log=lambda *_: None, client=client), store


def test_works_without_a_key_and_survives_a_broken_source(tmp_path):
    brief, _ = run(Web(), [], tmp_path)
    titles = [s.title for s in brief.stories]
    assert titles[0].startswith("Lab releases Orbit 2") and brief.stories[0].also == ["HN"]
    assert "Ancient history" not in titles and "A history of bridges" not in titles
    assert brief.sources_ok == 4 and any("Broken" in n for n in brief.notes)


def test_ai_brief_ignores_invented_ids_and_uses_the_article(tmp_path):
    web = Web({"picks": [{"id": 0}, {"id": 99}, {"id": 0}]},
              {"stories": [{"id": 0, "what": "Orbit 2 scores 71 percent on an agent benchmark.", "why": "It is open.", "angle": "How was it tested?"}]})
    brief, _ = run(web, [P1], tmp_path)
    assert len({x.url for x in brief.stories}) == len(brief.stories) == 3
    s = brief.stories[0]
    assert s.ai and s.read_full and s.angle == "How was it tested?" and brief.model == "One m1"


def test_a_summary_with_an_invented_number_is_replaced(tmp_path):
    web = Web({"picks": [{"id": 0}]}, {"stories": [{"id": 0, "what": "Orbit 2 scores 93 percent on an agent benchmark."}]})
    brief, _ = run(web, [P1], tmp_path)
    assert brief.stories[0].what == "Orbit 2 is out." and not brief.stories[0].ai
    assert any("93" in n for n in brief.notes)


def test_contact_details_never_reach_the_ai(tmp_path):
    web = Web({"picks": [{"id": 0}]}, {"stories": []})
    run(web, [P1], tmp_path)
    assert web.prompts and not any(x in p for p in web.prompts for x in ("Secret Name", "secret@example.com", "12345"))
    assert "Demo" in reader_summary(PROFILE)


def test_ai_failure_still_gives_a_brief(tmp_path):
    brief, _ = run(Web(llm_status=401), [P1, P2], tmp_path)
    assert len(brief.stories) == 3 and any("unavailable" in n for n in brief.notes)


def test_reported_stories_do_not_come_back(tmp_path):
    first, store = run(Web(), [], tmp_path)
    store.mark(first.stories)
    second, _ = run(Web(), [], tmp_path)
    assert not {s.url for s in first.stories} & {s.url for s in second.stories}


def test_backup_provider_and_retry():
    calls, waits = [], []

    def web(req):
        calls.append(req.url.host)
        if req.url.host == "one.test":
            return httpx.Response(429, headers={"retry-after": "7"})
        return httpx.Response(200, json={"choices": [{"message": {"content": '```json\n{"picks":[{"id":1}]}\n```'}}]})

    client = httpx.Client(transport=httpx.MockTransport(web))
    out, used = ask([P1, P2], "s", "u", Picks, client, sleep=waits.append)
    assert used is P2 and out.picks[0].id == 1 and waits == [7, 7] and calls == ["one.test"] * 3 + ["two.test"]
    with pytest.raises(LLMError):
        ask([P1], "s", "u", Picks, client, sleep=lambda _: None)


def item(title, url="https://a.test/1", source="A", hours=1, **kw):
    return Item(title, url, source, NOW - timedelta(hours=hours), **kw)


def test_duplicates_merge_but_different_versions_do_not():
    assert clean_url("http://www.A.test/x/?utm_source=z&id=3") == "https://a.test/x?id=3"
    assert len(merge([item("OpenAI launches GPT 6 model today", "https://a.test/6"),
                      item("OpenAI launches GPT 7 model today", "https://b.test/7", "B")])) == 2


def test_one_source_cannot_fill_the_shortlist():
    many = [item(f"Distinct headline number{n} about topic{n} thing{n}", f"https://a.test/{n}") for n in range(30)]
    assert len(shortlist(many, CFG, set(), NOW)) == 9


def test_number_check():
    assert unsupported_numbers("raised $1,200 in 2026", "It raised 1200 dollars") == {"2026"}
    assert not unsupported_numbers("GPT-6.3 is out.", "GPT-6.3 arrives")


def test_page_escapes_web_text(tmp_path):
    brief, _ = run(Web(), [], tmp_path)
    brief.stories[0].title = "<script>alert(1)</script>"
    assert "<script>" not in to_html(brief)


def test_schedule_file_is_valid_and_rejects_bad_times():
    xml = task_xml("08:00", Path("C:/A & B/pythonw.exe"), Path("C:/Code/Inroad"))
    ET.fromstring(xml.split("?>", 1)[1])
    with pytest.raises(SystemExit):
        task_xml("25:00", Path("p"), Path("f"))


def test_unattended_run_waits_for_the_internet_and_runs_once_a_day(tmp_path, monkeypatch):
    import inroad.__main__ as cli
    codes, waits = [1, 1, 0], []
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "run_brief", lambda args: codes.pop(0))
    assert cli.run_unattended(None, sleep=waits.append) == 0 and waits == [300, 300]
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / f"brief-{datetime.now():%Y-%m-%d}.html").touch()
    assert cli.run_unattended(None) == 0  # run_brief would fail: no codes left


def test_final_brief_limits_each_source_and_tops_up():
    cfg = {"stories": 3, "sources": [{"name": "GitHub", "max_stories": 1}]}
    a, b, c, d = (item(f"t{n}", f"https://a.test/{n}", src) for n, src in enumerate(["GitHub", "GitHub", "News", "News"]))
    assert balance([a, b, c, a, d], cfg) == [a, c, d]


def test_long_summaries_end_cleanly():
    assert shorten("One sentence here. Another that is cut off", 30) == "One sentence here."
    assert shorten("word " * 20, 22) == "word word word word..."
