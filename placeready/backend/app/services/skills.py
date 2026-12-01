"""Skill taxonomy backed by the curated knowledge base.

The taxonomy is used to normalise free-text skill names ("ReactJS", "react.js"
-> React), to find skill mentions in documents, and to look up interview
questions, key concepts and learning resources for a skill.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from functools import cached_property
from pathlib import Path

from pydantic import BaseModel, Field

from app.schemas import Resource


class KBQuestion(BaseModel):
    q: str
    difficulty: int = 2
    points: list[str] = Field(default_factory=list)


class SkillEntry(BaseModel):
    id: str
    name: str
    category: str
    aliases: list[str] = Field(default_factory=list)
    related: list[str] = Field(default_factory=list)
    implied_by: list[str] = Field(default_factory=list)
    concepts: list[str] = Field(default_factory=list)
    questions: list[KBQuestion] = Field(default_factory=list)
    resources: list[Resource] = Field(default_factory=list)

    @cached_property
    def pattern(self) -> re.Pattern[str]:
        terms = sorted({a.lower() for a in [*self.aliases, self.name]}, key=len, reverse=True)
        body = "|".join(re.escape(t) for t in terms)
        return re.compile(rf"(?<![a-z0-9+#]){'(?:' + body + ')'}(?![a-z0-9+#])", re.IGNORECASE)


class SkillTaxonomy:
    def __init__(self, path: Path):
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        self.version: int = raw.get("version", 1)
        self.entries: list[SkillEntry] = [SkillEntry(**s) for s in raw["skills"]]
        self._by_id = {e.id: e for e in self.entries}
        self._alias_index: dict[str, SkillEntry] = {}
        for entry in self.entries:
            for alias in [entry.name, entry.id.replace("_", " "), *entry.aliases]:
                self._alias_index.setdefault(_clean(alias), entry)

    # ------------------------------------------------------------------ lookup
    def get(self, skill_id: str | None) -> SkillEntry | None:
        return self._by_id.get(skill_id) if skill_id else None

    def normalize(self, name: str) -> SkillEntry | None:
        """Map a free-text skill name to a taxonomy entry, if one fits."""
        key = _clean(name)
        if not key:
            return None
        if key in self._alias_index:
            return self._alias_index[key]
        # "Python programming", "Hands-on Docker" -> first entry mentioned inside
        best: tuple[int, SkillEntry] | None = None
        for entry in self.entries:
            match = entry.pattern.search(name)
            if match and (best is None or len(match.group(0)) > best[0]):
                best = (len(match.group(0)), entry)
        return best[1] if best else None

    # ---------------------------------------------------------------- mentions
    def find_in_text(self, text: str) -> Counter[str]:
        """Count how often each known skill is mentioned in ``text``."""
        counts: Counter[str] = Counter()
        for entry in self.entries:
            n = len(entry.pattern.findall(text))
            if n:
                counts[entry.id] = n
        return counts

    def mentions(self, entry: SkillEntry, text: str) -> bool:
        return bool(entry.pattern.search(text))

    def first_mention(self, entry: SkillEntry, text: str) -> re.Match[str] | None:
        return entry.pattern.search(text)

    def __len__(self) -> int:
        return len(self.entries)


def _clean(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[\s_]+", " ", value)
    return value.strip(" .,:;-")
