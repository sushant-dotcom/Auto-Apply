"""The daily report page."""
from __future__ import annotations

import webbrowser
from datetime import datetime
from html import escape
from pathlib import Path

STYLE = """
:root{color-scheme:light dark}
body{font:16px/1.5 "Segoe UI",system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.5rem;margin-bottom:.25rem}h2{font-size:1.1rem;margin:2rem 0 .5rem}
ul{list-style:none;padding:0;margin:0}li{padding:.6rem 0;border-top:1px solid #8884}
small{display:block;opacity:.75}.box{border:1px solid #c80;border-radius:6px;padding:.25rem 1rem;margin:1rem 0}
"""


def new() -> dict:
    return {"problems": [], "applied": [], "needs_you": [], "external": [], "unconfirmed": [],
            "emailed": [], "would_apply": [], "would_email": [], "skipped": [], "queued": 0}


def _job(job: dict) -> str:
    link = f'<a href="{escape(job["url"])}">{escape(job["title"])}</a>' if job.get("url") else escape(job["title"])
    where = " · ".join(escape(x) for x in (job.get("company"), job.get("location")) if x)
    note = f"<small>{escape(job['note'])}</small>" if job.get("note") else ""
    return f"<li>{link}<small>{where}</small>{note}</li>"


def _mail(mail: dict) -> str:
    about = " · ".join(escape(x) for x in (mail["company"], mail["job_title"]) if x)
    return f"<li>{escape(mail['recipient'])}<small>{about}</small></li>"


def render(data: dict, live: bool) -> str:
    when = datetime.now().strftime("%d %B %Y, %I:%M %p")
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><title>Auto-Apply report</title>"
           f"<style>{STYLE}</style><h1>Auto-Apply report</h1><div>{when}</div>"]
    if not live:
        out.append("<div class=box><p><b>Practice run.</b> Nothing was applied to or emailed. "
                   "When these lists look right, run <code>auto-apply live</code>.</p></div>")
    if data["problems"]:
        out.append("<div class=box><p><b>Needs attention</b></p><ul>"
                   + "".join(f"<li>{escape(p)}</li>" for p in data["problems"]) + "</ul></div>")
    sections = [
        ("Applied", "applied", _job), ("Would apply", "would_apply", _job),
        ("Emailed", "emailed", _mail), ("Would email", "would_email", _mail),
        ("Waiting for your answer (fill in answers.yaml)", "needs_you", _job),
        ("Not confirmed - please check these yourself", "unconfirmed", _job),
        ("Good matches to apply to on the company's own site", "external", _job),
    ]
    for heading, key, draw in sections:
        if data[key]:
            out.append(f"<h2>{heading} ({len(data[key])})</h2><ul>{''.join(map(draw, data[key]))}</ul>")
    if not any(data[key] for _, key, _ in sections):
        out.append("<p>No new matching jobs this time.</p>")
    if data["queued"]:
        out.append(f"<p>{data['queued']} more emails are waiting for the next days' limit.</p>")
    if data["skipped"]:
        out.append(f"<h2>Opened but skipped ({len(data['skipped'])})</h2><ul>"
                   + "".join(map(_job, data["skipped"])) + "</ul>")
    return "".join(out)


def save(data: dict, cfg: dict) -> Path:
    folder = cfg["root"] / "data" / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{datetime.now():%Y-%m-%d_%H%M%S}.html"
    path.write_text(render(data, cfg["live"]), encoding="utf-8")
    if cfg["report"]["open_when_done"]:
        webbrowser.open(path.as_uri())
    return path
