"""SQLite history: what was applied to, who was emailed, and when it last ran."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

MAX_ATTEMPTS_PER_DAY = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, title TEXT, company TEXT, location TEXT, url TEXT,
    status TEXT, note TEXT, question TEXT, attempts INTEGER DEFAULT 0, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY, recipient TEXT, greeting_name TEXT, company TEXT,
    job_title TEXT, skills TEXT, source TEXT, status TEXT, note TEXT,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, day TEXT, scheduled INTEGER, started_at TEXT,
    finished_at TEXT, ok INTEGER
);
"""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def today() -> str:
    return now()[:10]


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)  # autocommit: a crash loses nothing
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # --- runs -----------------------------------------------------------------
    def reason_not_to_run_today(self) -> str | None:
        rows = self.db.execute("SELECT * FROM runs WHERE day = ?", (today(),)).fetchall()
        if any(r["ok"] for r in rows):
            return "already finished today"
        if sum(r["scheduled"] for r in rows) >= MAX_ATTEMPTS_PER_DAY:
            return f"already tried {MAX_ATTEMPTS_PER_DAY} times today"
        return None

    def start_run(self, scheduled: bool) -> int:
        return self.db.execute(
            "INSERT INTO runs (day, scheduled, started_at) VALUES (?, ?, ?)",
            (today(), int(scheduled), now()),
        ).lastrowid

    def finish_run(self, run_id: int, ok: bool) -> None:
        self.db.execute("UPDATE runs SET finished_at = ?, ok = ? WHERE id = ?", (now(), int(ok), run_id))

    # --- jobs -----------------------------------------------------------------
    def job(self, job_id: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()

    def save_job(self, job: dict, status: str, note: str = "", question: str | None = None) -> None:
        attempt = int(status == "applying")
        self.db.execute(
            """INSERT INTO jobs (id, title, company, location, url, status, note, question, attempts, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET status = excluded.status, note = excluded.note,
                   question = excluded.question, attempts = attempts + ?, updated_at = excluded.updated_at""",
            (job["id"], job["title"], job["company"], job["location"], job["url"],
             status, note, question, attempt, now(), attempt),
        )

    def applications_today(self) -> int:
        """Counts unconfirmed ones too, so the limit can never be exceeded."""
        return self.db.execute(
            "SELECT COUNT(*) FROM jobs WHERE status IN ('applied', 'applying', 'unconfirmed') AND updated_at >= ?",
            (today(),),
        ).fetchone()[0]

    def jobs_waiting_for_answers(self, days: int = 14) -> list[dict]:
        since = (datetime.now() - timedelta(days=days)).isoformat()
        rows = self.db.execute(
            "SELECT * FROM jobs WHERE status = 'needs_you' AND updated_at >= ? ORDER BY updated_at DESC", (since,))
        return [dict(r) for r in rows]

    def interrupted(self) -> tuple[list[dict], list[dict]]:
        """Jobs and emails that were in progress when the last run was cut off."""
        found = []
        for table, status in (("jobs", "applying"), ("emails", "sending")):
            rows = self.db.execute(f"SELECT * FROM {table} WHERE status = ?", (status,)).fetchall()
            self.db.execute(f"UPDATE {table} SET status = 'unconfirmed' WHERE status = ?", (status,))
            found.append([dict(r) for r in rows])
        return found[0], found[1]

    # --- emails ---------------------------------------------------------------
    def recently_contacted(self, recipient: str, days: int) -> bool:
        since = (datetime.now() - timedelta(days=days)).isoformat()
        return self.db.execute(
            "SELECT 1 FROM emails WHERE recipient = ? AND status NOT IN ('expired', 'cancelled') "
            "AND (status = 'queued' OR updated_at >= ?) LIMIT 1",
            (recipient.lower(), since),
        ).fetchone() is not None

    def queue_email(self, mail: dict) -> None:
        self.db.execute(
            """INSERT INTO emails (recipient, greeting_name, company, job_title, skills, source,
                                   status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)""",
            (mail["recipient"].lower(), mail["greeting_name"], mail["company"], mail["job_title"],
             mail["skills"], mail["source"], now(), now()),
        )

    def queued_emails(self, limit: int, max_age_days: int = 10) -> list[dict]:
        cutoff = (datetime.now() - timedelta(days=max_age_days)).isoformat()
        self.db.execute(
            "UPDATE emails SET status = 'expired' WHERE status = 'queued' AND source != 'contacts' AND created_at < ?",
            (cutoff,))
        rows = self.db.execute("SELECT * FROM emails WHERE status = 'queued' ORDER BY source = 'contacts', id LIMIT ?", (max(limit, 0),))
        return [dict(r) for r in rows]

    def set_email(self, email_id: int, status: str, note: str = "") -> None:
        self.db.execute("UPDATE emails SET status = ?, note = ?, updated_at = ? WHERE id = ?",
                        (status, note, now(), email_id))

    def emails_today(self) -> int:
        return self.db.execute(
            "SELECT COUNT(*) FROM emails WHERE status IN ('sent', 'sending', 'unconfirmed') AND updated_at >= ?",
            (today(),),
        ).fetchone()[0]
