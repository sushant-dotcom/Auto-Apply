"""Rules that need no browser."""
import smtplib

import pytest
import yaml

from autoapply import config, mailer, match, report, wizard
from autoapply.answers import Answers
from autoapply.store import Store


@pytest.mark.parametrize("word, text, expected", [
    ("java", "JavaScript only", False), ("java", "Core Java.", True), ("c", "C++ and C#", False),
    ("c++", "modern C++, Linux", True), (".net", "ASP and .NET", True), ("sql", "MySQL", False),
])
def test_skill_words(word, text, expected):
    assert match.has_word(word, text) is expected


@pytest.mark.parametrize("text, expected", [
    ("Send your CV to priya@acme.in or careers@acme.in.", "careers@acme.in"),
    ("Mail resume: priya.s@acme.co.in", "priya.s@acme.co.in"),
    ("Beware of fraud, report it to hr@acme.in.\nApply on Naukri", None),
    ("Need an accommodation? Write to jobs@acme.in", None),
    ("noreply@acme.in support@acme.in", None),
    ("No address here", None),
])
def test_hr_email(text, expected):
    assert match.hr_email(text) == expected


def job(**kw):
    return {"title": "Python Developer", "company": "Acme", "experience": "2-5 Yrs", "tags": [],
            "description": "Python and SQL"} | kw


def test_card_filters(cfg):
    assert match.skip_reason_from_card(job(), cfg) is None
    assert match.skip_reason_from_card(job(title="Python Intern"), cfg)
    assert match.skip_reason_from_card(job(company="Initech Ltd"), cfg)
    cfg["search"]["queries"] = ["python intern"]  # searching for it beats the default exclusion
    assert match.skip_reason_from_card(job(title="Python Intern"), cfg) is None
    assert match.skip_reason_from_card(job(experience="5-8 Yrs"), cfg)


def test_description_filters(cfg):
    assert match.skip_reason_from_description(job(), cfg) is None
    assert "need 2" in match.skip_reason_from_description(job(description="Cobol"), cfg)
    assert "scam" in match.skip_reason_from_description(
        job(description="Python SQL. Pay a refundable deposit of Rs 2000."), cfg)
    assert match.skip_reason_from_description(
        job(description="Python SQL. We never ask for a registration fee."), cfg) is None


def test_never_emails_blocked_people(cfg):
    cfg["email"]["do_not_email"] = ["blocked.com"]
    assert match.may_email("hr@acme.in", "Acme", cfg)
    assert not match.may_email("hr@in.blocked.com", "Acme", cfg)
    assert not match.may_email("hr@x.com", "Initech", cfg)
    assert not match.may_email("asha@gmail.com", "Acme", cfg)


@pytest.mark.parametrize("question, expected", [
    ("What is your notice period?", "30 days"),
    ("What is your current CTC in Lacs per annum?", "6.5"),
    ("What is your expected CTC in Lacs per annum?", None),        # not provided
    ("What is your current and expected CTC in lacs?", None),      # two questions in one
    ("What is your current monthly salary?", None),
    ("How many years of experience do you have in Python?", "3"),
    ("How many years of experience do you have in Kafka?", None),
    ("How many years of Python experience do you have?", "3"),
    ("How many years of total experience do you have?", "3"),
    ("What is your total experience in years?", "3"),
    ("Do you have experience in Python?", None),
    ("Are you willing to relocate to Chennai?", "Yes"),
    ("Do you hold a valid passport?", None),
])
def test_answers_are_true_or_absent(cfg, question, expected):
    found = Answers(cfg).candidates(question)
    assert (found[0] if found else None) == expected


def test_choose_option(cfg):
    answers = Answers(cfg)
    assert answers.choose("Notice period?", ["15 Days or less", "1 Month", "2 Months"]) == "1 Month"
    assert answers.choose("Notice period?", ["Immediate", "2 Months"]) is None


def test_unknown_question_is_saved_once_and_usable_after_filling(cfg):
    path = cfg["root"] / "answers.yaml"
    for _ in range(2):
        answers = Answers(cfg)
        answers.remember_unknown("Do you hold a valid passport?", ["Yes", "No"])
    saved = yaml.safe_load(path.read_text())
    assert saved == [{"question": "Do you hold a valid passport?", "options": ["Yes", "No"], "answer": ""}]
    assert not Answers(cfg).knows("Do you hold a valid passport?")
    path.write_text(path.read_text().replace("answer: ''", "answer: yes"))  # YAML reads this as true
    assert Answers(cfg).choose("Do you hold a valid passport?", ["Yes", "No"]) == "Yes"


def mail(address="hr@acme.in", **kw):
    return {"recipient": address, "greeting_name": "", "company": "Acme", "job_title": "Python Developer",
            "skills": "python", "source": "job"} | kw


def test_email_contents(cfg):
    msg = mailer.compose(cfg, mail(job_title="Dev\nBcc: x@y.z"))
    assert msg["Subject"] == "Application for Dev Bcc: x@y.z - Asha Rao" and msg["Bcc"] is None
    body = msg.get_body().get_content()
    assert "Dear Hiring Team," in body and "3 years of experience" in body and "{" not in body
    assert [a.get_filename() for a in msg.iter_attachments()] == ["cv.pdf"]


class FakeSMTP:
    def __init__(self, error=None):
        self.sent, self.error = [], error

    def send_message(self, msg):
        if self.error:
            raise self.error
        self.sent.append(msg["To"])

    def quit(self):
        pass


def test_email_limit_holds_across_runs(cfg, monkeypatch, tmp_path):
    cfg["limits"]["emails_per_day"] = 2
    smtp = FakeSMTP()
    monkeypatch.setattr(mailer, "connect", lambda _: smtp)
    store = Store(tmp_path / "h.db")
    store.queue_email(mail("friend@x.in", source="contacts"))
    for n in range(3):
        store.queue_email(mail(f"hr{n}@acme.in"))
    for _ in range(3):
        mailer.send_queued(cfg, store, report.new())
    assert smtp.sent == ["hr0@acme.in", "hr1@acme.in"]
    assert [m["recipient"] for m in store.queued_emails(9)] == ["hr2@acme.in", "friend@x.in"]


@pytest.mark.parametrize("error, status", [
    (smtplib.SMTPRecipientsRefused({"hr@acme.in": (550, b"no such user")}), "failed"),
    (smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded"), "queued"),
    (smtplib.SMTPServerDisconnected("gone"), "unconfirmed"),  # may have been sent: never repeat
])
def test_email_failures(cfg, monkeypatch, tmp_path, error, status):
    monkeypatch.setattr(mailer, "connect", lambda _: FakeSMTP(error))
    store = Store(tmp_path / "h.db")
    store.queue_email(mail())
    try:
        mailer.send_queued(cfg, store, report.new())
    except mailer.MailError:
        assert status != "failed"
    assert store.db.execute("SELECT status FROM emails").fetchone()[0] == status


def test_contacts_from_excel_csv(cfg):
    (cfg["root"] / "hr_contacts.csv").write_bytes(
        "\ufeffEmail,Name,Company,Role\r\nHR@Foo.in,Ravi,Foo,\r\nnot-an-email,,,\r\n".encode())
    found = mailer.contacts(cfg)
    assert [(c["recipient"], c["greeting_name"]) for c in found] == [("hr@foo.in", "Ravi")]


def test_once_a_day(tmp_path):
    store = Store(tmp_path / "h.db")
    assert store.reason_not_to_run_today() is None
    store.finish_run(store.start_run(True), ok=False)
    assert store.reason_not_to_run_today() is None  # failed: may retry
    store.finish_run(store.start_run(True), ok=True)
    assert "finished" in store.reason_not_to_run_today()


def test_gives_up_after_three_failures(tmp_path):
    store = Store(tmp_path / "h.db")
    for _ in range(3):
        store.start_run(True)
    assert "3 times" in store.reason_not_to_run_today()


def test_wizard_result_is_valid_config(cfg):
    root = cfg["root"]
    text = wizard.fill((config.ROOT / "config.example.yaml").read_text(encoding="utf-8"), {
        "name": 'Asha "A" Rao', "email": "asha@gmail.com", "phone": "+91 1", "current_title": "QA: Lead #1",
        "current_company": "", "current_location": "Pune", "experience_years": 2.0,
        "resume": str(root / "cv.pdf"),
        "queries": ["qa lead"], "locations": ["pune"], "skills": ["c#"], "min_skill_matches": 1,
        "notice_period_days": None, "current_ctc_lpa": None, "expected_ctc_lpa": 9.0})
    (root / "config.yaml").write_text(text, encoding="utf-8")
    new = config.load(root)
    assert new["profile"]["name"] == 'Asha "A" Rao' and new["profile"]["current_title"] == "QA: Lead #1"
    assert new["live"] is False
    config.set_live(True, root)
    assert config.load(root)["live"] is True


def test_windows_resume_path_survives_wizard():
    out = wizard.fill("profile:\n  resume: \"x\"  # note\n", {"resume": r"C:\new\table.pdf"})
    assert yaml.safe_load(out) == {"profile": {"resume": r"C:\new\table.pdf"}}


def test_missing_details_are_reported_not_taken_from_example(cfg):
    (cfg["root"] / "config.yaml").write_text("live: true\n")
    with pytest.raises(config.ConfigError, match="name is empty"):
        config.load(cfg["root"])
