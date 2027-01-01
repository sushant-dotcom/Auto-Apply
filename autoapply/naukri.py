"""Searches and applies on Naukri.com in a normal browser window, as you.

If Naukri changes its pages, SEL is the place to fix.
"""
from __future__ import annotations

import re
import time
from contextlib import contextmanager
from urllib.parse import urlencode

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout, sync_playwright

from .answers import Answers

BASE = "https://www.naukri.com"
SEL = {
    "card": ".srp-jobtuple-wrapper",
    "description": "[class*='JDC__dang-inner-html'], .dang-inner-html, [class*='job-desc-container']",
    "apply": "#apply-button",
    "external": "#company-site-button",
    "applied": "#already-applied, .already-applied",
    "result": ".apply-status-header, .apply-message",
    "drawer": ".chatbot_DrawerContentWrapper, [class*='chatbot_Drawer'], .chatbot_MessageContainer",
    "bot_message": ".botItem .botMsg",
    "radio": ".ssrc__label",
    "checkbox": ".mcc__label",
    "chip": ".chatbot_Chip",
    "text": ".textArea[contenteditable='true']",
    "save": ".sendMsg",
}
ANSWER_SECONDS = 15
MAX_QUESTIONS = 15


class NotLoggedIn(Exception):
    pass


class Blocked(Exception):
    """Naukri wants a human (captcha, access denied, limit reached). We stop."""


@contextmanager
def browser(cfg: dict):
    options = cfg["browser"]
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            str(cfg["root"] / "data" / "browser-profile"),
            channel=options["channel"] or None, headless=options["headless"], no_viewport=True,
        )
        try:
            context.set_default_timeout(20_000)
            yield context
        finally:
            try:
                context.close()
            except PlaywrightError:
                pass  # the window was already closed


def is_logged_in(page: Page) -> bool:
    _open(page, f"{BASE}/mnjuser/homepage")
    page.wait_for_timeout(2500)  # the redirect to the login page is done by script
    return "/mnjuser/" in page.url


def login(page: Page, minutes: int = 10) -> bool:
    page.goto(f"{BASE}/nlogin/login", wait_until="domcontentloaded")
    try:
        page.wait_for_url("**/mnjuser/**", timeout=minutes * 60_000, wait_until="domcontentloaded")
        return True
    except PlaywrightTimeout:
        return False


def _open(page: Page, url: str) -> None:
    response = page.goto(url, wait_until="domcontentloaded", timeout=45_000)
    if (response and response.status in (403, 429)) or re.search(r"access denied|captcha|are you a (?:human|robot)",
                                                               page.title(), re.I):
        raise Blocked("Naukri refused the page or asked for a human check.")


def search_url(query: str, location: str, cfg: dict, number: int = 1) -> str:
    def slug(text: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", text.lower().replace("+", "-plus").replace("#", "-sharp")).strip("-")

    path = f"{slug(query)}-jobs" + (f"-in-{slug(location)}" if location else "")
    if number > 1:
        path += f"-{number}"
    params = {"k": query}
    if location:
        params["l"] = location
    params |= {"experience": int(cfg["profile"]["experience_years"]), "jobAge": cfg["search"]["posted_within_days"]}
    return f"{BASE}/{path}?{urlencode(params)}"


def search(page: Page, query: str, location: str, cfg: dict, number: int = 1) -> list[dict]:
    _open(page, search_url(query, location, cfg, number))
    try:
        page.wait_for_selector(SEL["card"], timeout=15_000)
    except PlaywrightTimeout:
        return []
    return page.eval_on_selector_all(SEL["card"], """cards => cards.map(c => {
        const text = s => (c.querySelector(s)?.textContent || '').trim();
        const link = c.querySelector('a.title');
        const url = (link?.href || '').split('?')[0];
        return {
            id: c.dataset.jobId || (url.match(/-(\\d+)$/) || [])[1] || '',
            title: text('a.title'), company: text('.comp-name'), url,
            experience: text('.expwdth') || text('.exp'), location: text('.locWdth') || text('.loc'),
            tags: [...c.querySelectorAll('.tags-gt li')].map(t => t.textContent.trim()),
        };
    }).filter(j => j.id && j.title && j.url.startsWith('https://www.naukri.com/'))""")


def read_job(page: Page, job: dict) -> str:
    """Opens the job, fills job["description"], returns how it can be applied to."""
    _open(page, job["url"])
    buttons = f"{SEL['apply']}, {SEL['external']}, {SEL['applied']}"
    try:
        page.wait_for_selector(buttons, timeout=15_000)
    except PlaywrightTimeout:
        pass
    parts = page.locator(SEL["description"])
    job["description"] = parts.first.inner_text() if parts.count() else ""
    for how in ("applied", "external", "apply"):
        if _shown(page, SEL[how]):
            return how
    return "closed"


def apply(page: Page, answers: Answers) -> dict:
    """Presses Apply on the open job. Returns {status, note, question, options}."""
    asked = 0
    page.locator(SEL["apply"]).first.click()
    for _ in range(MAX_QUESTIONS + 1):
        outcome, asked = _wait_for_next_step(page, asked)
        if outcome == "result":
            return _read_result(page)
        if outcome == "nothing":
            return _result("unconfirmed", "Naukri did not confirm the application")
        question = page.locator(SEL["bot_message"]).last.inner_text().strip()
        options = _answer(page, question, answers)
        if options is not None:
            return _result("needs_you", "recruiter question", question, options)
    return _result("needs_you", "too many recruiter questions")


def _result(status: str, note: str, question: str | None = None, options: list[str] | None = None) -> dict:
    return {"status": status, "note": note, "question": question, "options": options or []}


def _shown(page: Page, selector: str) -> bool:
    return page.locator(f"{selector}".replace(",", ":visible,") + ":visible").count() > 0


def _wait_for_next_step(page: Page, asked: int) -> tuple[str, int]:
    """Waits for a confirmation, or for a new question whose text has stopped changing."""
    deadline = time.monotonic() + ANSWER_SECONDS
    last, steady_since = None, 0.0
    while time.monotonic() < deadline:
        try:
            if _shown(page, SEL["result"]) or _shown(page, SEL["applied"]):
                return "result", asked
            count = page.locator(SEL["bot_message"]).count()
            if count > asked and _shown(page, SEL["drawer"]):
                if count != last:
                    last, steady_since = count, time.monotonic()
                elif time.monotonic() - steady_since > 1.2:
                    return "question", count
        except PlaywrightError as exc:
            if page.is_closed():
                raise
            if "navigat" not in str(exc) and "context was destroyed" not in str(exc):
                raise
        page.wait_for_timeout(250)
    return "nothing", asked


def _read_result(page: Page) -> dict:
    messages = page.locator(SEL["result"])
    text = " ".join(" ".join(messages.all_inner_texts()).split())
    if re.search(r"limit|quota", text, re.I):
        raise Blocked(f"Naukri says: {text[:200]}")
    if re.search(r"company'?s? (?:web)?site|redirect", text, re.I):
        return _result("external", "must be finished on the company site")
    if re.search(r"success|applied to", text, re.I) or _shown(page, SEL["applied"]):
        return _result("applied", text[:200])
    return _result("unconfirmed", f"Naukri says: {text[:200]}")


def _answer(page: Page, question: str, answers: Answers) -> list[str] | None:
    """Answers the open question. Returns None when done, else the options we could not choose from."""
    drawer = page.locator(SEL["drawer"]).first
    for kind in ("radio", "checkbox", "chip"):
        choices = drawer.locator(f"{SEL[kind]}:visible")
        if not choices.count():
            continue
        options = [t.strip() for t in choices.all_inner_texts()]
        picked = answers.choose(question, options)
        if picked is None:
            return options
        choices.nth(options.index(picked)).click()
        if kind != "chip":  # a chip sends itself
            drawer.locator(f"{SEL['save']}:visible").first.click()
        return None
    box = drawer.locator(f"{SEL['text']}:visible")
    known = answers.candidates(question)
    if not box.count() or not known:
        return []
    box.first.click()
    box.first.press_sequentially(" ".join(known[0].split()), delay=30)
    drawer.locator(f"{SEL['save']}:visible").first.click()
    return None
