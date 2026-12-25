"""Cleaning up the pile before the AI sees it: merge duplicates, drop old and seen, score."""
import math
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .models import Item

STOP = set("a an and are as at be by for from has how in is it its new now of on or that the this to was what why will with".split())


def clean_url(url: str) -> str:
    p = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith("utm_") and k.lower() not in ("ref", "source")]
    host = p.netloc.lower().removeprefix("www.")
    return urlunsplit(("https", host, p.path.rstrip("/"), urlencode(query), ""))


def words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9.]+", title.lower()) if w not in STOP and (len(w) > 1 or w.isdigit())}


def same_story(a: Item, b: Item) -> bool:
    if clean_url(a.url) == clean_url(b.url):
        return True
    x, y = words(a.title), words(b.title)
    if min(len(x), len(y)) < 4:
        return False
    # "GPT 5 released" and "GPT 6 released" share most words but are different news.
    digits = lambda s: {w for w in s if any(c.isdigit() for c in w)}  # noqa: E731
    if digits(x) != digits(y):
        return False
    return len(x & y) / len(x | y) >= 0.6


def merge(items: list[Item]) -> list[Item]:
    kept: list[Item] = []
    for item in sorted(items, key=lambda i: -i.weight):  # primary sources win
        twin = next((k for k in kept if same_story(k, item)), None)
        if twin is None:
            kept.append(item)
            continue
        if item.source != twin.source and item.source not in twin.also:
            twin.also.append(item.source)
        twin.points = max(twin.points, item.points)
    return kept


def balance(ordered: list[Item], cfg: dict, limit: int) -> list[Item]:
    """Final choice: keep the order, but limit how many stories each source may have."""
    caps = {s["name"]: s["max_stories"] for s in cfg.get("sources", []) if "max_stories" in s}
    out: list[Item] = []
    count: dict[str, int] = {}
    for i in ordered:
        if any(i is o for o in out) or count.get(i.source, 0) >= caps.get(i.source, limit):
            continue
        count[i.source] = count.get(i.source, 0) + 1
        out.append(i)
    return out[:limit]


def shortlist(items: list[Item], cfg: dict, seen: set[str], now: datetime | None = None) -> list[Item]:
    now = now or datetime.now(timezone.utc)
    window = timedelta(hours=cfg["window_hours"])
    fresh = [i for i in merge(items)
             if clean_url(i.url) not in seen and i.published and (i.all_week or now - window <= i.published) and i.published <= now + timedelta(hours=2)]
    for i in fresh:
        age = max(0.0, (now - i.published).total_seconds() / 3600)
        i.score = i.weight + 1.5 * len(i.also) + 0.5 * math.log10(1 + i.points) - min(1.0, age / cfg["window_hours"])
    out: list[Item] = []
    count: dict[str, int] = {}
    caps = {src["name"]: src["max"] for src in cfg.get("sources", []) if "max" in src}
    room = {"ai": cfg["shortlist"], "cse": cfg["cse_shortlist"]}
    for i in sorted(fresh, key=lambda i: -i.score):
        if room[i.topic] > 0 and count.get(i.source, 0) < caps.get(i.source, cfg["per_source_cap"]):
            count[i.source] = count.get(i.source, 0) + 1
            room[i.topic] -= 1
            out.append(i)
    return out
