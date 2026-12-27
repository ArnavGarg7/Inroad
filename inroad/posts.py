"""Finds exact LinkedIn posts to comment on, without touching LinkedIn.

It asks a web search service (Tavily) for public posts that search engines already know about. Each
post's address contains an id that says when it was written, so old posts can be skipped.

A LinkedIn page also lists other people's posts under the main one. The address contains the first words
of the main post, so text that doesn't contain those words is about something else and is thrown away.
"""
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from urllib.parse import unquote, urlsplit

from .rank import clean_url, words

POST_ID = re.compile(r"(?:activity|ugcPost|share)[-:](\d{19})")
GENERIC = {"ai", "labs", "lab", "inc", "the", "web", "services", "google", "technologies"}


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
    article: str = ""   # address of the news story it is about, if any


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
    return r.json().get("results", [])


def to_posts(results: list[dict], max_age: int, about: set[str], need: int) -> list[Post]:
    """Keeps recent posts that share enough words with what was searched for."""
    found = []
    for x in results:
        url, when = x.get("url", ""), posted_at(x.get("url", ""))
        host = urlsplit(url).netloc
        if not when or not (host == "linkedin.com" or host.endswith(".linkedin.com")):
            continue
        age = (datetime.now(timezone.utc) - when).days
        page = x.get("raw_content") or ""
        text = main_post(page, url) or main_post(x.get("content") or "", url)
        if 0 <= age <= max_age and len(text) >= 120 and len(about & words(f"{unquote(url).replace('-', ' ').replace('_', ' ')} {x.get('title', '')} {text}")) >= need:
            heading = re.search(r"#\s*(.{2,60}?)['’]s? Post\b", f"{page}\n{x.get('content') or ''}")
            found.append(Post(tidy(url), heading[1].strip() if heading else author_of(url, x.get("title", "")), text[:1500], age, checked=True))
    return found


def find_posts(launches: list, companies: list[str], cfg: dict, seen_posts: set[str], client, notes: list[str], log=print, saved: list[dict] = ()) -> list[Post]:
    """Posts about today's launches first, then recent posts by the companies being followed, then saved ones."""
    per_day = cfg["company_searches"]
    start = date.today().toordinal() * per_day % max(1, len(companies))
    today = [companies[(start + n) % len(companies)] for n in range(min(per_day, len(companies)))]
    jobs = [(f"{i.title} LinkedIn post", words(i.title), 3, "", i.url) for i in launches]
    jobs += [(f"{c} LinkedIn post announcing new launch", (words(c) - GENERIC) or words(c), 1, c, "") for c in today]
    posts: dict[str, Post] = {}
    for old in saved:
        p = Post(**old)
        if not p.checked:  # saved before texts were checked against their address
            p.text, p.checked = main_post(p.text, p.url), True
            if len(p.text) < 120:
                continue
        p.age_days = (datetime.now(timezone.utc) - posted_at(p.url)).days
        if p.age_days <= cfg["post_max_age_days"]:
            posts[p.url] = p
    failures = 0
    for query, about, need, company, article in jobs:
        try:
            batch = to_posts(search(query, client, time_range="month"), cfg["post_max_age_days"], about, need)
            if not batch:  # some pages carry no date the search service can filter by, but the post id always does
                batch = to_posts(search(f"{query} {date.today():%B %Y}", client), cfg["post_max_age_days"], about, need)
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
            if clean_url(p.url) not in seen_posts and p.url not in posts:
                p.company, p.article = company, article
                posts[p.url] = p

    def rank(p: Post):
        by_company = bool(p.company) and bool(((words(p.company) - GENERIC) or words(p.company)) & words(p.author))
        return (not p.article, not by_company, p.age_days)
    ordered = sorted(posts.values(), key=rank)
    log(f"  Found {len(ordered)} exact LinkedIn posts from the last {cfg['post_max_age_days']} days")
    return ordered
