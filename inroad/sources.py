"""Reads every source at once. A broken source becomes a note, never a crash."""
import calendar
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import feedparser
import httpx
from bs4 import BeautifulSoup

from .models import Item

HEADERS = {"User-Agent": "inroad/0.1 (personal news reader)"}
AI_WORDS = re.compile(
    r"\b(ai|a\.i\.|agi|llms?|gpt[\w.-]*|claude|opus|sonnet|codex|copilot|gemini|mistral|llama|qwen[\w.-]*|deepseek|openai|anthropic|"
    r"nvidia|hugging ?face|deepmind|machine learning|deep learning|neural|transformers?|"
    r"chatbots?|agentic|agents?|open[ -](?:source |weights? )?models?|open[ -]weights?|diffusion|inference|language models?|artificial intelligence)\b", re.I)

# Adverts, and tools for getting round AI safety rules, which often trend on GitHub
UNWANTED = re.compile(r"\bsponsored (?:by|content|article|post)\b|\bjail ?break(?:s|er)? (?:prompt|tool|kit|preset)|\buncensored\b|破甲|越狱", re.I)


def plain(html: str, limit: int = 600) -> str:
    text = BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)
    return " ".join(text.split())[:limit]


def shorten(text: str, limit: int) -> str:
    """Cut at the end of a sentence if possible, otherwise at a word."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return cut[: end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0].rstrip(",;:") + "..."


def _iso(value: str | None) -> datetime | None:
    try:
        when = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
        return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _rss(client, src):
    r = client.get(src["url"])
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    if not feed.entries:
        raise ValueError("the feed has no entries")
    for e in feed.entries[:60]:
        t = e.get("published_parsed") or e.get("updated_parsed")
        when = datetime.fromtimestamp(calendar.timegm(t), timezone.utc) if t else None
        yield Item(plain(e.get("title", "")), e.get("link", ""), src["name"], when, plain(e.get("summary", "")))


def _hackernews(client, src):
    r = client.get(src["url"])
    r.raise_for_status()
    for h in r.json()["hits"]:
        if re.match(r"https?://(www\.|mobile\.)?(twitter|x)\.com/", h.get("url") or ""):
            continue  # single tweets are opinions, and can't be read without an account
        url = h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}"
        yield Item(h.get("title") or "", url, src["name"], _iso(h.get("created_at")),
                   plain(h.get("story_text") or ""), points=h.get("points") or 0)


def _hf_papers(client, src):
    r = client.get(src["url"])
    r.raise_for_status()
    for row in r.json():
        p = row["paper"]
        when = _iso(p.get("submittedOnDailyAt")) or _iso(row.get("publishedAt"))
        yield Item(row.get("title") or p["title"], f"https://huggingface.co/papers/{p['id']}", src["name"],
                   when, plain(p.get("summary") or ""), points=p.get("upvotes") or 0)


def _github(client, src):
    since = (datetime.now(timezone.utc) - timedelta(days=7)).date()
    r = client.get(src["url"], params={"q": f"topic:llm created:>={since}", "sort": "stars", "per_page": 10})
    r.raise_for_status()
    for repo in r.json()["items"]:
        # New repos stay eligible all week; the seen-list stops repeats.
        yield Item(shorten(f"{repo['name']}: {repo.get('description') or 'new repository'}", 110), repo["html_url"],
                   src["name"], _iso(repo.get("created_at")) or datetime.now(timezone.utc),
                   f"New GitHub repository with {repo['stargazers_count']} stars. {repo.get('description') or ''}",
                   points=repo["stargazers_count"], all_week=True)


READERS = {"rss": _rss, "hackernews": _hackernews, "hf_papers": _hf_papers, "github": _github}


def collect(sources: list[dict], client: httpx.Client) -> tuple[list[Item], list[str], int]:
    def read(src):
        try:
            items = [i for i in READERS[src["type"]](client, src)
                     if i.title and i.url.startswith(("http://", "https://")) and not UNWANTED.search(f"{i.title} {i.summary}")]
            if src.get("ai_only"):
                items = [i for i in items if AI_WORDS.search(f"{i.title} {i.summary}")]
            for i in items:
                i.weight = src.get("weight", 1)
                # A general feed also carries AI stories, and those belong with the AI news.
                i.topic = "cse" if src.get("topic") == "cse" and not AI_WORDS.search(i.title) else "ai"
            return items, None
        except Exception as exc:  # noqa: BLE001 - one bad feed must not stop the brief
            return [], f"{src['name']} could not be read ({type(exc).__name__})"

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(read, sources))
    notes = [n for _, n in results if n]
    return [i for items, _ in results for i in items], notes, len(results) - len(notes)


def read_article(url: str, client: httpx.Client, limit: int = 2200) -> str:
    """Main text of a page, or "" when it can't be read."""
    try:
        r = client.get(url)
        r.raise_for_status()
        if "html" not in r.headers.get("content-type", ""):
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
            tag.decompose()
        body = soup.find("article") or soup.find("main") or soup.body
        paragraphs = [" ".join(p.get_text(" ", strip=True).split()) for p in body.find_all(["p", "li"])] if body else []
        text = "\n".join(p for p in paragraphs if len(p) > 40)
        return text[:limit] if len(text) > 300 else ""
    except Exception:  # noqa: BLE001
        return ""
