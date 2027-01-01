"""One complete run: search, apply, email, report."""
from __future__ import annotations

import logging
import socket
import time
from contextlib import contextmanager

from playwright.sync_api import Error as PlaywrightError

from . import mailer, match, naukri, report
from .answers import Answers
from .store import Store

log = logging.getLogger("autoapply")
LOCK_PORT = 47653


class AlreadyRunning(Exception):
    pass


@contextmanager
def single_instance():
    """Holding a local port works as a lock that Windows always releases, even after a crash."""
    lock = socket.socket()
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            lock.bind(("127.0.0.1", LOCK_PORT))
        except OSError as exc:
            raise AlreadyRunning from exc
        yield
    finally:
        lock.close()


def wait_for_internet(minutes: float = 5) -> bool:
    """Wi-Fi is often not up yet just after login."""
    deadline = time.monotonic() + minutes * 60
    while True:
        try:
            socket.create_connection(("www.naukri.com", 443), timeout=10).close()
            return True
        except OSError:
            if time.monotonic() > deadline:
                return False
            time.sleep(10)


def run(cfg: dict, scheduled: bool = False) -> dict | None:
    """Returns the report data, or None if there was nothing to do today."""
    with single_instance():
        store = Store(cfg["root"] / "data" / "history.db")
        try:
            reason = store.reason_not_to_run_today() if scheduled else None
            if reason:
                log.info("Not running: %s", reason)
                return None
            if not wait_for_internet():
                log.warning("No internet connection. Will try again at the next login or unlock.")
                return None
            run_id = store.start_run(scheduled)
            data = report.new()
            ok = False
            try:
                ok = _work(cfg, store, data)
            except Exception as exc:
                log.exception("The run stopped early")
                data["problems"].append(f"The run stopped early: {exc}. Details are in data/autoapply.log.")
            finally:
                store.finish_run(run_id, ok)
                log.info("Report: %s", report.save(data, cfg))
            return data
        finally:
            store.close()


def _work(cfg: dict, store: Store, data: dict) -> bool:
    ok = True
    planned: set[str] = set()
    jobs, emails = store.interrupted()
    for job in jobs:
        data["unconfirmed"].append(job | {"note": "The last run was cut off while applying."})
    for mail in emails:
        data["problems"].append(f"The last run was cut off while emailing {mail['recipient']}. "
                                "Check your Gmail Sent folder; it will not be sent again.")
    try:
        with naukri.browser(cfg) as context:
            page = context.pages[0] if context.pages else context.new_page()
            if naukri.is_logged_in(page):
                _jobs(page, cfg, store, data, planned)
            else:
                raise naukri.NotLoggedIn
    except naukri.NotLoggedIn:
        ok = False
        data["problems"].append("Naukri has logged you out. Run: auto-apply login")
    except naukri.Blocked as exc:
        # Counts as done for today: trying again straight away would only annoy Naukri.
        data["problems"].append(f"{exc} Stopped applying for today.")
    except PlaywrightError as exc:
        ok = False
        log.exception("Browser problem")
        data["problems"].append(f"The browser stopped working: {str(exc).splitlines()[0]}")

    if cfg["email"]["enabled"]:
        for contact in mailer.contacts(cfg):
            _plan_email(contact, cfg, store, data, planned)
        if cfg["live"]:
            try:
                mailer.send_queued(cfg, store, data)
            except mailer.MailError as exc:
                ok = False
                data["problems"].append(str(exc))
            data["queued"] = len(store.queued_emails(1000))
    return ok


def _plan_email(mail: dict, cfg: dict, store: Store, data: dict, planned: set[str]) -> None:
    address = mail["recipient"]
    # People from hr_contacts.csv get one email ever; others may be written to about a later job.
    days = 36500 if mail["source"] == "contacts" else cfg["limits"]["same_recipient_days"]
    if (address in planned or not match.may_email(address, mail["company"], cfg)
            or store.recently_contacted(address, days)):
        return
    planned.add(address)
    if cfg["live"]:
        store.queue_email(mail)
    elif len(data["would_email"]) < cfg["limits"]["emails_per_day"]:
        data["would_email"].append(mail)


def _jobs(page, cfg: dict, store: Store, data: dict, planned: set[str]) -> None:
    answers = Answers(cfg)
    opened = unreadable = 0
    for job in _candidates(page, cfg, store, answers):
        if opened >= cfg["limits"]["jobs_opened_per_run"]:
            break
        if opened:
            page.wait_for_timeout(cfg["browser"]["seconds_between_jobs"] * 1000)
        opened += 1
        try:
            unreadable += not _one_job(page, job, cfg, store, data, planned, answers)
        except PlaywrightError as exc:
            if page.is_closed():
                raise
            log.warning("Problem with %s: %s", job["url"], exc)
            before = store.job(job["id"])
            if before and before["status"] == "applying":  # Apply was already pressed
                store.save_job(job, "unconfirmed", "the page stopped responding")
                data["unconfirmed"].append(job | {"note": "The page stopped responding after Apply was pressed."})
    if opened >= 3 and unreadable == opened:
        data["problems"].append("None of the job pages could be read. Naukri has probably changed its pages; "
                                "the list called SEL in autoapply/naukri.py needs updating.")


def _candidates(page, cfg: dict, store: Store, answers: Answers):
    """Jobs worth opening: first the ones you have answered questions for, then new ones."""
    seen = set()
    for job in store.jobs_waiting_for_answers():
        if job["question"] and answers.knows(job["question"]) and job["attempts"] < 5:
            seen.add(job["id"])
            yield job
    found = []
    for query in cfg["search"]["queries"]:
        for location in cfg["search"]["locations"] or [""]:
            for number in range(1, cfg["search"]["pages_per_search"] + 1):
                jobs = naukri.search(page, str(query), str(location), cfg, number)
                log.info("%s / %s / page %s: %s jobs", query, location or "anywhere", number, len(jobs))
                if not jobs:
                    break
                found += jobs
                page.wait_for_timeout(cfg["browser"]["seconds_between_jobs"] * 1000)
    if not found:
        raise naukri.Blocked("Naukri showed no jobs at all. Check your search words; "
                             "if they are fine, Naukri may have changed its pages.")
    for job in found:
        if job["id"] in seen or store.job(job["id"]):
            continue
        seen.add(job["id"])
        reason = match.skip_reason_from_card(job, cfg)
        if reason:
            log.info("Skipped %s (%s): %s", job["title"], job["company"], reason)
        else:
            yield job


def _one_job(page, job: dict, cfg: dict, store: Store, data: dict, planned: set[str], answers: Answers) -> bool:
    """Returns False if the page could not be read. Such jobs are not recorded, so they get another chance."""
    live = cfg["live"]

    def record(status: str, note: str = "", question: str | None = None) -> None:
        if live:
            store.save_job(job, status, note, question)

    how = naukri.read_job(page, job)
    if how == "closed" or not job["description"]:
        data["skipped"].append(job | {"note": "could not find the description or the Apply button"})
        return False
    reason = match.skip_reason_from_description(job, cfg)
    if reason:
        record("skipped", reason)
        data["skipped"].append(job | {"note": reason})
        return True

    address = match.hr_email(job["description"])
    if address and cfg["email"]["enabled"]:
        _plan_email({"recipient": address, "greeting_name": "", "company": job["company"],
                     "job_title": job["title"], "skills": ", ".join(job["matched_skills"][:6]), "source": "job"},
                    cfg, store, data, planned)

    if how == "external":
        record("external")
        data["external"].append(job)
    elif how == "applied":
        record("applied_before", "you had already applied")
    elif not cfg["apply"]["enabled"]:
        record("skipped", "applying is switched off")
    elif not live:
        if len(data["would_apply"]) < cfg["limits"]["applications_per_day"]:
            data["would_apply"].append(job)
    elif store.applications_today() < cfg["limits"]["applications_per_day"]:
        record("applying")  # written first, so a crash can never lead to a second application
        result = naukri.apply(page, answers)
        note = result["note"]
        if result["question"]:
            answers.remember_unknown(result["question"], result["options"])
            note = f'Asked: {result["question"]}'
        record(result["status"], note, result["question"])
        data[result["status"]].append(job | {"note": note})
        log.info("%s: %s (%s)", result["status"], job["title"], job["company"])
    # Over today's limit: left unrecorded, so it is picked up tomorrow.
    return True
