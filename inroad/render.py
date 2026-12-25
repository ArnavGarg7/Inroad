"""Turns a brief into a web page and a Markdown file."""
from html import escape

from .models import Brief, Story

CSS = """
:root{--bg:#f3f5f4;--ink:#13211e;--soft:#56655f;--line:#cdd6d2;--accent:#0b6b57;--note:#fff;color-scheme:light dark}
@media(prefers-color-scheme:dark){:root{--bg:#101715;--ink:#e6eeeb;--soft:#9aaba5;--line:#2b3834;--accent:#5fd0b3;--note:#18221f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.6 Georgia,'Times New Roman',serif}
main{max-width:760px;margin:auto;padding:48px 22px 72px}h1{font-size:clamp(34px,7vw,52px);line-height:1.05;margin:0 0 10px;letter-spacing:-.02em}
.meta,.src,.label,footer{font-family:system-ui,'Segoe UI',sans-serif;font-size:14px;color:var(--soft)}
header{border-bottom:3px solid var(--ink);padding-bottom:20px}article{padding:28px 0;border-bottom:1px solid var(--line)}
h2{font-size:25px;line-height:1.25;margin:4px 0 10px;overflow-wrap:anywhere}article:first-of-type h2{font-size:34px;line-height:1.15}
h2 a{color:inherit;text-decoration:none}h2 a:hover{text-decoration:underline;text-decoration-color:var(--accent)}a:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
p{margin:0 0 12px}.angle{background:var(--note);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin-top:16px}
.angle p{margin:0}.label{display:block;color:var(--accent);font-weight:600;margin-bottom:2px}footer{padding-top:24px}footer ul{padding-left:18px}
"""


def _date(d) -> str:
    return f"{d.day} {d:%B %Y}"


def _source(s: Story) -> str:
    bits = [s.source + (f", also on {', '.join(s.also)}" if s.also else "")]
    if s.published:
        bits.append(_date(s.published.astimezone()))
    if s.ai and not s.read_full:
        bits.append("written from the feed summary, article not readable")
    return " · ".join(bits)


def to_html(b: Brief) -> str:
    day = b.created.astimezone()
    rows = []
    for s in b.stories:
        why = f"<p><b>Why it matters:</b> {escape(s.why)}</p>" if s.why else ""
        angle = f'<div class="angle"><span class="label">Worth raising in a comment</span><p>{escape(s.angle)}</p></div>' if s.angle else ""
        rows.append(f'<article><div class="src">{escape(_source(s))}</div><h2><a href="{escape(s.url)}" rel="noopener noreferrer">'
                    f"{escape(s.title)}</a></h2><p>{escape(s.what)}</p>{why}{angle}</article>")
    notes = f"<ul>{''.join(f'<li>{escape(n)}</li>' for n in b.notes)}</ul>" if b.notes else ""
    by = f"Summaries by {escape(b.model)}. Check the source before you quote one." if b.model else "Ranked by rules, with no AI summaries."
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>AI brief, {_date(day)}</title><style>{CSS}</style></head><body><main><header><h1>Today in AI</h1>"
            f'<div class="meta">{day:%A}, {_date(day)} · {len(b.stories)} stories chosen from {b.scanned}</div></header>'
            f"{''.join(rows)}<footer><p>{by}</p>{notes}</footer></main></body></html>")


def to_markdown(b: Brief) -> str:
    out = [f"# Today in AI: {_date(b.created.astimezone())}", ""]
    for s in b.stories:
        title = s.title.replace("[", "(").replace("]", ")")
        out += [f"## [{title}]({s.url})", f"*{_source(s)}*", "", s.what, ""]
        if s.why:
            out += [f"**Why it matters:** {s.why}", ""]
        if s.angle:
            out += [f"**Worth raising in a comment:** {s.angle}", ""]
    return "\n".join(out + [f"- {n}" for n in b.notes]) + "\n"
