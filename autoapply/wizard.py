"""First-time setup questions."""
from __future__ import annotations

import getpass
import json
import re
import shutil
from pathlib import Path

from . import mailer
from .config import ROOT


def ask(label: str, default: str = "", check=None, hint: str = "") -> str:
    while True:
        value = input(f"{label}{f' [{default}]' if default else ''}: ").strip().strip('"') or default
        if check is None or check(value):
            return value
        print(f"  {hint}")


def _is_number(value: str) -> bool:
    return re.fullmatch(r"\d+(\.\d+)?", value) is not None


def _maybe_number(value: str) -> bool:
    return not value or _is_number(value)


def _items(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


def fill(template: str, values: dict) -> str:
    """Puts answers into the commented example file. JSON values are valid YAML."""
    for key, value in values.items():
        template, count = re.subn(
            rf"(?m)^(\s*{re.escape(key)}:)[^#\n]*?(\s*#.*)?$",
            lambda m: f"{m[1]} {json.dumps(value, ensure_ascii=False)}{m[2] or ''}", template, count=1)
        if not count:
            raise KeyError(key)
    return template


def run(root: Path = ROOT) -> None:
    path = root / "config.yaml"
    if path.exists() and ask("config.yaml already exists. Answer the questions again? (y/n)", "n").lower() != "y":
        print("Keeping your current settings.")
        return
    print("\nA few questions. Press Enter to accept the value in [brackets].\n")
    number = "Type a number, for example 2"
    values: dict = {
        "name": ask("Your full name", check=bool, hint="Please type your name"),
        "email": ask("Your Gmail address", check=lambda v: re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v),
                     hint="Type a full address, for example you@gmail.com"),
        "phone": ask("Phone number", check=bool, hint="Please type your number"),
        "current_title": ask("Your job title (or the one you want)", check=bool, hint="For example: Python Developer"),
        "current_company": ask("Current employer, so it is never contacted (blank if none)"),
        "current_location": ask("Your city", check=bool, hint="For example: Pune"),
        "experience_years": float(ask("Years of experience (0 for fresher)", "0", _is_number, number)),
        "resume": ask("Full path of your resume (PDF)", check=lambda v: v and Path(v).is_file(),
                      hint="File not found. Tip: drag the file into this window, then press Enter"),
    }
    values["queries"] = _items(ask("Jobs to search for, separated by commas", values["current_title"].lower()))
    values["locations"] = _items(ask("Cities, separated by commas", values["current_location"].lower()))
    values["skills"] = _items(ask("Your skills, separated by commas", check=lambda v: bool(_items(v)),
                                  hint="For example: python, django, sql"))
    values["min_skill_matches"] = min(2, len(values["skills"]))
    print("\nThese are only used to answer recruiters' questions. Leave blank to skip.\n")
    for key, label in (("notice_period_days", "Notice period in days"),
                       ("current_ctc_lpa", "Current CTC in lakhs per year"),
                       ("expected_ctc_lpa", "Expected CTC in lakhs per year")):
        answer = ask(label, check=_maybe_number, hint=number)
        values[key] = float(answer) if answer else None
    path.write_text(fill((root / "config.example.yaml").read_text(encoding="utf-8"), values), encoding="utf-8")
    for name in ("email_template.example.txt", "hr_contacts.example.csv", "answers.example.yaml"):
        target = root / name.replace(".example", "")
        if not target.exists():
            shutil.copy(root / name, target)
    print("\nSaved config.yaml.")
    password(values["email"])


def password(address: str) -> None:
    print("\nTo send emails, Gmail needs an 'app password' (not your normal password).")
    print("  1. Turn on 2-Step Verification for your Google account.")
    print("  2. Open https://myaccount.google.com/apppasswords and create one named Auto-Apply.")
    while True:
        secret = getpass.getpass("Paste the 16-letter app password (hidden; Enter to do this later): ").strip()
        if not secret:
            print("Skipped. Run 'auto-apply password' when you have it.")
            return
        mailer.save_password(address, secret)
        try:
            mailer.connect(address).quit()
            print("Gmail accepted it.")
            return
        except mailer.MailError as exc:
            print(f"  {exc}")
