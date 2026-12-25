"""Loads settings, keys and the user's profile."""
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path | None = None) -> None:
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            if value.strip():
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def load_config() -> dict:
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def load_profile() -> dict:
    private = ROOT / "private" / "profile.yaml"
    path = private if private.exists() else ROOT / "profile.example.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def reader_summary(profile: dict) -> str:
    """The only part of the profile sent to the AI provider. No name, email or phone."""
    projects = "; ".join(f"{p['name']} ({p['summary']})" for p in profile.get("projects", []))
    return (f"{profile.get('headline', '')}\nInterests: {', '.join(profile.get('interests', []))}"
            f"\nHas built: {projects}")
