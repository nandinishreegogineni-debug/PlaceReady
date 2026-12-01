"""Section-aware chunking for resumes and job descriptions.

Resumes are split on their headings first (Projects, Experience, Skills ...)
so every chunk carries the section it came from. That section is later used
as evidence quality: a skill used inside *Projects* is stronger evidence than
the same skill listed under *Skills*.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

RESUME_SECTIONS: dict[str, tuple[str, ...]] = {
    "summary": ("summary", "profile", "objective", "about me", "professional summary", "career objective"),
    "education": ("education", "academics", "academic background", "qualifications", "academic details"),
    "experience": (
        "experience", "work experience", "professional experience", "internships", "internship",
        "employment", "work history", "internship experience",
    ),
    "projects": ("projects", "academic projects", "personal projects", "key projects", "project work", "selected projects"),
    "skills": ("skills", "technical skills", "core skills", "skill set", "technologies", "tech stack", "tools"),
    "certifications": ("certifications", "certificates", "courses", "licenses", "online courses"),
    "achievements": (
        "achievements", "awards", "honors", "accomplishments", "extracurricular",
        "extra-curricular activities", "positions of responsibility", "leadership", "publications", "hackathons",
    ),
}

JD_SECTIONS: dict[str, tuple[str, ...]] = {
    "about": ("about us", "about the company", "who we are", "company overview", "about the role", "overview"),
    "responsibilities": (
        "responsibilities", "what you'll do", "what you will do", "key responsibilities", "the role",
        "role and responsibilities", "your role", "job description", "duties",
    ),
    "requirements": (
        "requirements", "qualifications", "must have", "must-have", "what you'll need", "what we're looking for",
        "what we are looking for", "required skills", "basic qualifications", "skills required", "eligibility",
    ),
    "preferred": (
        "preferred", "nice to have", "nice-to-have", "good to have", "bonus", "bonus points", "preferred qualifications",
        "preferred skills", "plus", "added advantage",
    ),
    "benefits": ("benefits", "perks", "what we offer", "compensation"),
}

BULLET = re.compile(r"^\s*(?:[-*•●▪◦‣–]|\d+[.)])\s+")


@dataclass
class Chunk:
    text: str
    section: str
    index: int
    metadata: dict = field(default_factory=dict)


def detect_heading(line: str, sections: dict[str, tuple[str, ...]]) -> str | None:
    stripped = BULLET.sub("", line).strip().strip(":").strip()
    if not stripped or len(stripped) > 48:
        return None
    lowered = re.sub(r"[^a-z' -]", "", stripped.lower()).strip()
    for canonical, names in sections.items():
        if lowered in names:
            return canonical
    return None


def split_sections(text: str, sections: dict[str, tuple[str, ...]], default: str = "other") -> list[tuple[str, list[str]]]:
    """Group lines under the most recent heading."""
    groups: list[tuple[str, list[str]]] = [(default, [])]
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        heading = detect_heading(line, sections)
        if heading:
            groups.append((heading, []))
        else:
            groups[-1][1].append(line)
    return [(name, lines) for name, lines in groups if lines]


def chunk_document(
    text: str,
    kind: str,
    max_chars: int = 650,
    overlap_lines: int = 1,
) -> list[Chunk]:
    sections = RESUME_SECTIONS if kind == "resume" else JD_SECTIONS
    default = "header" if kind == "resume" else "about"
    chunks: list[Chunk] = []
    for section, lines in split_sections(text, sections, default=default):
        buffer: list[str] = []
        size = 0
        for line in lines:
            if buffer and size + len(line) > max_chars:
                chunks.append(Chunk("\n".join(buffer), section, len(chunks)))
                buffer = buffer[-overlap_lines:] if overlap_lines else []
                size = sum(len(b) for b in buffer)
            buffer.append(line)
            size += len(line)
        if buffer:
            chunks.append(Chunk("\n".join(buffer), section, len(chunks)))
    return chunks


def best_line(text: str, pattern: re.Pattern[str] | None = None, limit: int = 200) -> str:
    """Return the most informative line of a chunk (the one matching ``pattern``)."""
    lines = [BULLET.sub("", line).strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    chosen = lines[0]
    if pattern is not None:
        for line in lines:
            if pattern.search(line):
                chosen = line
                break
    else:
        chosen = max(lines, key=len)
    return chosen if len(chosen) <= limit else chosen[: limit - 1].rstrip() + "…"
