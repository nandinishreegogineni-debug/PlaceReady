"""HTTP API. Long-running analysis streams progress over Server-Sent Events."""

from __future__ import annotations

import json
import logging
import threading
from collections import defaultdict
from typing import Iterator

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from langgraph.types import Command

from app.graphs.analysis import NODE_ORDER, start_difficulty
from app.schemas import (
    AnalysisResult,
    CandidateProfile,
    CategoryCoverage,
    GapInsight,
    InterviewProgress,
    InterviewState,
    JDProfile,
    PlanItem,
    Question,
    Report,
    RespondRequest,
    SessionSettings,
    SkillAssessment,
    Turn,
)
from app.services.container import Services
from app.services.parsing import UnsupportedFileError, clean_text, extract_text
from app.store import SessionRecord

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)


def services(request: Request) -> Services:
    return request.app.state.services


def get_record(request: Request, session_id: str) -> SessionRecord:
    record = services(request).sessions.get(session_id)
    if record is None:
        raise HTTPException(404, "Session not found. Start a new analysis from the home page.")
    return record


# ---------------------------------------------------------------------------
# Meta
# ---------------------------------------------------------------------------
@router.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", **services(request).info()}


@router.get("/samples")
def samples(request: Request) -> list[dict]:
    s = services(request).settings
    index = json.loads((s.samples_dir / "index.json").read_text(encoding="utf-8"))
    for item in index:
        item["text"] = (s.samples_dir / item.pop("file")).read_text(encoding="utf-8").strip()
    return index


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------
@router.post("/sessions", status_code=201)
async def create_session(
    request: Request,
    jd_text: str = Form(...),
    resume_text: str | None = Form(None),
    settings: str | None = Form(None),
    resume_file: UploadFile | None = File(None),
) -> dict:
    svc = services(request)
    text = ""
    filename = None
    if resume_file is not None and resume_file.filename:
        data = await resume_file.read()
        if len(data) > svc.settings.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"Resume is larger than {svc.settings.max_upload_mb} MB.")
        try:
            text = extract_text(resume_file.filename, data)
        except UnsupportedFileError as exc:
            raise HTTPException(422, str(exc)) from exc
        filename = resume_file.filename
    elif resume_text:
        text = clean_text(resume_text)
    if len(text) < 80:
        raise HTTPException(422, "Add your resume: upload a PDF, DOCX or TXT file, or paste at least a few lines of text.")
    jd = clean_text(jd_text)
    if len(jd) < 60:
        raise HTTPException(422, "Paste the full job description (at least a few lines) so skills can be extracted.")
    try:
        parsed_settings = SessionSettings.model_validate_json(settings) if settings else SessionSettings()
    except Exception as exc:
        raise HTTPException(422, f"Invalid settings: {exc}") from exc

    record = svc.sessions.create(text[:30000], jd[:15000], parsed_settings, filename)
    return {"id": record.id}


@router.get("/sessions")
def list_sessions(request: Request) -> list[dict]:
    return services(request).sessions.list()


@router.get("/sessions/{session_id}")
def get_session(request: Request, session_id: str) -> dict:
    record = get_record(request, session_id)
    data = record.model_dump(exclude={"resume_text"})
    data["resume_chars"] = len(record.resume_text)
    return data


# ---------------------------------------------------------------------------
# Analysis (Server-Sent Events)
# ---------------------------------------------------------------------------
def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _node_summary(node: str, update: dict) -> str:
    if node == "ingest":
        st = update.get("stats", {})
        return f"Indexed {st.get('resume_chunks', 0)} resume chunks and {st.get('jd_chunks', 0)} job-description chunks in ChromaDB"
    if node == "parse_resume":
        c = update.get("candidate", {})
        return f"Read {c.get('name', 'your resume')}: {len(c.get('skills', []))} skills, {len(c.get('projects', []))} projects"
    if node == "parse_jd":
        j = update.get("jd", {})
        return f"{j.get('role', 'Role')}: {len(j.get('required_skills', []))} required and {len(j.get('preferred_skills', []))} preferred skills"
    if node == "match_skills":
        a = update.get("assessments", [])
        counts = {s: sum(1 for x in a if x["status"] == s) for s in ("matched", "partial", "missing")}
        return f"{counts['matched']} matched, {counts['partial']} partial, {counts['missing']} missing; fit {update.get('fit_score', 0)}/100"
    if node == "analyze_gaps":
        g = update.get("insight", {}).get("gaps", [])
        return f"Prioritised {len(g)} gaps with curated resources"
    if node == "plan_interview":
        return f"Planned {len(update.get('plan', []))} topics for your interview"
    return "Done"


def _to_result(state: dict, engine_name: str) -> AnalysisResult:
    return AnalysisResult(
        candidate=CandidateProfile(**state["candidate"]),
        jd=JDProfile(**state["jd"]),
        assessments=[SkillAssessment(**a) for a in state["assessments"]],
        fit_score=state["fit_score"],
        semantic_alignment=state["semantic_alignment"],
        categories=[CategoryCoverage(**c) for c in state["categories"]],
        insight=GapInsight(**state["insight"]),
        plan=[PlanItem(**p) for p in state["plan"]],
        engine=engine_name,
    )


@router.get("/sessions/{session_id}/analysis/stream")
def stream_analysis(request: Request, session_id: str) -> StreamingResponse:
    svc = services(request)
    record = get_record(request, session_id)

    def events() -> Iterator[str]:
        yield _sse("start", {"nodes": NODE_ORDER})
        with _locks[session_id]:
            current = svc.sessions.get(session_id)
            if current and current.analysis is not None:
                for node in NODE_ORDER:
                    yield _sse("node", {"node": node, "summary": "Cached"})
                yield _sse("result", current.analysis.model_dump())
                return
            record.status = "analyzing"
            svc.sessions.save(record)
            merged: dict = {}
            try:
                init = {
                    "session_id": session_id,
                    "resume_text": record.resume_text,
                    "jd_text": record.jd_text,
                    "settings": record.settings.model_dump(),
                }
                for chunk in svc.analysis_graph.stream(init, stream_mode="updates"):
                    for node, update in chunk.items():
                        if not update:
                            continue
                        merged.update(update)
                        yield _sse("node", {"node": node, "summary": _node_summary(node, update)})
                result = _to_result(merged, getattr(svc.engine, "name", "heuristic"))
                record.analysis = result
                record.status = "analyzed"
                record.error = None
                svc.sessions.save(record)
                yield _sse("result", result.model_dump())
            except Exception as exc:  # surface failures to the UI instead of a silent hang
                log.exception("Analysis failed for %s", session_id)
                record.status = "failed"
                record.error = str(exc)
                svc.sessions.save(record)
                yield _sse("error", {"message": f"Analysis failed: {exc}"})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# ---------------------------------------------------------------------------
# Interview (LangGraph interrupt / resume)
# ---------------------------------------------------------------------------
def _config(record: SessionRecord) -> dict:
    return {"configurable": {"thread_id": record.thread_id}, "recursion_limit": 200}


def _interview_state(svc: Services, record: SessionRecord, last_turn: Turn | None = None) -> InterviewState:
    snapshot = svc.interview_graph.get_state(_config(record))
    values = snapshot.values or {}
    total = record.settings.num_questions
    if not values:
        if record.report is not None:
            return InterviewState(
                status="completed", progress=InterviewProgress(asked=len(record.turns), total=total, difficulty=0),
                turns=record.turns, report=record.report,
            )
        return InterviewState(status="not_started", progress=InterviewProgress(asked=0, total=total, difficulty=0))
    turns = [Turn(**t) for t in values.get("turns", [])]
    waiting = "wait_for_answer" in (snapshot.next or ())
    question = Question(**values["current_question"]) if waiting and values.get("current_question") else None
    report = Report(**values["report"]) if values.get("report") else None
    return InterviewState(
        status="completed" if report else "in_progress",
        question=question,
        last_turn=last_turn,
        progress=InterviewProgress(asked=len(turns) + (1 if question else 0), total=values.get("max_questions", total),
                                   difficulty=values.get("difficulty", 0)),
        turns=turns,
        report=report,
    )


@router.get("/sessions/{session_id}/interview")
def interview_state(request: Request, session_id: str) -> InterviewState:
    svc = services(request)
    return _interview_state(svc, get_record(request, session_id))


@router.post("/sessions/{session_id}/interview/start")
def start_interview(request: Request, session_id: str, restart: bool = False) -> InterviewState:
    svc = services(request)
    record = get_record(request, session_id)
    if record.analysis is None:
        raise HTTPException(409, "Run the analysis before starting the interview.")
    with _locks[session_id]:
        if restart:
            record.interview_attempt += 1
            record.turns, record.report = [], None
        current = _interview_state(svc, record)
        if current.status != "not_started" and not restart:
            return current
        a = record.analysis
        base = start_difficulty(record.settings, a.jd)
        init = {
            "session_id": session_id,
            "candidate": a.candidate.model_dump(),
            "jd": a.jd.model_dump(),
            "plan": [p.model_dump() for p in a.plan],
            "gaps": [g.model_dump() for g in a.insight.gaps],
            "analysis_strengths": a.insight.strengths,
            "max_questions": record.settings.num_questions,
            "base_difficulty": base,
            "difficulty": base,
            "plan_index": 0,
            "turns": [],
            "status": "in_progress",
            "report": None,
        }
        svc.interview_graph.invoke(init, _config(record))
        record.status = "interviewing"
        svc.sessions.save(record)
        return _interview_state(svc, record)


@router.post("/sessions/{session_id}/interview/respond")
def respond(request: Request, session_id: str, body: RespondRequest) -> InterviewState:
    svc = services(request)
    record = get_record(request, session_id)
    with _locks[session_id]:
        snapshot = svc.interview_graph.get_state(_config(record))
        if "wait_for_answer" not in (snapshot.next or ()):
            raise HTTPException(409, "There is no open question. Start or restart the interview.")
        before = len((snapshot.values or {}).get("turns", []))
        svc.interview_graph.invoke(Command(resume=body.model_dump()), _config(record))
        state = _interview_state(svc, record)
        last = state.turns[-1] if len(state.turns) > before else None
        state.last_turn = last
        if state.status == "completed" and state.report is not None:
            record.turns, record.report, record.status = state.turns, state.report, "completed"
            svc.sessions.save(record)
        return state


@router.get("/sessions/{session_id}/report")
def get_report(request: Request, session_id: str) -> dict:
    record = get_record(request, session_id)
    if record.report is None:
        raise HTTPException(404, "No report yet. Finish the interview to generate one.")
    return {
        "report": record.report.model_dump(),
        "turns": [t.model_dump() for t in record.turns],
        "analysis": record.analysis.model_dump() if record.analysis else None,
    }
