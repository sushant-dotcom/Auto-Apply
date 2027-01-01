"""Answers recruiter screening questions from your own details. Never guesses."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from .config import ROOT, ConfigError


def normal(text: str) -> str:
    return re.sub(r"[^a-z0-9+#.]+", " ", str(text).lower()).strip(" .")


def _number(value) -> str:
    return f"{float(value):g}"


class Answers:
    def __init__(self, cfg: dict):
        self.profile = cfg["profile"]
        self.skill_years = {normal(k): v for k, v in (cfg["skill_years"] or {}).items()}
        self.path: Path = cfg["root"] / "answers.yaml"
        try:
            self.rules = yaml.safe_load(self.path.read_text(encoding="utf-8")) if self.path.exists() else []
        except yaml.YAMLError as exc:
            raise ConfigError(f"answers.yaml has a typing mistake: {exc}") from exc
        self.rules = self.rules or []
        if not isinstance(self.rules, list) or not all(isinstance(r, dict) for r in self.rules):
            raise ConfigError("answers.yaml is not in the expected format. See answers.example.yaml.")

    def candidates(self, question: str) -> list[str]:
        """Possible wordings of the true answer, best first. Empty means unknown."""
        q = normal(question)
        for rule in self.rules:
            answer = rule.get("answer")
            if answer in (None, ""):
                continue
            hit = (normal(rule["question"]) == q if rule.get("question")
                   else bool(rule.get("contains")) and normal(rule["contains"]) in q)
            if hit:
                return ["Yes" if answer is True else "No" if answer is False else str(answer)]
        return self._from_profile(q)

    def _from_profile(self, q: str) -> list[str]:
        p = self.profile
        if "notice period" in q and p["notice_period_days"] is not None:
            days = int(p["notice_period_days"])
            out = [str(days)] if "in days" in q else [f"{days} days", str(days)]
            if days == 0:
                out += ["Immediate", "Immediate joiner", "Immediately"]
            if days <= 15:
                out.append("15 days or less")
            if days in (30, 60, 90):
                months = days // 30
                out += [f"{months} month" + "s" * (months > 1)]
            if days > 90:
                out.append("More than 3 months")
            return out
        pay = r"\b(?:ctc|salary|compensation)\b"
        if re.search(pay, q) and not re.search(r"month|in hand|variable|fixed|hike|negotiable|budget", q):
            asked = [k for k, word in (("current_ctc_lpa", "current"), ("expected_ctc_lpa", "expected"))
                     if word in q]
            if len(asked) == 1 and p[asked[0]] is not None:
                value = _number(p[asked[0]])
                return [value] if re.search(r"lac|lakh|lpa", q) else [f"{value} LPA"]
            return []
        if "experience" in q and re.search(r"how many|years|yrs", q):
            skill = re.search(r"experience\b.*?\b(?:in|with|on|using)\s+(?!years|yrs|months)(.+)$", q)
            if skill:
                years = self.skill_years.get(normal(skill[1]))
                return [_number(years)] if years is not None else []
            before = re.search(r"years of (.+?) experience", q)
            if before and before[1] not in ("total", "overall", "work", "total work"):
                years = self.skill_years.get(before[1])
                return [_number(years)] if years is not None else []
            if re.search(r"total|overall", q):
                return [_number(p["experience_years"])]
            return []
        if re.search(r"(?:what is|your) (?:your )?current (?:location|city)", q) and p["current_location"]:
            return [str(p["current_location"])]
        if re.search(r"(?:willing|ready|open|able) to relocate", q) and p["willing_to_relocate"] is not None:
            return ["Yes" if p["willing_to_relocate"] else "No"]
        return []

    def choose(self, question: str, options: list[str]) -> str | None:
        """The option that says the same as a known answer, or None."""
        by_name = {normal(o): o for o in options}
        for candidate in self.candidates(question):
            if normal(candidate) in by_name:
                return by_name[normal(candidate)]
        return None

    def knows(self, question: str) -> bool:
        return bool(self.candidates(question))

    def remember_unknown(self, question: str, options: list[str]) -> None:
        """Adds the question to answers.yaml with a blank answer to fill in."""
        if any(rule.get("question") and normal(rule["question"]) == normal(question) for rule in self.rules):
            return
        entry = {"question": question}
        if options:
            entry["options"] = options
        entry["answer"] = ""
        self.rules.append(entry)
        block = yaml.safe_dump([entry], allow_unicode=True, sort_keys=False, width=1000)
        source = self.path if self.path.exists() else ROOT / "answers.example.yaml"
        text = re.sub(r"(?m)^\[\]\s*$", "", source.read_text(encoding="utf-8")).rstrip()
        self.path.write_text(f"{text}\n\n{block}", encoding="utf-8")
