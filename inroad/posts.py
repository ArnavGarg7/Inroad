"""Finds exact LinkedIn posts to comment on, without touching LinkedIn.

It asks a web search service (Tavily) for public posts that search engines already know about. Each
post's address contains an id that says when it was written, so old posts can be skipped.

A LinkedIn page also lists other people's posts under the main one. The address contains the first words
of the main post, so text that doesn't contain those words is about something else and is thrown away.
"""
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from urllib.parse import unquote, urlsplit

from .rank import clean_url, words

POST_ID = re.compile(r"(?:activity|ugcPost|share)[-:](\d{19})")
COMMENTER = re.compile(r"\S*[^\W\d_]\d{1,2}(?:h|d|w|mo)\b(?=\s)")
LINK = re.compile(r"https?://\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|ai|io|org|net|dev|co|in)\b(?:/\S*)?")
RAW: list[dict] = []  # this run's search results, saved for troubleshooting
LEGAL = {"inc", "pvt", "ltd", "private", "limited", "corporation", "corp", "llc", "gmbh"}
ALIASES = {"amazon web services": "aws", "hugging face": "huggingface"}
# What a company's own secondary pages add to its name, as in "Cloudflare for Public Sector" or "Razorpay AI Labs"
PAGE_WORDS = {"ai", "labs", "lab", "engineering", "developers", "developer", "research", "careers", "life", "india", "technology", "technologies",
              "tech", "enterprise", "security", "cloud", "public", "sector", "instruments", "official", "europe", "asia", "uk", "us", "emea"}
HIRING = re.compile(r"\b(?:is|are|we're) hiring\b|\bhiring for\b|\bapply (?:now|here)\b|\bjob ?(?:alert|updates?|opening)|\bwe have .{0,30}\bopenings?\b", re.I)
INSIDER = re.compile(r"\b(?:we|our team|my team|our)\b[^.!?]{0,60}\b(?:launch|ship|built|build|releas|announc|introduc|open.?sourc|design)\w*", re.I)


# Where the main post ends and the rest of the page begins, in the languages LinkedIn pages turn up in
REST_OF_PAGE = re.compile(
    r"(?:more relevant posts|más publicaciones|mais publicações|plus de (?:posts|publications)|weitere relevante|meer relevante|altri post|explore content|explore topics)"
    r"|to view or add a comment|para ver o a[ñg]\w+ un comentario|report this post", re.I)
PAGE_PARTS = re.compile(r"^\s*#+\s.*?(?:['’]s? Post|Publicaci[óo]n de .*|Feed post|en el feed|no feed|gönderisi)\s*$", re.I | re.M)


class SearchLimit(Exception):
    pass


@dataclass
class Post:
    url: str
    author: str
    text: str
    age_days: int
    company: str = ""
    checked: bool = False   # the text is known to belong to this address
    tie: str = ""       # how the author is connected to the company
    comments: int = 0    # known when the search service last saw the page
    talk: str = ""       # the same, in words


def posted_at(url: str) -> datetime | None:
    """LinkedIn ids start with the time of writing in milliseconds."""
    m = POST_ID.search(unquote(url))
    return datetime.fromtimestamp((int(m[1]) >> 22) / 1000, timezone.utc) if m else None


def tidy(url: str) -> str:
    return "https://www.linkedin.com" + urlsplit(url).path.rstrip("/")


def slug_words(url: str) -> list[str]:
    m = re.search(r"/posts/[^_/]+_(.+?)-(?:activity|ugcPost|share)-\d", unquote(url))
    return [w for w in m[1].lower().split("-") if len(w) > 1] if m else []


def main_post(page: str, url: str) -> str:
    """The text of the post this address points to, or "" if the page text is really about other posts."""
    text = PAGE_PARTS.sub(" ", REST_OF_PAGE.split(page, maxsplit=1)[0])
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links keep their words only
    text = " ".join(text.replace("#", " ").split())
    slug, squeezed = slug_words(url), re.sub(r"[^\w]", "", text.lower())
    if not slug or sum(w in squeezed for w in slug) < 0.8 * len(slug):
        return ""
    # Skip the name, job title, followers and age ("5d") that a full page puts before the post.
    header = re.match(r".{0,400}?\b(?:[\d,.]+[KM]?\+? followers|\d{1,2}(?:h|d|w|mo))\b(?:\s*\d{1,2}(?:h|d|w|mo)\b)?(?:\s*[•·]?\s*Edited)?\s*", text)
    if header and len(text) - header.end() >= 120:
        text = text[header.end():]
    return text


def author_of(url: str, title: str) -> str:
    for pattern in (r"^(.{2,60}?)['’]s? Post\b", r"^(.{2,60}?) (?:on|posted on) LinkedIn\b", r"\| (.{2,60}?) posted on"):
        if m := re.search(pattern, title):
            return m[1].strip()
    m = re.search(r"/posts/([\w-]+?)_", url)
    return re.sub(r"-[0-9a-z]*\d[0-9a-z]*$", "", m[1]).replace("-", " ").title() if m else "LinkedIn member"


def search(query: str, client, **extra) -> list[dict]:
    key = os.getenv("TAVILY_API_KEY")
    headers = {"Authorization": f"Bearer {key}"} if key else {"X-Tavily-Access-Mode": "keyless"}
    r = client.post("https://api.tavily.com/search", headers=headers, timeout=40,
                    json={"query": query, "include_domains": ["linkedin.com"], "max_results": 15, "include_raw_content": "markdown", **extra})
    if r.status_code in (401, 403, 429, 432, 433):
        raise SearchLimit("the TAVILY_API_KEY was not accepted" if r.status_code in (401, 403) and key else "the free search limit was reached")
    r.raise_for_status()
    results = r.json().get("results", [])
    RAW.append({"query": query, "results": results})
    return results


def split_comments(text: str) -> tuple[str, int, bool]:
    """(the post alone, comments that can be counted, whether there are more).

    A page runs straight on from the post into its readers' comments. Each comment starts with a name stuck
    to its age, as in "Asha Rao3d". The first may have no name, so the cut goes back to the post's last link.
    """
    more = re.search(r"see more comments|load more comments", text, re.I)
    names = list(COMMENTER.finditer(text))
    if not names and not more:
        return text, 0, False
    end = names[0].start() if names else more.start()
    links = [m.end() for m in LINK.finditer(text, 0, end) if m.end() >= 120]
    return text[: links[-1] if links else end].strip(), len(names), bool(more)


def discussion(page: str, seen: int, more: bool) -> tuple[int, str]:
    """(comments we know of, how to say it)"""
    top = re.split(r"to view or add a comment|more relevant posts", page, maxsplit=1, flags=re.I)[0]
    counts = re.findall(r"\b([\d,]+)\s+Comments?\b", top)
    if counts:
        n = int(counts[-1].replace(",", ""))
        return n, f"{n} comments when last checked"
    if more:
        return max(seen, 1), "several comments"
    return seen, f"at least {seen} comment{'' if seen == 1 else 's'}"


def company_tie(company: str, author: str, page: str, text: str) -> str:
    """How the author is connected to the company, or "" if there is no sign that they are."""
    page_name = words(author) - LEGAL
    for name in (company, ALIASES.get(company.lower(), company)):
        full = words(name) - LEGAL
        if full and full <= page_name and page_name - full <= PAGE_WORDS:
            return f"{company}'s own page"
    pattern = r"[^\w]{1,3}".join(re.escape(w) for w in company.split())
    head = page[: page.find(text[:40])] if text[:40] in page else page[:300]
    if re.search(rf"(?:@|\bat|\bco-?founder(?:,| of| &)?|\b(?:ceo|cto|vp|head|director)[^|\n]{{0,40}}(?:,| of| at)?)\s*{pattern}\b", head[-500:], re.I):
        return f"Works at {company}"
    if re.search(rf"\bjoined {pattern}\b|\b(?:we|us) at {pattern}\b|\bhere at {pattern}\b", text, re.I):
        return f"Works at {company}"
    if re.search(rf"\b{pattern}\b", text[:400], re.I) and INSIDER.search(text) and not re.search(r"\b(?:partner|client|reseller|consult)", text, re.I):
        return f"Seems to work at {company}"
    return ""


def to_posts(results: list[dict], company: str, cfg: dict, why_not: Counter) -> list[Post]:
    """Keeps recent posts with a real discussion, by the company or by someone who works there."""
    found = []
    for x in results:
        url = x.get("url", "")
        when, host = posted_at(url), urlsplit(url).netloc
        if not when or not (host == "linkedin.com" or host.endswith(".linkedin.com")):
            why_not["not a post"] += 1
            continue
        age = (datetime.now(timezone.utc) - when).days
        if not 0 <= age <= cfg["post_max_age_days"]:
            why_not["too old"] += 1
            continue
        page = x.get("raw_content") or ""
        text = main_post(page, url) or main_post(x.get("content") or "", url)
        text, visible, more = split_comments(text)
        if len(text) < 120:
            why_not["text missing or from another post"] += 1
            continue
        if HIRING.search(text):
            why_not["hiring post"] += 1
            continue
        heading = re.search(r"#\s*(.{2,60}?)['’]s? Post\b", f"{page}\n{x.get('content') or ''}")
        author = heading[1].strip() if heading else author_of(url, x.get("title", ""))
        flat = " ".join(page.split())
        tie = company_tie(company, author, flat, text)
        comments, talk = discussion(page, visible, more)
        if not tie:
            why_not["author has no tie to the company"] += 1
        elif comments < cfg["min_comments"] and not more:
            why_not["no sign of enough comments"] += 1
        else:
            found.append(Post(tidy(url), author, text[:1500], age, company, checked=True, tie=tie, comments=comments, talk=talk))
    return found


def choose_companies(job_companies: list[str], followed: list[str], cfg: dict) -> list[str]:
    """Companies whose internships are on your page come first, then your list, taking turns by day."""
    jobs = list(dict.fromkeys(job_companies))[: cfg["job_company_searches"]]
    per_day = min(cfg["company_searches"], len(followed))
    start = date.today().toordinal() * per_day % max(1, len(followed))
    return list(dict.fromkeys(jobs + [followed[(start + n) % len(followed)] for n in range(per_day)]))


def rank(p: Post, job_companies: set[str]) -> tuple:
    return (p.company not in job_companies, p.tie.startswith("Seems"), p.age_days - min(p.comments, 30))


def find_posts(job_companies: list[str], cfg: dict, seen_posts: set[str], client, notes: list[str], log=print, saved: list[dict] = ()) -> list[Post]:
    posts: dict[str, Post] = {}
    for old in saved:
        if not old.get("tie") or not old.get("talk"):
            continue  # saved before posts needed a company tie and a discussion
        p = Post(**old)
        if p.tie.endswith("own page") and not company_tie(p.company, p.author, "", ""):
            continue  # saved under a looser rule
        p.age_days = (datetime.now(timezone.utc) - posted_at(p.url)).days
        if p.age_days <= cfg["post_max_age_days"]:
            posts[p.url] = p
    why_not: Counter = Counter()
    failures = 0
    queries = [(c, q, extra) for c in choose_companies(job_companies, cfg["companies"], cfg) for q, extra in (
        (f"{c}'s Post on LinkedIn, company page announcement", {"time_range": "month"}),
        (f"works at {c} LinkedIn post \"we launched\" OR \"we built\" {date.today():%B %Y}", {}))]
    for company, query, extra in queries:
        try:
            batch = to_posts(search(query, client, **extra), company, cfg, why_not)
        except SearchLimit as exc:
            notes.append(f"LinkedIn posts: stopped searching early, because {exc}. To fix it, get a free key at app.tavily.com and paste it after TAVILY_API_KEY= in the .env file")
            break
        except Exception as exc:  # noqa: BLE001
            failures += 1
            if failures == 2:
                notes.append(f"LinkedIn posts: the search service could not be reached ({type(exc).__name__})")
                break
            continue
        for p in batch:
            if clean_url(p.url) not in seen_posts:
                posts[p.url] = p
    ordered = sorted(posts.values(), key=lambda p: rank(p, set(job_companies)))
    log(f"  {len(ordered)} LinkedIn posts are worth a look. Skipped: " + (", ".join(f"{n} {k}" for k, n in why_not.most_common()) or "none"))
    if not ordered and why_not:
        notes.append("LinkedIn posts: none passed the checks. Skipped " + ", ".join(f"{n} ({k})" for k, n in why_not.most_common(4)))
    return ordered
