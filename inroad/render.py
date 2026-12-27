"""The daily page: three sections in tabs, in one file that works offline."""
from html import escape as e

from .models import Brief, Job, Story

CSS = """
:root{--bg:#f6f8f7;--card:#fff;--ink:#17211e;--soft:#55635e;--line:#d9e0dd;--accent:#0a6a55;--on:#fff;--tint:#e8f2ef;color-scheme:light dark}
@media(prefers-color-scheme:dark){:root{--bg:#121716;--card:#1b2220;--ink:#eaf0ee;--soft:#a3b1ac;--line:#303a37;--accent:#62d3b8;--on:#0d1614;--tint:#1c302b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.6 system-ui,'Segoe UI',Roboto,sans-serif}
main{max-width:720px;margin:auto;padding:36px 20px 72px}h1{font-size:30px;line-height:1.2;margin:0;letter-spacing:-.01em}.soft{color:var(--soft);font-size:15px}
nav{display:flex;gap:6px;position:sticky;top:0;background:var(--bg);padding:14px 0;margin:14px 0 6px;z-index:1;border-bottom:1px solid var(--line)}
nav button{flex:1;font:inherit;font-weight:600;padding:10px 6px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);cursor:pointer}
nav button[aria-selected=true]{background:var(--accent);color:var(--on);border-color:var(--accent)}button:focus-visible,a:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
section{padding-top:14px}section>p.soft{margin:0 0 18px}h2{font-size:21px;line-height:1.35;margin:0 0 8px;overflow-wrap:anywhere}h3{font-size:18px;margin:26px 0 12px}section>h3:first-child{margin-top:8px}
article{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px 22px;margin:0 0 16px}article p{margin:0 0 10px}article>:last-child{margin-bottom:0}
.actions{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px;align-items:center}.btn{display:inline-block;font:inherit;font-size:15px;font-weight:600;padding:8px 14px;border-radius:8px;border:1px solid var(--accent);color:var(--accent);background:none;text-decoration:none;cursor:pointer}
.btn.main{background:var(--accent);color:var(--on)}.draft{background:var(--tint);border-radius:10px;padding:14px 16px;margin:0 0 10px}.draft p{margin:0 0 10px}
a{color:var(--accent)}dl{margin:0 0 4px}dt{font-weight:600}dd{margin:0 0 10px}.done{opacity:.5}.done h2{text-decoration:line-through}footer{border-top:1px solid var(--line);margin-top:28px;padding-top:16px}footer ul{padding-left:18px}
@media(max-width:480px){nav button{font-size:15px}article{padding:16px}}
"""

JS = """
const tabs=[...document.querySelectorAll('nav button')],secs=[...document.querySelectorAll('section')];
function show(id){if(!secs.some(s=>s.id==='s-'+id))id='news';secs.forEach(s=>s.hidden=s.id!=='s-'+id);tabs.forEach(t=>t.setAttribute('aria-selected',t.dataset.t===id))}
tabs.forEach(t=>t.onclick=()=>{show(t.dataset.t);history.replaceState(null,'','#'+t.dataset.t);scrollTo(0,0)});
show(location.hash.slice(1));onhashchange=()=>show(location.hash.slice(1));
document.querySelectorAll('[data-copy]').forEach(b=>b.onclick=async()=>{const t=b.parentElement.querySelector('p').textContent;
try{await navigator.clipboard.writeText(t)}catch{const a=document.createElement('textarea');a.value=t;document.body.append(a);a.select();document.execCommand('copy');a.remove()}
b.textContent='Copied';setTimeout(()=>b.textContent='Copy',1500)});
let done={};try{done=JSON.parse(localStorage.inroadDone||'{}')}catch{}
document.querySelectorAll('[data-done]').forEach(b=>{const card=b.closest('article'),k=b.dataset.done,label=b.textContent;
const draw=()=>{card.classList.toggle('done',!!done[k]);b.textContent=done[k]?'Undo':label};draw();
b.onclick=()=>{done[k]?delete done[k]:done[k]=1;try{localStorage.inroadDone=JSON.stringify(done)}catch{}draw()}});
"""


def _date(d) -> str:
    return f"{d.day} {d:%B %Y}"


def _link(url: str, text: str, main: bool = False) -> str:
    return f'<a class="btn{" main" if main else ""}" href="{e(url)}" target="_blank" rel="noopener noreferrer">{e(text)}</a>'


def _source(s: Story) -> str:
    bits = [s.source + (f", also on {', '.join(s.also)}" if s.also else "")]
    if s.published:
        bits.append(_date(s.published.astimezone()))
    if s.ai and not s.read_full:
        bits.append("based on the feed's summary")
    return " · ".join(bits)


def _news(b: Brief) -> str:
    if not b.stories:
        return "<p>No new stories since the last brief.</p>"
    groups = (("AI", "ai"), ("Computer science and engineering", "cse"))
    return "".join(f"<h3>{name}</h3>{_stories([s for s in b.stories if s.topic == t])}"
                   for name, t in groups if any(s.topic == t for s in b.stories))


def _stories(stories: list[Story]) -> str:
    return "".join(
        f"<article><h2>{e(s.headline)}</h2>" + (f"<p>{e(s.what)}</p>" if s.what else "")
        + (f"<p><b>Why it matters:</b> {e(s.why)}</p>" if s.why else "")
        + f'<p class="soft">{e(_source(s))} · <a href="{e(s.url)}" target="_blank" rel="noopener noreferrer">Read the full story</a></p></article>'
        for s in stories)


def _ago(days: int) -> str:
    return "today" if days == 0 else "1 day ago" if days == 1 else f"{days} days ago"


def _comments(b: Brief) -> str:
    if not b.comments:
        problems = "".join(f"<p>{e(n)}.</p>" for n in b.notes if n.startswith("LinkedIn posts:"))
        return f"<article><h2>No comments to write today</h2>{problems or '<p>None of the posts it found were worth a comment.</p>'}</article>"
    out = ['<p class="soft">Check that the post you open contains the words shown. Read it, then put the comment in your own words.</p>']
    for c in b.comments:
        drafts = "".join(f'<div class="draft"><p>{e(d)}</p><button class="btn" data-copy>Copy</button></div>' for d in c.drafts)
        ready = f"<p><b>If they reply:</b> {e(c.be_ready)}</p>" if c.be_ready else ""
        talk = f"{c.comments} comments when last checked" if c.comments is not None else "comment count not known"
        out.append(f'<article><h2>{e(c.topic)}</h2><p class="soft"><b>{e(c.author)}</b> · {e(c.tie)} · {_ago(c.age_days)} · {talk}<br>Look for: “{e(c.starts)}...”</p><p>{e(c.about)}</p>{drafts}{ready}'
                   f'<div class="actions">{_link(c.post_url, "Open the post", True)}'
                   f'<button class="btn" data-done="{e(c.post_url)}">Mark as posted</button></div></article>')
    return "".join(out)


def _job(j: Job) -> str:
    facts = "".join(f"<dt>{k}</dt><dd>{e(v)}</dd>" for k, v in (("Why it fits", j.why), ("What you're missing", j.gaps), ("Check first", j.check)) if v)
    pdf = _link(j.resume_pdf, "Resume for this job") if j.resume_pdf else ""
    tex = _link(j.resume_tex, "LaTeX file") if j.resume_tex else ""
    fit = f" · {j.fit}% match" if j.fit else ""
    return (f'<article><h2>{e(j.title)}</h2><p><b>{e(j.company)}</b>, {e(j.location)}<br><span class="soft">Posted {_ago(j.age_days)}{fit}</span></p><dl>{facts}</dl>'
            f'<div class="actions">{_link(j.url, "Open application", True)}{pdf}{tex}<button class="btn" data-done="{e(j.url)}">Mark as applied</button></div></article>')


def _jobs(b: Brief) -> str:
    if not b.jobs and not b.earlier_jobs:
        return "<p>No new internship was a strong enough match today.</p>"
    out = ['<p class="soft">Each resume uses only your real projects and skills. Read it once before you upload it.</p>'] + [_job(j) for j in b.jobs]
    if not b.jobs:
        out.append("<p>Nothing new was a strong enough match today.</p>")
    if b.earlier_jobs:
        out.append("<h3>From the last 7 days</h3>" + "".join(_job(j) for j in b.earlier_jobs))
    return "".join(out)


def to_html(b: Brief) -> str:
    day = b.created.astimezone()
    tabs = [("news", f"News ({len(b.stories)})", _news(b)), ("comment", f"Comment ({len(b.comments)})", _comments(b)),
            ("apply", f"Apply ({len(b.jobs) + len(b.earlier_jobs)})", _jobs(b))]
    notes = f"<ul>{''.join(f'<li>{e(n)}</li>' for n in b.notes)}</ul>" if b.notes else ""
    by = f"Written with {e(b.model)}, which can make mistakes. Check the source before you quote anything." if b.model else "Made without AI."
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Inroad, {_date(day)}</title>'
            f'<style>{CSS}</style></head><body><main><header><h1>{day:%A}, {_date(day)}</h1><p class="soft">Chosen from {b.scanned} news items and {b.jobs_scanned} internships</p></header>'
            f'<nav role="tablist">{"".join(f"""<button role="tab" data-t="{i}">{t}</button>""" for i, t, _ in tabs)}</nav>'
            f'{"".join(f"""<section id="s-{i}">{body}</section>""" for i, _, body in tabs)}'
            f'<footer class="soft"><p>{by}</p>{notes}</footer></main><script>{JS}</script></body></html>')
