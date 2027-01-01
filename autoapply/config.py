"""Loads and checks config.yaml."""
from __future__ import annotations

import copy
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """A settings problem, worded for the person who has to fix it."""


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(root: Path = ROOT) -> dict:
    path = root / "config.yaml"
    if not path.exists():
        raise ConfigError("config.yaml not found. Run setup.bat first.")
    defaults = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    # People's details must come from their own file, never from the example.
    defaults["profile"] = {
        key: None for key in defaults["profile"]
    } | {"current_company": "", "current_location": ""}
    for key in ("queries", "locations", "skills"):
        defaults["search"][key] = []
    try:
        own = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"config.yaml has a typing mistake: {exc}") from exc
    if not isinstance(own, dict):
        raise ConfigError("config.yaml is not in the expected format.")
    cfg = _merge(defaults, own)
    cfg["root"] = root
    check(cfg)
    return cfg


def resume_path(cfg: dict) -> Path:
    path = Path(str(cfg["profile"]["resume"]))
    return path if path.is_absolute() else cfg["root"] / path


def check(cfg: dict) -> None:
    problems = []
    profile, search = cfg["profile"], cfg["search"]
    for key in ("name", "email", "phone", "current_title", "resume"):
        if not profile.get(key):
            problems.append(f"profile: {key} is empty")
    if not _is_number(profile.get("experience_years")):
        problems.append("profile: experience_years must be a number (0 for a fresher)")
    if profile.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", str(profile["email"])):
        problems.append("profile: email does not look like an email address")
    if profile.get("resume") and not resume_path(cfg).is_file():
        problems.append(f"resume not found at {resume_path(cfg)}")
    if type(cfg["live"]) is not bool:
        problems.append("live must be true or false")
    for key in ("queries", "locations", "skills", "exclude_title_words", "exclude_companies"):
        if not isinstance(search.get(key), list):
            problems.append(f'search: {key} must be a list, like ["a", "b"]')
    if not search.get("queries"):
        problems.append("search: queries is empty")
    if isinstance(search.get("skills"), list) and len(search["skills"]) < search["min_skill_matches"]:
        problems.append("search: min_skill_matches is higher than the number of skills listed")
    for key, value in cfg["limits"].items():
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            problems.append(f"limits: {key} must be a whole number")
    if problems:
        raise ConfigError("Please fix config.yaml:\n  - " + "\n  - ".join(problems))


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def set_live(live: bool, root: Path = ROOT) -> None:
    path = root / "config.yaml"
    text = path.read_text(encoding="utf-8")
    new, count = re.subn(r"(?m)^live:\s*\S+", f"live: {str(live).lower()}", text, count=1)
    if not count:
        new = f"live: {str(live).lower()}\n{text}"
    path.write_text(new, encoding="utf-8")
