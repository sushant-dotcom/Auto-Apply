import shutil
import socket

import pytest

from autoapply import config, runner

CONFIG = """
live: true
profile: {name: Asha Rao, email: asha@gmail.com, phone: "90000", current_title: Python Developer,
  current_company: Initech, current_location: Pune, experience_years: 3, resume: cv.pdf,
  notice_period_days: 30, current_ctc_lpa: 6.5, expected_ctc_lpa: null, willing_to_relocate: true}
search: {queries: [python developer], locations: [pune], pages_per_search: 1, skills: [python, django, sql]}
skill_years: {python: 3}
email: {seconds_between: 0}
browser: {channel: "", headless: true, seconds_between_jobs: 0}
report: {open_when_done: false}
"""


@pytest.fixture
def cfg(tmp_path):
    (tmp_path / "config.yaml").write_text(CONFIG)
    (tmp_path / "cv.pdf").write_bytes(b"%PDF-1.4 test")
    shutil.copy(config.ROOT / "email_template.example.txt", tmp_path / "email_template.txt")
    return config.load(tmp_path)


@pytest.fixture(autouse=True)
def own_lock_port(monkeypatch):
    """Lets tests run side by side, and next to a real Auto-Apply."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        monkeypatch.setattr(runner, "LOCK_PORT", probe.getsockname()[1])
