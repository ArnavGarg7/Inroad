from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


# ---- what the program passes around ----

@dataclass
class Item:
    title: str
    url: str
    source: str
    published: datetime | None
    summary: str = ""
    weight: float = 1
    points: int = 0
    topic: str = "ai"        # "ai" or "cse" (the rest of computer science and engineering)
    all_week: bool = False   # stays eligible beyond the time window
    also: list[str] = field(default_factory=list)  # other sources with the same story
    score: float = 0


@dataclass
class Story:
    headline: str
    url: str
    source: str
    published: datetime | None
    also: list[str]
    what: str
    why: str = ""
    ai: bool = False
    topic: str = "ai"
    read_full: bool = False  # False: written from the feed's own blurb


@dataclass
class CommentIdea:
    author: str
    topic: str
    about: str               # what the post says, in plain words
    drafts: list[str]
    be_ready: str            # what to know if someone replies
    post_url: str            # the exact post
    age_days: int
    starts: str = ""         # words from the post, to recognise it by
    tie: str = ""            # how the author is connected to a company
    talk: str = ""           # how much discussion it has


@dataclass
class Job:
    company: str
    title: str
    location: str
    url: str
    source: str
    age_days: int = 0
    terms: str = ""
    description: str = ""
    score: float = 0
    # filled in after the AI has compared it with the profile
    fit: int = 0
    why: str = ""
    gaps: str = ""
    check: str = ""          # eligibility point to confirm before applying
    resume_pdf: str = ""     # paths relative to the output folder
    resume_tex: str = ""
    style: str = ""


@dataclass
class Brief:
    created: datetime
    stories: list[Story] = field(default_factory=list)
    comments: list[CommentIdea] = field(default_factory=list)
    jobs: list[Job] = field(default_factory=list)
    earlier_jobs: list[Job] = field(default_factory=list)
    saved_posts: list[dict] = field(default_factory=list)   # LinkedIn posts found earlier but not used yet
    found_posts: list[dict] = field(default_factory=list)
    rejected_jobs: list[Job] = field(default_factory=list)  # read once, never again
    scanned: int = 0
    jobs_scanned: int = 0
    sources_ok: int = 0
    model: str | None = None
    notes: list[str] = field(default_factory=list)


# ---- what the AI must reply with ----

class Picks(BaseModel):
    news: list[int]
    cse: list[int] = []


class WrittenStory(BaseModel):
    id: int
    headline: str = Field(min_length=8, max_length=140)
    what: str = Field(min_length=20)
    why: str = ""


class WrittenStories(BaseModel):
    stories: list[WrittenStory]


class WrittenComment(BaseModel):
    id: int
    topic: str = Field(min_length=3, max_length=90)
    about: str = Field(min_length=20)
    drafts: list[str] = Field(min_length=1, max_length=3)
    be_ready: str = ""


class WrittenComments(BaseModel):
    comments: list[WrittenComment]


class JobFit(BaseModel):
    id: int
    fit: int = Field(ge=0, le=100)
    eligible: Literal["yes", "unclear", "no"]
    why: str
    gaps: str = ""
    check: str = ""


class JobFits(BaseModel):
    jobs: list[JobFit]


class Bullet(BaseModel):
    id: str
    text: str


class Tailored(BaseModel):
    style: Literal["classic", "modern", "compact"]
    projects: list[str]
    skill_groups: list[str] = []
    bullets: list[Bullet]
