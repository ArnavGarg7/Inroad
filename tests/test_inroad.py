"""Everything here runs offline: a fake web serves the feeds, articles, postings and AI replies."""
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest

from inroad import jobs, resume
from inroad.__main__ import make_brief
from inroad.brief import BANNED, match, unsupported_numbers
from inroad.config import load_config, reader_summary
from inroad.llm import LLMError, Provider, ask
from inroad.models import Item, Job, Picks
from inroad.notify import notify
from inroad.posts import author_of, choose_companies, company_tie, discussion, main_post, posted_at, split_comments, to_posts
from inroad.rank import balance, clean_url, merge, shortlist
from inroad.render import to_html
from inroad.schedule import task_xml
from inroad.sources import shorten
from inroad.store import Store

NOW = datetime.now(timezone.utc)
SEASON = f"Summer {NOW.year + 1}" if NOW.month > 8 else f"Fall {NOW.year}"
CFG = {"companies": ["Lab & Co"], "company_searches": 1, "post_max_age_days": 21, "min_comments": 3, "job_company_searches": 2, "posts_to_read": 5, "stories": 3, "cse_stories": 2, "cse_shortlist": 9, "comments": 2, "jobs": 2, "jobs_to_read": 5, "min_fit": 55, "window_hours": 48, "shortlist": 20, "per_source_cap": 9,
       "sources": [
           {"name": "Lab", "type": "rss", "weight": 3, "url": "https://lab.test/rss"},
           {"name": "HN", "type": "hackernews", "weight": 2, "ai_only": True, "url": "https://hn.test/api"},
           {"name": "Papers", "type": "hf_papers", "weight": 2, "url": "https://papers.test/api"},
           {"name": "GitHub", "type": "github", "weight": 1, "url": "https://gh.test/search"},
           {"name": "Broken", "type": "rss", "weight": 1, "url": "https://broken.test/rss"},
           {"name": "Dev", "type": "rss", "weight": 1, "topic": "cse", "url": "https://dev.test/rss"}],
       "job_sources": [{"name": "List", "type": "github_table", "url": "https://list.test/jobs.md"},
                       {"name": "Gone", "type": "ashby", "board": "gone"}]}
PROFILE = {
    "name": "Secret Name", "email": "secret@example.com", "phone": "555-12345", "linkedin": "https://linkedin.com/in/secret", "github": "https://github.com/secret",
    "headline": "Student builder", "interests": ["RAG"], "targets": [{"kind": "internship", "when": "now", "mode": ["remote"], "where": ["India"]}],
    "education": [{"school": "Test University", "place": "India", "degree": "B.Tech", "cgpa": 9, "expected": "May 2028"}],
    "skills": {"languages": ["Python"], "ai": ["RAG"]},
    "experience": [{"company": "Acme", "role": "Intern", "dates": "2026", "mode": "Remote", "facts": ["Built REST APIs in Python"]}],
    "open_source": [{"project": "Kept", "status": "merged", "fact": "Fixed a bug"}, {"project": "Hidden", "status": "closed_not_merged", "fact": "Nope"}],
    "achievements": ["Finalist", {"fact": "DSA in Java", "solved": None, "goal": 200}],
    "projects": [{"name": "Demo", "summary": "Cited search", "stack": ["FastAPI"], "links": {"code": "https://github.com/secret/demo"},
                  "facts": ["Answers questions with cited sources", "Stores vectors in pgvector"]}]}
P1, P2 = Provider("One", "https://one.test", "m1", "k"), Provider("Two", "https://two.test", "m2", "k")
def post_url(slug, days):
    ms = int((NOW - timedelta(days=days)).timestamp() * 1000)
    return f"https://in.linkedin.com/posts/{slug}-activity-{ms << 22}-AbCd?trk=public"


PAGE_END = " 87 12 Comments To view or add a comment, sign in ## More Relevant Posts - Other things 1 Comment"
POST_TEXT = ("Orbit 2 is live. Our open model for agents now scores 71 percent on the agent benchmark, and we publish every failed run "
             "so builders can see where the tools around the model break.")
DRAFT = "The scoring shows 71 percent on the agent benchmark. How much of that comes from the tools around the model?"
REPLIES = {
    "You edit": {"news": [0, 99, 0]},
    "You explain": {"stories": [{"id": 0, "headline": "Lab releases a free model for agents", "what": "Orbit 2 scores 71 percent on an agent benchmark.", "why": "It is open."}]},
    "You help": {"comments": [{"id": 0, "topic": "Orbit 2 open model for agents", "about": "Lab released an open model for agents.", "drafts": [DRAFT, "Great post! Congrats"], "be_ready": "Know what a benchmark is."}]},
    "You check": {"jobs": [{"id": 0, "fit": 80, "eligible": "yes", "why": "Demo matches."}, {"id": 1, "fit": 90, "eligible": "no", "why": "Needs local work rights."}]},
    "You tailor": {"style": "modern", "projects": ["Demo", "Invented"], "skill_groups": ["ai"], "bullets": [
        {"id": "p0.0", "text": "Built cited question answering using Kubernetes"}, {"id": "p0.1", "text": "Stored vectors in pgvector for search"}]}}


def rss(*rows):
    items = "".join(f"<item><title>{t}</title><link>{u}</link><pubDate>{format_datetime(d)}</pubDate><description>{s}</description></item>" for t, u, d, s in rows)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{items}</channel></rss>'


def table(*rows):
    return "\n".join(f'| <a href="https://x.test"><strong>{c}</strong></a> | {t} | {p} | <a href="{u}"><img src="i.png"></a> | {a}d |' for c, t, p, u, a in rows)


class Web:
    """Answers requests and records what was sent to the AI."""

    search_status = 200

    def __init__(self, llm_status=200, **changes):
        self.replies, self.llm_status, self.prompts = {**REPLIES, **changes}, llm_status, []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        host = req.url.host
        if host == "lab.test" and req.url.path == "/rss":
            return httpx.Response(200, text=rss(
                ("Lab releases Orbit 2 open model for agents", "https://lab.test/orbit", NOW - timedelta(hours=3), "Orbit 2 is out."),
                ("Ancient history", "https://lab.test/old", NOW - timedelta(days=9), "Old.")))
        if host == "lab.test":
            return httpx.Response(200, headers={"content-type": "text/html"}, text="<article>" + "".join(
                f"<p>Orbit 2 scores 71 percent on the agent benchmark, says paragraph {'x' * 60}.</p>" for _ in range(6)) + "</article>")
        if host == "api.tavily.com":
            return httpx.Response(self.search_status, json={"results": [
                {"url": post_url("labco_orbit-2-is-live", 4), "title": "Lab & Co’s Post", "content": POST_TEXT, "raw_content": POST_TEXT + PAGE_END},
                {"url": post_url("labco_a-very-different-story", 2), "title": "Lab & Co’s Post", "content": f"# Lab & Co’s Post ## More Relevant Posts - {POST_TEXT}"},
                {"url": post_url("labco_old-news", 90), "title": "Lab & Co’s Post", "content": POST_TEXT},
                {"url": post_url("someone_unrelated", 1), "title": "Someone on LinkedIn: food", "content": "My favourite recipes for winter. " * 6},
                {"url": "https://www.linkedin.com/in/someone", "title": "A profile", "content": POST_TEXT}]})
        if host == "dev.test":
            return httpx.Response(200, text=rss(
                ("PostgreSQL gets faster joins", "https://dev.test/pg", NOW - timedelta(hours=2), "Joins are faster."),
                ("New LLM coding tool", "https://dev.test/llm", NOW - timedelta(hours=30), "A tool."),
                ("Buy our router", "https://dev.test/ad", NOW, "Sponsored by RouterCo.")))
        if host == "hn.test":
            row = lambda i, t, u: {"objectID": i, "title": t, "url": u, "points": 400, "created_at": NOW.isoformat()}  # noqa: E731
            return httpx.Response(200, json={"hits": [
                row("1", "Lab releases Orbit 2 open model for agents", "https://news.test/orbit"),
                row("2", "A history of bridges", "https://news.test/bridges"), row("3", "Running an LLM on a watch", "https://news.test/watch")]})
        if host == "papers.test":
            return httpx.Response(200, json=[{"title": "Looped models", "publishedAt": NOW.isoformat(),
                                              "paper": {"id": "2612.1", "title": "Looped models", "summary": "Saves tokens.", "upvotes": 9}}])
        if host == "gh.test":
            return httpx.Response(200, json={"items": [{"full_name": "a/b", "name": "b", "created_at": NOW.isoformat(), "description": "Tool",
                                                        "html_url": "https://github.com/a/b", "stargazers_count": 50}]})
        if host == "list.test":
            return httpx.Response(200, text=table(
                ("GoodCo", "Machine Learning Engineer Intern", "Bengaluru, India", "https://good.test/1", 2),
                ("AwayCo", "AI Engineer Intern", "Paris, France", "https://away.test/1", 3),
                ("OldCo", "AI Intern", "Pune, India", "https://closed.test/1", 5),
                ("PhdCo", "Research PhD Intern - AI", "Pune, India", "https://phd.test/1", 1)))
        if host in ("good.test", "away.test"):
            ld = json.dumps({"@type": "JobPosting", "description": "<p>Build RAG systems in Python.</p>"})
            return httpx.Response(200, text=f'<script type="application/ld+json">{ld}</script>')
        if host in ("one.test", "two.test"):
            body = json.loads(req.content)
            self.prompts.append(json.dumps(body))
            if self.llm_status != 200:
                return httpx.Response(self.llm_status)
            reply = next(v for k, v in self.replies.items() if body["messages"][0]["content"].startswith(k))
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reply)}}]})
        return httpx.Response(404)


@pytest.fixture
def run(tmp_path, monkeypatch):
    def fake_pdf(html, target, browser):
        target.write_text(html, encoding="utf-8")
        return 1
    monkeypatch.setattr(resume, "find_browser", lambda: "browser")
    monkeypatch.setattr(resume, "print_pdf", fake_pdf)
    store = Store(tmp_path / "s.db")

    def go(web, providers=(P1,)):
        client = httpx.Client(transport=httpx.MockTransport(web))
        return make_brief(CFG, PROFILE, list(providers), store, tmp_path, client), store
    return go


def test_all_three_sections(run, tmp_path):
    brief, _ = run(Web())
    assert brief.stories[0].headline == "Lab releases a free model for agents" and brief.stories[0].read_full and brief.stories[0].also == ["HN"]
    ai = [s for s in brief.stories if s.topic == "ai"]
    assert len(ai) == 3, "topped up after the AI repeated itself and invented an id"
    assert [s.headline for s in brief.stories if s.topic == "cse"] == ["PostgreSQL gets faster joins"], "AI stories and adverts are kept out"
    assert brief.comments[0].drafts == [DRAFT], "the generic draft is dropped"
    c = brief.comments[0]
    assert c.author == "Lab & Co" and c.age_days == 4 and re.fullmatch(r"https://www\.linkedin\.com/posts/labco_orbit-2-is-live-activity-\d{19}-AbCd", c.post_url)
    assert [j.company for j in brief.jobs] == ["GoodCo"], "closed, PhD-only and ineligible roles are left out"
    html = to_html(brief)
    assert all(f'id="s-{s}"' in html for s in ("news", "comment", "apply")) and brief.jobs[0].resume_pdf in html
    assert html.index("<h3>AI</h3>") < html.index("Orbit 2") < html.index("<h3>Computer science and engineering</h3>") < html.index("PostgreSQL")
    assert any("Broken" in n for n in brief.notes) and any("Gone" in n for n in brief.notes)


def test_resume_only_contains_the_truth(run, tmp_path):
    brief, _ = run(Web())
    for path in (brief.jobs[0].resume_pdf, brief.jobs[0].resume_tex):
        text = (tmp_path / path).read_text(encoding="utf-8")
        assert "Kubernetes" not in text and "Answers questions with cited sources" in text and "for search" in text
        assert "Invented" not in text and "Hidden" not in text and "Kept" in text
        assert "DSA" not in text and "200" not in text, "a goal is never printed as an achievement"
    assert any("beyond your facts" in n for n in brief.notes)


def test_solved_count_appears_once_it_is_real():
    plan, _ = resume.tailor(Job("A", "B", "C", "u", "s"), PROFILE, [], None)
    count = lambda n: resume.content(plan, {**PROFILE, "achievements": [{"fact": "DSA", "solved": n, "goal": 200}]}, 2)["achievements"]  # noqa: E731
    assert count(None) == count(0) == [] and count(45) == ["DSA: 45 solved, working towards 200+"] and count(210) == ["DSA: 210 solved"]


@pytest.mark.parametrize("text,ok", [
    ("Stored vectors in pgvector behind FastAPI", True), ("Stored vectors in Pinecone for search", False),
    ("Built a scalable vector store in pgvector", False), ("Cut search time by 40 percent with pgvector", False)])
def test_honesty_check(text, ok):
    assert resume.honest(text, "Stores vectors in pgvector", "Demo FastAPI Stores vectors in pgvector") is ok


def test_works_without_a_key(run):
    brief, _ = run(Web(), [])
    titles = [s.headline for s in brief.stories]
    assert titles[0].startswith("Lab releases Orbit 2") and "Ancient history" not in titles and "A history of bridges" not in titles
    assert not brief.comments and brief.jobs and "no AI key" in brief.jobs[0].why


def test_ai_failure_still_gives_news(run):
    brief, _ = run(Web(llm_status=401), [P1, P2])
    assert len(brief.stories) == 4 and not brief.jobs and any("unavailable" in n for n in brief.notes)


def test_an_invented_number_is_caught(run):
    bad = {"stories": [{"id": 0, "headline": "Lab releases Orbit 2", "what": "Orbit 2 scores 93 percent on an agent benchmark."}]}
    brief, _ = run(Web(**{"You explain": bad}))
    assert brief.stories[0].what == "Orbit 2 is out." and any("93" in n for n in brief.notes)


def test_contact_details_never_reach_the_ai(run):
    web = Web()
    run(web)
    assert len(web.prompts) == 5 and not any(x in p for p in web.prompts for x in ("Secret Name", "secret@example.com", "555-12345"))
    assert "Demo" in reader_summary(PROFILE)


def test_nothing_repeats_but_recent_jobs_stay_on_the_page(run):
    first, store = run(Web())
    store.save(first)
    second, _ = run(Web())
    assert not {s.url for s in first.stories} & {s.url for s in second.stories}
    assert not second.jobs and [j.company for j in second.earlier_jobs] == ["GoodCo"] and second.earlier_jobs[0].resume_pdf


@pytest.mark.parametrize("text", ["Great post, team", "I tried it and loved it", "I've been using this", "Are you hiring?", "Nice #AI", "Congratulations"])
def test_generic_or_false_comments_are_banned(text):
    assert BANNED.search(text)


def test_drafts_are_matched_to_the_post_they_describe():
    sources = ["Terraform now connects to IBM Concert to show infrastructure risk", "Aurora database cluster groups share one router across clusters"]
    assert match("The shared router for Aurora clusters could add latency", sources) == 1
    assert match("A recipe for lemon cake", sources) is None


def test_text_from_other_posts_on_the_page_is_never_used():
    url = "https://www.linkedin.com/posts/jane_everyone-knows-nvidia-amd-and-tsmc-almost-activity-7538996433643945984-yQr5"
    other = "Google, Meta and Amazon are building chips. ASML controlled 94% of the market. Everyone uses NVIDIA, AMD and TSMC."
    mine = "Everyone knows NVIDIA, AMD and TSMC. Almost nobody knows the private companies they're quietly betting on."
    assert main_post(f"# Jane Doe’s Post ## More Relevant Posts {other}", url) == ""
    assert main_post(other, url) == "", "a fragment with no heading is caught by the address"
    page = f"# Jane Doe’s Post\n\nJane Doe\n\nBuilder | 900 followers\n\n{mine}\n\n## More Relevant Posts\n\n{other}"
    long = mine + " They build links and packaging for other companies' chips, and most people have never heard of them."
    assert main_post(page.replace(mine, long), url) == long
    assert main_post("Our cluster groups news. " * 8 + "everyone knows nvidia amd and tsmc almost", url).startswith("Our cluster"), "good text is not cut"


def test_only_posts_with_a_company_tie_and_a_discussion():
    text = "Orbit is live. Our open model for agents scores well, and we built every part of the tooling around it in the open for builders to learn from."
    def kept(author, header="", comments="87 12 Comments", body=text, company="Acme AI"):
        page = f"# {author}’s Post\n\n{author}\n\n{header}\n\n5d\n\n{body}\n\n{comments}\n\nTo view or add a comment, sign in\n\n## More Relevant Posts 99 Comments"
        why = Counter()
        return to_posts([{"url": post_url("x_orbit-is-live", 5), "title": "t", "content": "", "raw_content": page}], company, CFG, why), why
    [own], _ = kept("Acme AI")
    assert own.tie == "Acme AI's own page" and own.comments == 12
    [staff], _ = kept("Jane Doe", "Engineer at Acme AI | 900 followers")
    assert staff.tie == "Works at Acme AI" and staff.text.startswith("Orbit is live")
    assert kept("Jane Doe", "Chip enthusiast")[1] == {"author has no tie to the company": 1}
    assert kept("Acme AI", comments="4 0 Comments")[1] == {"no sign of enough comments": 1}
    assert kept("Jane Doe", "Engineer at Acme AI", comments="")[1] == {"no sign of enough comments": 1}
    assert kept("Acme AI", body=text + " We are hiring!")[1] == {"hiring post": 1}


@pytest.mark.parametrize("company,author,own", [
    ("Amazon Web Services", "Amazon Pioneer", False), ("Amazon Web Services", "Amazon Web Services", True), ("Amazon Web Services", "AWS Developers", True),
    ("Cloudflare", "Cloudflare for Public Sector", True), ("Razorpay", "Razorpay AI Labs", True), ("KLA", "KLA", True),
    ("GitHub", "GitHub Trending Daily", False), ("JLL", "JLL Income Property Trust", False)])
def test_lookalike_pages_are_not_the_company(company, author, own):
    assert bool(company_tie(company, author, "", "")) is own


def test_readers_comments_are_not_mistaken_for_the_post():
    post = "Our module is certified for two new algorithms, so customers can sign software safely today. " * 2 + "Read more: https://x.co/abc"
    text, seen, more = split_comments(post + " Can it support older verifiers too? TWK3d Very useful. 陳世忠3d Nice. See more comments")
    assert text == post and seen == 2 and more
    assert split_comments("We trained it for 3d vision in 5 days.") == ("We trained it for 3d vision in 5 days.", 0, False)
    assert discussion("", 2, True)[1] == "several comments" and discussion("40 1,204 Comments", 0, False)[0] == 1204


def test_companies_from_your_applications_are_searched_first():
    assert choose_companies(["PayPal", "PayPal", "KLA", "X"], ["Lab & Co"], CFG) == ["PayPal", "KLA", "Lab & Co"]


def test_post_dates_and_authors():
    assert posted_at("https://www.linkedin.com/posts/langchain_excited-activity-7515747815353159681-ugpy").date() == date(2026, 10, 13)
    assert author_of("https://www.linkedin.com/posts/jane-doe-35139418_x-activity-7515747815353159681-a", "Some headline") == "Jane Doe"
    assert author_of("u", "Cloudflare on LinkedIn: Introducing lists") == "Cloudflare"


def test_search_limit_is_explained_and_costs_nothing_else(run):
    web = Web()
    web.search_status = 429
    brief, _ = run(web)
    assert not brief.comments and brief.stories and brief.jobs and "app.tavily.com" in to_html(brief).split('id="s-comment"')[1].split("</section>")[0]


def test_job_filters():
    today = date(2026, 12, 25)
    s = lambda title, place="Pune, India", age=2, terms="": jobs.score(Job("C", title, place, "u", "s", age, terms), today)  # noqa: E731
    assert s("AI Engineer Intern") > s("AI Engineer Intern", "Berlin, Germany") > s("AI Engineer Intern", "NYC") > s("Software Intern", "Austin, TX") > 0
    for skip in ("AI Engineer", "PhD Intern - AI", "Software Engineer Intern - Master's Degree", "AI Intern - Fall 2026", "AI Intern - Summer 2028", "AI Video Editor Intern", "International AI Lead"):
        assert s(skip) == 0, skip
    assert s("AI Intern - Summer 2027") and s("AI Intern", terms="Summer 2026, Summer 2027") and not s("AI Intern", age=90)


def test_workday_and_greenhouse_postings_are_read():
    def web(req):
        if req.url.path == "/wday/cxs/acme/jobs/job/Pune/AI-Intern_1":
            return httpx.Response(200, json={"jobPostingInfo": {"jobDescription": "<p>Hello <b>there</b></p>"}})
        if req.url.path == "/v1/boards/acme/jobs/7":
            return httpx.Response(200, json={"content": "&lt;p&gt;Greenhouse text&lt;/p&gt;"})
        return httpx.Response(410)
    client = httpx.Client(transport=httpx.MockTransport(web))
    a, b, c = (Job("A", "t", "", u, "s") for u in ("https://acme.wd1.myworkdayjobs.com/en-US/jobs/job/Pune/AI-Intern_1", "https://job-boards.greenhouse.io/acme/jobs/7", "https://x.test/gone"))
    assert jobs.read_posting(a, client) and "there" in a.description
    assert jobs.read_posting(b, client) and b.description == "Greenhouse text"
    assert not jobs.read_posting(c, client)


def test_backup_takes_over_at_once_and_stays_first():
    calls, waits = [], []

    def web(req):
        calls.append(req.url.host)
        if req.url.host == "one.test":
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"message": {"content": '```json\n{"news":[1]}\n```'}}]})
    client, both = httpx.Client(transport=httpx.MockTransport(web)), [P1, P2]
    for _ in range(3):
        out, used = ask(both, "s", "u", Picks, client, sleep=waits.append)
        assert used is P2 and out.news == [1]
    assert calls == ["one.test"] + ["two.test"] * 3 and waits == []


def test_a_busy_service_is_retried_when_it_is_the_only_one():
    waits = []
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(429, headers={"retry-after": "7"})))
    with pytest.raises(LLMError):
        ask([P1], "s", "u", Picks, client, sleep=waits.append)
    assert waits == [7, 7]


def test_spare_posts_are_used_when_the_search_is_blocked(run):
    first, store = run(Web(**{"You help": {"comments": []}}))
    assert not first.comments and first.found_posts
    store.save(first)
    blocked = Web()
    blocked.search_status = 432
    second, _ = run(blocked)
    assert second.comments[0].author == "Lab & Co"
    store.save(second)
    assert not store.saved_posts(), "a post is never suggested twice"


def test_models_without_a_thinking_setting_still_work():
    def web(req):
        if "reasoning_effort" in json.loads(req.content):
            return httpx.Response(400)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"news":[2]}'}}]})
    assert ask([P1], "s", "u", Picks, httpx.Client(transport=httpx.MockTransport(web)))[0].news == [2]


def item(title, url="https://a.test/1", source="A", hours=1, **kw):
    return Item(title, url, source, NOW - timedelta(hours=hours), **kw)


def test_duplicates_merge_but_different_versions_do_not():
    assert clean_url("http://www.A.test/x/?utm_source=z&id=3") == "https://a.test/x?id=3"
    assert len(merge([item("OpenAI launches GPT 6 model today", "https://a.test/6"), item("OpenAI launches GPT 7 model today", "https://b.test/7", "B")])) == 2


def test_no_source_can_take_over():
    many = [item(f"Distinct headline number{n} about topic{n} thing{n}", f"https://a.test/{n}") for n in range(30)]
    assert len(shortlist(many, CFG, set(), NOW)) == 9
    cfg = {"sources": [{"name": "GitHub", "max_stories": 1}]}
    a, b, c, d = (item(f"t{n}", f"https://a.test/{n}", src) for n, src in enumerate(["GitHub", "GitHub", "News", "News"]))
    assert balance([a, b, c, a, d], cfg, 3) == [a, c, d]


def test_small_helpers():
    assert unsupported_numbers("raised $1,200 in 2026", "It raised 1200 dollars") == {"2026"}
    assert shorten("One sentence here. Another that is cut off", 30) == "One sentence here."


def test_page_escapes_web_text(run):
    brief, _ = run(Web())
    assert brief.comments[0].post_url in to_html(brief) and "Look for: “Orbit 2 is live." in to_html(brief)
    brief.stories[0].headline = brief.jobs[0].title = brief.comments[0].topic = "<img src=x onerror=alert(1)>"
    assert "<img" not in to_html(brief)


def test_popup_falls_back_to_opening_the_page(tmp_path, monkeypatch):
    import inroad.notify as n
    opened = []
    monkeypatch.setattr(n.webbrowser, "open", opened.append)
    monkeypatch.setattr(n, "POPUP", tmp_path / "missing.py")
    assert notify("Ready", ["x"], tmp_path / "page.html") is False and opened == [(tmp_path / "page.html").as_uri()]
    ok = tmp_path / "ok.py"
    ok.write_text("import json, sys; assert json.loads(sys.argv[1])['lines'][0].count(chr(34)) == 2")
    monkeypatch.setattr(n, "POPUP", ok)
    assert notify("Ready", ['He said "hi" & left'], tmp_path / "page.html") is True and len(opened) == 1


def test_schedule_file_is_valid():
    task = task_xml("08:00", Path("C:/A & B/pythonw.exe"), Path("C:/Code/Inroad"))
    ET.fromstring(task.split("?>", 1)[1])
    with pytest.raises(SystemExit):
        task_xml("25:00", Path("p"), Path("f"))


def test_unattended_run_waits_for_the_internet(monkeypatch):
    import inroad.__main__ as cli
    codes, waits = [1, 1, 0], []
    monkeypatch.setattr(cli, "run_brief", lambda args: codes.pop(0))
    assert cli.run_unattended(None, sleep=waits.append) == 0 and waits == [300, 300]


def test_pages_are_named_by_date_and_never_overwritten(tmp_path):
    from inroad.__main__ import page_path
    first = page_path(tmp_path, datetime(2026, 12, 26, 0, 6))
    assert first.name == "Inroad-2026-12-26.html"
    first.touch()
    assert page_path(tmp_path, datetime(2026, 12, 26, 8, 5)).name == "Inroad-2026-12-26-080500.html"


def test_shipped_config_names_real_readers():
    from inroad.sources import READERS
    cfg = load_config()
    assert all(s["type"] in READERS for s in cfg["sources"]) and all(s["type"] in jobs.READERS for s in cfg["job_sources"])
    assert re.fullmatch(r"\d+", str(cfg["stories"]))


@pytest.mark.skipif(not resume.find_browser(), reason="needs Edge or Chrome")
def test_real_pdf_is_one_page(tmp_path):
    job = Job("Real Co", "AI Intern", "Pune", "https://x.test", "s")
    resume.build_resume(job, PROFILE, [], None, tmp_path)
    assert (tmp_path / job.resume_pdf).read_bytes().startswith(b"%PDF")
