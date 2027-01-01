"""Sends application emails through your own Gmail account."""
from __future__ import annotations

import csv
import mimetypes
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

import keyring

from .config import ROOT, ConfigError, resume_path
from .match import EMAIL, may_email
from .store import Store

SERVICE = "auto-apply"
SERVER = ("smtp.gmail.com", 465)


class MailError(Exception):
    pass


def save_password(address: str, password: str) -> None:
    """Stored in Windows Credential Manager, not in a file."""
    keyring.set_password(SERVICE, address, password.replace(" ", ""))


def connect(address: str) -> smtplib.SMTP_SSL:
    password = keyring.get_password(SERVICE, address)
    if not password:
        raise MailError("No Gmail app password saved. Run: auto-apply password")
    try:
        smtp = smtplib.SMTP_SSL(*SERVER, timeout=60, context=ssl.create_default_context())
        smtp.login(address, password)
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError("Gmail rejected the app password. Create a new one, then run: auto-apply password") from exc
    except (OSError, smtplib.SMTPException) as exc:
        raise MailError(f"Could not reach Gmail: {exc}") from exc
    return smtp


def _template(cfg: dict) -> tuple[str, str]:
    path = cfg["root"] / "email_template.txt"
    if not path.exists():
        path = ROOT / "email_template.example.txt"
    first, _, body = path.read_text(encoding="utf-8").partition("\n")
    if not first.lower().startswith("subject:"):
        raise ConfigError("email_template.txt must start with a line like: Subject: Application for {job_title}")
    return first[8:].strip(), body.strip() + "\n"


def compose(cfg: dict, mail: dict) -> EmailMessage:
    p = cfg["profile"]
    years = p["experience_years"]
    company = mail["company"]
    job_title = mail["job_title"] or p["current_title"]
    if mail["source"] == "contacts":
        opening = f"I would like to be considered for {job_title} openings{f' at {company}' if company else ''}."
    else:
        opening = f"I would like to apply for the {job_title} position{f' at {company}' if company else ''}."
    values = {
        "job_title": job_title,
        "company": company or "your company",
        "greeting_name": mail["greeting_name"] or "Hiring Team",
        "opening_line": opening,
        "experience_line": (f"I have {years:g} year{'' if years == 1 else 's'} of experience." if years
                            else "I am a fresher looking for my first role."),
        "skills": mail["skills"] or ", ".join(str(s) for s in cfg["search"]["skills"][:5]),
        "my_name": p["name"], "my_phone": p["phone"], "my_email": p["email"],
    }
    subject, body = _template(cfg)
    for key, value in values.items():
        subject = subject.replace(f"{{{key}}}", " ".join(str(value).split()))
        body = body.replace(f"{{{key}}}", str(value))
    msg = EmailMessage()
    msg["From"] = p["email"]
    msg["To"] = mail["recipient"]
    msg["Subject"] = subject
    msg.set_content(body)
    resume = resume_path(cfg)
    kind, sub = (mimetypes.guess_type(resume.name)[0] or "application/octet-stream").split("/")
    msg.add_attachment(resume.read_bytes(), maintype=kind, subtype=sub, filename=resume.name)
    return msg


def contacts(cfg: dict) -> list[dict]:
    """People you listed yourself in hr_contacts.csv."""
    path: Path = cfg["root"] / "hr_contacts.csv"
    if not path.exists():
        return []
    out = []
    # utf-8-sig: Excel puts an invisible mark at the start of CSV files.
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items() if not isinstance(v, list)}
            address = row.get("email", "")
            if EMAIL.fullmatch(address):
                out.append({"recipient": address.lower(), "greeting_name": row.get("name", ""),
                            "company": row.get("company", ""), "job_title": row.get("role", ""),
                            "skills": "", "source": "contacts"})
    return out


def send_queued(cfg: dict, store: Store, report: dict) -> None:
    room = cfg["limits"]["emails_per_day"] - store.emails_today()
    queue = []
    for mail in store.queued_emails(room):
        if may_email(mail["recipient"], mail["company"], cfg):  # the block list may have changed
            queue.append(mail)
        else:
            store.set_email(mail["id"], "cancelled", "on your do-not-email list")
    if not queue:
        return
    smtp = connect(cfg["profile"]["email"])
    try:
        for index, mail in enumerate(queue):
            if index:
                time.sleep(cfg["email"]["seconds_between"])
            message = compose(cfg, mail)
            # Marked before sending, so a crash can never cause a second copy.
            store.set_email(mail["id"], "sending")
            try:
                smtp.send_message(message)
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError, smtplib.SMTPSenderRefused) as exc:
                text = str(exc)
                if isinstance(exc, smtplib.SMTPRecipientsRefused) and "5.4.5" not in text:
                    store.set_email(mail["id"], "failed", text[:300])
                    report["problems"].append(f"Gmail refused the address {mail['recipient']}.")
                    continue
                store.set_email(mail["id"], "queued", text[:300])  # definitely not sent: retry tomorrow
                raise MailError(f"Gmail stopped accepting emails for now: {text[:200]}") from exc
            except (OSError, smtplib.SMTPException) as exc:
                store.set_email(mail["id"], "unconfirmed", str(exc)[:300])
                raise MailError(f"Connection lost while emailing {mail['recipient']}. "
                                "Check your Gmail Sent folder; it will not be sent again.") from exc
            store.set_email(mail["id"], "sent")
            report["emailed"].append(mail)
    finally:
        try:
            smtp.quit()
        except (OSError, smtplib.SMTPException):
            pass


def send_test(cfg: dict) -> None:
    me = cfg["profile"]["email"]
    mail = {"recipient": me, "greeting_name": "", "company": "Example Company",
            "job_title": cfg["search"]["queries"][0].title(), "skills": "", "source": "job"}
    smtp = connect(me)
    try:
        smtp.send_message(compose(cfg, mail))
    finally:
        smtp.quit()
