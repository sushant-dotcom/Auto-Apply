# Auto-Apply

Applies to matching jobs on **Naukri** and emails your resume to HR, once a day,
on your own Windows laptop. It starts by itself after you log in or unlock.

**Cost: Rs 0 a month.** It uses your Naukri account, your Gmail and Microsoft Edge.

## Setup (about 10 minutes)

1. On GitHub choose **Code > Download ZIP** and extract it to a folder such as `C:\AutoApply`.
2. Double-click **`setup.bat`**. It installs what it needs, asks about you and the jobs you
   want, opens Naukri for you to log in, and creates the daily scheduled task.
3. For emails you need a Gmail *app password*: turn on 2-Step Verification, then create one at
   <https://myaccount.google.com/apppasswords>. Setup asks for it.
4. Double-click **`auto-apply.bat`** and choose **1** to run now.

It starts in **practice mode**: it shows what it *would* do and sends nothing. When the
report looks right, choose **3** to send yourself a sample email, then **4** to go live.

## What happens each day

1. Searches Naukri for your job titles and cities, and drops jobs that do not fit.
2. Applies, and answers recruiter questions from the details you gave.
3. Emails your resume to HR addresses printed in the job ads, and to people you list in
   `hr_contacts.csv`. It never guesses addresses.
4. Opens a report: applied, emailed, and what needs you.

An Edge window is visible while it works. Leave it open; you can use other windows.

## Files you can edit

| File | What it is for |
| --- | --- |
| `config.yaml` | Job titles, cities, skills, daily limits, companies to avoid |
| `answers.yaml` | Recruiter questions it could not answer. Fill in `answer` and it retries the job |
| `hr_contacts.csv` | HR people to email once each: `email,name,company,role` |
| `email_template.txt` | The email text |

These files, your resume and your history stay on your laptop; git ignores them. The Gmail
password is kept in Windows Credential Manager.

## Good to know

- **Account risk.** Naukri's terms forbid automated crawling and scraping of its site, and it could
  restrict your account. Low daily limits make this less likely but not impossible.
- **LinkedIn is left out on purpose.** It bans automation and restricts accounts that use it.
- If Naukri shows a captcha or refuses a page, Auto-Apply stops for the day. It does not try to get around it.
- Jobs on a company's own website are listed in the report for you to finish.
- It never applies twice to a job. If it is unsure something went through, it tells you instead of repeating it.
- Something wrong? Look in `data\autoapply.log`.
- To stop the daily runs, open PowerShell in this folder and run
  `powershell -ExecutionPolicy Bypass -File uninstall-task.ps1`

## For developers

`pip install -r requirements.txt pytest`, `playwright install chromium`, then `python -m pytest`.
The tests use a stand-in for Naukri's pages, not the real site.
