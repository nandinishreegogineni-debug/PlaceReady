"""Tiny JSON-file session store (one file per session, cached in memory)."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas import AnalysisResult, Report, SessionSettings, Turn

SessionStatus = Literal["created", "analyzing", "analyzed", "interviewing", "completed", "failed"]


class SessionRecord(BaseModel):
    id: str
    created_at: str
    status: SessionStatus = "created"
    resume_text: str
    resume_filename: str | None = None
    jd_text: str
    settings: SessionSettings = Field(default_factory=SessionSettings)
    analysis: AnalysisResult | None = None
    interview_attempt: int = 0
    turns: list[Turn] = Field(default_factory=list)
    report: Report | None = None
    error: str | None = None

    @property
    def thread_id(self) -> str:
        return f"{self.id}:{self.interview_attempt}"

    def summary(self) -> dict:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "status": self.status,
            "candidate": self.analysis.candidate.name if self.analysis else None,
            "role": self.analysis.jd.role if self.analysis else None,
            "fit_score": self.analysis.fit_score if self.analysis else None,
            "overall_score": self.report.overall_score if self.report else None,
        }


class SessionStore:
    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, SessionRecord] = {}
        self._lock = threading.Lock()

    def create(self, resume_text: str, jd_text: str, settings: SessionSettings, filename: str | None) -> SessionRecord:
        record = SessionRecord(
            id=uuid.uuid4().hex[:12],
            created_at=datetime.now(timezone.utc).isoformat(),
            resume_text=resume_text,
            resume_filename=filename,
            jd_text=jd_text,
            settings=settings,
        )
        self.save(record)
        return record

    def get(self, session_id: str) -> SessionRecord | None:
        if not session_id.isalnum():
            return None
        with self._lock:
            if session_id in self._cache:
                return self._cache[session_id]
        path = self.dir / f"{session_id}.json"
        if not path.exists():
            return None
        record = SessionRecord.model_validate_json(path.read_text(encoding="utf-8"))
        with self._lock:
            self._cache[session_id] = record
        return record

    def save(self, record: SessionRecord) -> None:
        with self._lock:
            self._cache[record.id] = record
            tmp = self.dir / f"{record.id}.json.tmp"
            tmp.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            tmp.replace(self.dir / f"{record.id}.json")

    def list(self, limit: int = 20) -> list[dict]:
        records = []
        for path in sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            try:
                records.append(json.loads(path.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                continue
        out = []
        for raw in records:
            try:
                out.append(SessionRecord.model_validate(raw).summary())
            except Exception:
                continue
        return out
