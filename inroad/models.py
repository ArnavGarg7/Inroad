from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, Field


@dataclass
class Item:
    title: str
    url: str
    source: str
    published: datetime | None
    summary: str = ""
    weight: float = 1
    points: int = 0
    all_week: bool = False   # stays eligible beyond the time window
    also: list[str] = field(default_factory=list)  # other sources with the same story
    score: float = 0


@dataclass
class Story:
    title: str
    url: str
    source: str
    published: datetime | None
    also: list[str]
    what: str
    why: str = ""
    angle: str = ""          # a question or observation worth raising in a comment
    read_full: bool = False  # False: written from the feed's own blurb
    ai: bool = False


@dataclass
class Brief:
    stories: list[Story]
    created: datetime
    scanned: int
    sources_ok: int
    model: str | None = None
    notes: list[str] = field(default_factory=list)


class Pick(BaseModel):
    id: int
    reason: str = ""


class Picks(BaseModel):
    picks: list[Pick]


class Written(BaseModel):
    id: int
    what: str = Field(min_length=20)
    why: str = ""
    angle: str = ""


class WrittenBrief(BaseModel):
    stories: list[Written]
