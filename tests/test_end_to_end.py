"""Full runs in a real browser against a stand-in for Naukri's pages."""
import json
import os
from contextlib import contextmanager

import pytest
from playwright.sync_api import BrowserType

from autoapply import mailer, naukri, runner
from autoapply.store import Store
from test_logic import FakeSMTP

JOBS = {
    "1": ("Python Developer", "Acme", "apply", [], "Python, Django. Mail your CV to hr@acme.in"),
    "2": ("Backend Developer", "Globex", "apply",
          [("Hi Asha, thank you for your interest.", None), ("What is your notice period?", ["1 Month", "2 Months"]),
           ("How many years of experience do you have in Python?", "text")], "Python and SQL"),
    "3": ("Django Developer", "Umbrella", "apply", [("Do you hold a valid passport?", ["Yes", "No"])],
          "Python, Django"),
    "4": ("Python Engineer", "Hooli", "external", [], "Python, SQL"),
    "5": ("Python Intern", "Acme", "apply", [], "Python, SQL"),
    "6": ("Python Tester", "Silent", "silent", [], "Python, SQL"),
    "7": ("Python Lead", "Done", "applied", [], "Python, SQL"),
}


def search_page():
    return "".join(
        f'<div class="srp-jobtuple-wrapper" data-job-id="{i}"><a class="title" href="/job-listings-x-{i}?src=s">{t}</a>'
        f'<a class="comp-name">{c}</a><span class="expwdth">2-5 Yrs</span><span class="locWdth">Pune</span></div>'
        for i, (t, c, *_) in JOBS.items())


def job_page(job_id):
    _, _, how, questions, text = JOBS[job_id]
    button = {"external": '<button id="company-site-button">Apply on company site</button>',
              "applied": '<span id="already-applied">Applied</span>'}.get(how, '<button id="apply-button">Apply</button>')
    return f"""<div class="styles_JDC__dang-inner-html__x">{text}</div>{button}<div id="chat"></div><script>
    const qs = {json.dumps(questions)}, silent = {json.dumps(how == "silent")}; let n = 0;
    function done() {{ location.href = '/myapply/saveApply?job={job_id}'; }}
    function next() {{
      const d = document.querySelector('.chatbot_DrawerContentWrapper'); d.querySelector('.inp').innerHTML = '';
      if (n >= qs.length) return done();
      const [q, kind] = qs[n++];
      d.querySelector('ul').insertAdjacentHTML('beforeend', `<li class="botItem"><div class="botMsg"><span>${{q}}</span></div></li>`);
      if (kind === null) return setTimeout(next, 500);
      const body = kind === 'text' ? '<div class="textArea" contenteditable="true"></div>'
        : kind.map((o, i) => `<div class="ssrc__radio-btn-container"><input type="radio" class="ssrc__radio" name="r" id="o${{i}}" value="${{o}}"><label class="ssrc__label" for="o${{i}}">${{o}}</label></div>`).join('');
      d.querySelector('.inp').innerHTML = body + '<div class="send"><div class="sendMsg">Save</div></div>';
      d.querySelector('.sendMsg').onclick = () => {{
        const a = d.querySelector('input:checked')?.value || d.querySelector('.textArea')?.innerText;
        if (a) fetch('/answer', {{method: 'POST', body: a}}).then(next);
      }};
    }}
    document.querySelector('#apply-button')?.addEventListener('click', () => {{
      if (silent) return; if (!qs.length) return done();
      document.querySelector('#chat').innerHTML = '<div class="chatbot_DrawerContentWrapper"><ul></ul><div class="inp"></div></div>';
      next();
    }});</script>"""


class Site:
    def __init__(self):
        self.applied, self.answers, self.logged_in, self.denied = [], [], True, False

    def handle(self, route):
        url = route.request.url
        path = url.split("naukri.com", 1)[1]
        status, body = 200, ""
        if self.denied:
            status, body = 403, "<title>Access Denied</title>"
        elif path.startswith("/mnjuser"):
            body = "home" if self.logged_in else "<script>location.href='/nlogin/login'</script>"
        elif path == "/answer":
            self.answers.append(route.request.post_data)
        elif path.startswith("/myapply"):
            self.applied.append(path.split("job=")[1])
            body = ('<div class="apply-status-header green"><span class="apply-message">'
                    "You have successfully applied</span></div>")
        elif "/job-listings" in path:
            body = job_page(path.rsplit("-", 1)[1])
        elif "-jobs-in-pune" in path:
            body = search_page()
        route.fulfill(status=status, content_type="text/html", body=body)


@pytest.fixture
def site(monkeypatch):
    site, real = Site(), naukri.browser
    if os.environ.get("TEST_BROWSER"):  # path of a browser Playwright did not install itself
        launch = BrowserType.launch_persistent_context
        monkeypatch.setattr(BrowserType, "launch_persistent_context", lambda *a, **kw: launch(
            *a, **{k: v for k, v in kw.items() if k != "channel"}, executable_path=os.environ["TEST_BROWSER"]))

    @contextmanager
    def browser(cfg):
        with real(cfg) as context:
            context.route("**/*", site.handle)
            yield context

    monkeypatch.setattr(naukri, "browser", browser)
    monkeypatch.setattr(naukri, "ANSWER_SECONDS", 4)
    monkeypatch.setattr(runner, "wait_for_internet", lambda: True)
    return site


@pytest.fixture
def smtp(monkeypatch):
    smtp = FakeSMTP()
    monkeypatch.setattr(mailer, "connect", lambda _: smtp)
    return smtp


def titles(items):
    return [i["title"] for i in items]


def test_live_day_then_answering_a_question(cfg, site, smtp):
    data = runner.run(cfg, scheduled=True)
    assert data["problems"] == []
    assert site.applied == ["1", "2"] and site.answers == ["1 Month", "3"]
    assert titles(data["applied"]) == ["Python Developer", "Backend Developer"]
    assert titles(data["needs_you"]) == ["Django Developer"]
    assert titles(data["external"]) == ["Python Engineer"]
    assert titles(data["unconfirmed"]) == ["Python Tester"]
    assert smtp.sent == ["hr@acme.in"]

    assert runner.run(cfg, scheduled=True) is None  # once a day

    answers = cfg["root"] / "answers.yaml"
    answers.write_text(answers.read_text().replace("answer: ''", "answer: 'Yes'"))
    again = runner.run(cfg)
    assert site.applied == ["1", "2", "3"] and site.answers[-1] == "Yes"
    assert titles(again["applied"]) == ["Django Developer"]
    assert smtp.sent == ["hr@acme.in"]


def test_practice_sends_nothing_and_remembers_nothing(cfg, site, smtp):
    cfg["live"] = False
    data = runner.run(cfg)
    assert site.applied == [] and smtp.sent == []
    assert titles(data["would_apply"]) == ["Python Developer", "Backend Developer", "Django Developer", "Python Tester"]
    assert [m["recipient"] for m in data["would_email"]] == ["hr@acme.in"]
    cfg["live"] = True
    assert len(runner.run(cfg)["applied"]) == 2


def test_application_limit(cfg, site, smtp):
    cfg["limits"]["applications_per_day"] = 1
    runner.run(cfg)
    runner.run(cfg)
    assert site.applied == ["1"]


def test_logged_out_still_emails_contacts_and_retries(cfg, site, smtp):
    site.logged_in = False
    (cfg["root"] / "hr_contacts.csv").write_text("email,name,company,role\nhr@foo.in,Ravi,Foo,\n")
    data = runner.run(cfg, scheduled=True)
    assert "logged you out" in data["problems"][0] and smtp.sent == ["hr@foo.in"]
    site.logged_in = True
    assert runner.run(cfg, scheduled=True)["applied"]
    assert smtp.sent == ["hr@foo.in", "hr@acme.in"]


def test_stops_when_naukri_says_no(cfg, site, smtp):
    site.denied = True
    data = runner.run(cfg, scheduled=True)
    assert "refused" in data["problems"][0]
    assert runner.run(cfg, scheduled=True) is None


def test_second_copy_does_not_start(cfg):
    with runner.single_instance(), pytest.raises(runner.AlreadyRunning):
        runner.run(cfg)


def test_page_layout_change_is_reported_and_loses_no_jobs(cfg, site, smtp, monkeypatch):
    with monkeypatch.context() as changed:
        changed.setitem(naukri.SEL, "description", ".gone")
        data = runner.run(cfg)
    assert "changed its pages" in data["problems"][0] and site.applied == []
    assert runner.run(cfg)["applied"]


def test_cut_off_run_is_reported_and_never_repeated(cfg, site, smtp):
    store = Store(cfg["root"] / "data" / "history.db")
    store.save_job({"id": "1", "title": "Python Developer", "company": "Acme", "location": "", "url": "u"}, "applying")
    store.queue_email({"recipient": "hr@acme.in", "greeting_name": "", "company": "Acme", "job_title": "",
                       "skills": "", "source": "job"})
    store.set_email(1, "sending")
    store.close()
    data = runner.run(cfg)
    assert data["unconfirmed"][0]["title"] == "Python Developer" and "hr@acme.in" in data["problems"][0]
    assert "1" not in site.applied and smtp.sent == []
