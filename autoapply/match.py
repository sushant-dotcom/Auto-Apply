"""Decides which jobs fit, and finds the HR address printed in a job description."""
from __future__ import annotations

import re

EMAIL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]*@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
# Mailboxes that are printed in job ads but are not for applications.
NOT_FOR_APPLICATIONS = re.compile(
    r"no-?reply|do-?not-?reply|fraud|abuse|privacy|grievance|complain|legal|support|helpdesk|"
    r"accommodat|accessib|compliance|ethics|webmaster|security", re.I)
WARNING_SENTENCE = re.compile(
    r"fraud|scam|fake|imperson|phish|report (?:it|any|this|such)|accommodation|disabilit|grievance|"
    r"privacy|data protection", re.I)
HR_MAILBOX = re.compile(r"^(?:hr|career|job|recruit|talent|hiring|resume|cv|ta)", re.I)
FEE = re.compile(r"(?:registration|training|processing|joining|refundable|security)\s+(?:fee|deposit|charge)s?", re.I)
NEGATION = re.compile(r"\b(?:no|not|never|don'?t|doesn'?t|without|nor|zero)\b", re.I)


def has_word(word: str, text: str) -> bool:
    """Whole-word match that keeps java/javascript and c/c++/c# apart."""
    return re.search(rf"(?<![\w]){re.escape(word.strip())}(?![\w+#])", text, re.I) is not None


def matched_skills(text: str, skills: list[str]) -> list[str]:
    return [s for s in skills if has_word(str(s), text)]


def _sentences(text: str) -> list[str]:
    # Split at line ends and at punctuation followed by a space, so addresses stay whole.
    return re.split(r"\n+|(?<=[.!?])\s+", text)


def is_excluded_company(company: str, cfg: dict) -> bool:
    names = [*cfg["search"]["exclude_companies"], cfg["profile"]["current_company"]]
    return any(has_word(str(n), company) for n in names if n)


def skip_reason_from_card(job: dict, cfg: dict) -> str | None:
    """Cheap checks on the search result, before opening the job."""
    for word in cfg["search"]["exclude_title_words"]:
        wanted = any(has_word(str(word), str(q)) for q in cfg["search"]["queries"])
        if has_word(str(word), job["title"]) and not wanted:
            return f'title contains "{word}"'
    if is_excluded_company(job["company"], cfg):
        return "company is excluded"
    years = re.search(r"(\d+)\s*-\s*(\d+)", job.get("experience", ""))
    mine = cfg["profile"]["experience_years"]
    if years and not int(years[1]) <= mine <= int(years[2]):
        return f"asks for {years[0]} years"
    return None


def skip_reason_from_description(job: dict, cfg: dict) -> str | None:
    text = job["description"]
    for sentence in _sentences(text):
        if FEE.search(sentence) and not NEGATION.search(sentence):
            return "asks for money (possible scam)"
    found = matched_skills(f"{job['title']}\n{' '.join(job.get('tags', []))}\n{text}", cfg["search"]["skills"])
    job["matched_skills"] = found
    need = cfg["search"]["min_skill_matches"]
    if len(found) < need:
        return f"only {len(found)} of your skills mentioned (need {need})"
    return None


def hr_email(text: str) -> str | None:
    """The best address to send an application to, or None. Never guesses one."""
    found = []
    for line in text.splitlines():
        warned = False
        for sentence in _sentences(line):
            # A warning also covers what follows it: "Need an accommodation? Write to jobs@..."
            warned = warned or WARNING_SENTENCE.search(sentence) is not None
            if warned:
                continue
            for address in EMAIL.findall(sentence):
                address = address.lower()
                local, domain = address.split("@")
                if NOT_FOR_APPLICATIONS.search(local) or domain.endswith(("naukri.com", "example.com")):
                    continue
                found.append(address)
    return next((a for a in found if HR_MAILBOX.search(a)), found[0] if found else None)


def may_email(address: str, company: str, cfg: dict) -> bool:
    address = address.lower()
    if address == cfg["profile"]["email"].lower() or is_excluded_company(company or "", cfg):
        return False
    domain = address.split("@")[-1]
    for blocked in cfg["email"]["do_not_email"]:
        blocked = str(blocked).lower().lstrip("@")
        if blocked in (address, domain) or domain.endswith("." + blocked):
            return False
    return True
